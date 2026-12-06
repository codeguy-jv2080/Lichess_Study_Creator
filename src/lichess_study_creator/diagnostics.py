"""Small, sanitized HTTP failure summaries. Never store request bodies or tokens."""
from datetime import datetime, timezone
from html import unescape
from html.parser import HTMLParser
import json
import re


class PageText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in {"script", "style"}:
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def operation(method, path):
    routes = (
        ("POST", r"/api/study/[^/]+/import-pgn", "Upload game", "/api/study/{study}/import-pgn"),
        ("POST", r"/api/study", "Create study", "/api/study"),
        ("GET", r"/api/study/by/[^/]+", "List studies", "/api/study/by/{account}"),
        ("GET", r"/study/[^/]+", "Read chapter list", "/study/{study}"),
        ("GET", r"/api/study/[^/]+/[^/]+\.pgn", "Read chapter PGN", "/api/study/{study}/{chapter}.pgn"),
        ("GET", r"/api/study/[^/]+\.pgn", "Read study PGN", "/api/study/{study}.pgn"),
        ("DELETE", r"/api/study/[^/]+/[^/]+", "Remove empty starter", "/api/study/{study}/{chapter}"),
        ("GET", r"/api/account", "Read account", "/api/account"),
        ("DELETE", r"/api/token", "Disconnect", "/api/token"),
    )
    for verb, pattern, label, template in routes:
        if method == verb and re.fullmatch(pattern, path):
            return label, f"{method} {template}"
    return "API request", f"{method} [endpoint omitted]"


def sanitize(text, token="", submitted=None):
    text = unescape(str(text))
    if token:
        text = text.replace(token, "[credential omitted]")
    text = re.sub(r"(?i)\bBearer\s+[^\s<>\"']+", "Bearer [credential omitted]", text)
    text = re.sub(r"(?i)\b(access_token|refresh_token|authorization|password|client_secret)\b[\"']?\s*[:=]\s*[\"']?[^\s,}\"']+",
                  r"\1=[credential omitted]", text)
    submitted = submitted if isinstance(submitted, dict) else {}
    # Omit whole messages containing chess notation instead of partially exposing a game.
    if re.search(r'''\[\w+\s+["']|\b\d+\.(?:\s|\.)*[KQRBN]?[a-h1-8x]*[a-h][1-8]|\b(?:[KQRBN][a-h1-8x]*[a-h][1-8]|[a-h][1-8]|O-O(?:-O)?)\b''', text):
        return "[Message omitted because it may contain PGN/game data.]"
    private = [submitted.get("name", ""), submitted.get("pgn", "")]
    pgn = submitted.get("pgn", "")
    if pgn:
        private += re.findall(r'^\[\w+\s+"([^"\n]*)"\]', pgn, re.MULTILINE)
        private += re.findall(r'\{([^}]*)\}', pgn)
    for value in private:
        if isinstance(value, str) and len(value.strip()) > 2:
            text = text.replace(value, "[submitted content omitted]")
    text = re.sub(r"https?://\S+", "[URL omitted]", text)
    text = " ".join("".join(ch if ch.isprintable() or ch.isspace() else " " for ch in text).split())
    return text[:1200]


def response_message(response, token, submitted):
    if not response.content:
        return "[Empty response body]"
    if len(response.content) > 16384:
        return "[Response body omitted: larger than 16 KB]"
    raw = response.text
    try:
        body = json.loads(raw)
    except ValueError:
        body = None
    if isinstance(body, dict):
        values = [body[key] for key in ("error", "message", "detail") if isinstance(body.get(key), str)]
        raw = " · ".join(values) or "[JSON response has no text error/message/detail field]"
    elif body is not None:
        raw = "[Structured response body omitted]"
    elif "<" in raw and ">" in raw:
        parser = PageText()
        parser.feed(raw)
        raw = " ".join(parser.parts)
    return sanitize(raw, token, submitted) or "[No readable response message]"


def describe_response(method, path, response, *, token="", submitted=None, number=0, wait=0, rejection=0):
    label, endpoint = operation(method, path)
    header = response.headers.get("Retry-After")
    return {
        "operation": label, "endpoint": endpoint, "status": response.status_code,
        "time": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "request_number": number, "rejection": rejection,
        "retry_after": sanitize(header, token, submitted) if header is not None else "Not provided",
        "message": response_message(response, token, submitted), "app_wait": wait,
    }


def format_details(entries):
    blocks = []
    for entry in reversed(entries):
        lines = [f'{entry["operation"]} — HTTP {entry["status"]}',
                 f'Response received: {entry["time"]}', f'Request number in this connection: {entry["request_number"]}',
                 f'Request: {entry["endpoint"]}', f'Server Retry-After header: {entry["retry_after"]}']
        if entry["app_wait"]:
            lines += [f'Wait chosen by app: {entry["app_wait"]} seconds',
                      f'Consecutive rejection of this request: {entry["rejection"]}',
                      'Wait policy: at least 60 seconds; repeated rejections increase the wait. A longer server wait takes precedence.']
        lines += ["Server message (sanitized):", entry["message"]]
        blocks.append("\n".join(lines))
    return "\n\n────────────────────────\n\n".join(blocks)
