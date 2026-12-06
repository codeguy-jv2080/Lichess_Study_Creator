"""PGN validation, duplicate identity, and upload verification."""
from dataclasses import dataclass
import hashlib
import io
import json
import re
import chess
import chess.pgn


class QuietBuilder(chess.pgn.GameBuilder):
    def handle_error(self, error):
        self.game.errors.append(error)


@dataclass
class ParsedGame:
    raw: str
    game: chess.pgn.Game | None
    error: str = ""

    @property
    def name(self):
        if self.game is None:
            return "Invalid PGN"
        h = self.game.headers
        return f"{h.get('White', '?')} – {h.get('Black', '?')} · {h.get('Date', '????.??.??')}"[:100]

    @property
    def fingerprint(self):
        if self.error or self.game is None:
            return ""
        g = self.game
        key = [g.board().fen(), g.headers.get("Variant", "Standard"),
               [g.headers.get(k, "") for k in ("White", "Black", "Date", "Result")],
               [m.uci() for m in g.mainline_moves()]]
        return hashlib.sha256(json.dumps(key).encode()).hexdigest()

    def export(self):
        if self.error or self.game is None:
            raise ValueError(self.error or "Invalid PGN")
        return self.game.accept(chess.pgn.StringExporter(headers=True, variations=True, comments=True))


TOKEN = re.compile(r'''\s+|%[^\n]*(?:\n|$)|;[^\n]*(?:\n|$)|\{[^}]*\}|\[[A-Za-z0-9_]+\s+"(?:[^"\\]|\\.)*"\s*\]|\d+\.(?:\.\.)?|\.{3}|\$\d+|[!?]+|[()]|1/2-1/2|1-0|0-1|\*|[^\s{}\[\]();!?$]+''')
SAN = re.compile(r"(?:[KQRBN]?[a-h]?[1-8]?x?[a-h][1-8](?:=?[QRBN])?|[O0]-[O0](?:-[O0])?|--|Z0|0000|@@@@)[+#]?\Z")


def _strict(raw, game):
    position = 0
    depth = 0
    moves = 0
    main_result = None
    headers = set()
    for match in TOKEN.finditer(raw):
        if match.start() != position:
            raise ValueError("Malformed PGN: unclosed comment/tag or unexpected punctuation.")
        position = match.end()
        token = match.group()
        if token.isspace() or token.startswith(("{", ";", "%")):
            continue
        if token.startswith("["):
            key = token[1:].split()[0]
            if moves or key in headers:
                raise ValueError("Misplaced or repeated PGN header; separate games with a blank line.")
            headers.add(key)
        elif token == "(":
            if main_result is not None:
                raise ValueError("Variation occurs after the game result.")
            depth += 1
        elif token == ")":
            depth -= 1
            if depth < 0:
                raise ValueError("Unmatched variation closing parenthesis.")
        elif token in {"1-0", "0-1", "1/2-1/2", "*"}:
            if depth == 0:
                if main_result is not None:
                    raise ValueError("More than one game result in a game.")
                main_result = token
        elif token.startswith("$") or token[0] in "!?" or re.fullmatch(r"\d+\.(?:\.\.)?|\.{3}", token):
            continue
        elif SAN.fullmatch(token):
            if main_result is not None:
                raise ValueError("Moves occur after the game result.")
            if token in {"--", "Z0", "0000", "@@@@"}:
                raise ValueError("Null moves are not supported for study uploads.")
            moves += 1
        else:
            raise ValueError("Unrecognized PGN movetext; content would otherwise be skipped.")
    if position != len(raw) or depth:
        raise ValueError("Unclosed comment, tag, or variation.")
    if game.errors:
        raise ValueError("Illegal move or invalid starting position in PGN.")
    if not game.board().is_valid():
        raise ValueError("Invalid starting position.")
    nodes = list(game.variations)
    count = 0
    while nodes:
        node = nodes.pop()
        count += 1
        nodes.extend(node.variations)
    if moves != count:
        raise ValueError("PGN parser did not preserve every move or variation.")
    if main_result is None:
        raise ValueError("Missing game termination marker (1-0, 0-1, 1/2-1/2, or *).")
    if main_result != game.headers.get("Result"):
        raise ValueError("PGN Result header disagrees with the movetext result.")


def parse_games(text: str) -> list[ParsedGame]:
    text = text.lstrip("\ufeff")
    stream = io.StringIO(text)
    result = []
    while stream.tell() < len(text):
        start = stream.tell()
        game = None
        error = ""
        try:
            game = chess.pgn.read_game(stream, Visitor=QuietBuilder)
        except (ValueError, IndexError, KeyError):
            error = "Malformed PGN headers or starting position."
            if stream.tell() == start:
                stream.read()
        raw = text[start:stream.tell()].strip()
        if not raw:
            continue
        if game is None and not error:
            # Comment-only input is not an uploadable game.
            error = "No chess game found."
        if game is not None and not error:
            try:
                _strict(raw, game)
            except ValueError as exc:
                error = str(exc)
        result.append(ParsedGame(raw, game, error))
    return result


def one_game(text):
    games = parse_games(text)
    if len(games) != 1 or games[0].error:
        raise ValueError(games[0].error if len(games) == 1 else "Expected exactly one complete game.")
    return games[0]


def _tree(game):
    result = []
    stack = [((), game)]
    while stack:
        path, node = stack.pop()
        result.append((path, node.move.uci() if node.move else "", sorted(node.nags),
                       " ".join(node.comment.split()), " ".join(node.starting_comment.split())))
        stack.extend((path + (i,), n) for i, n in reversed(list(enumerate(node.variations))))
    return result


def differences(source: ParsedGame, uploaded: ParsedGame) -> list[str]:
    if source.error or uploaded.error or not source.game or not uploaded.game:
        return ["Uploaded PGN is not a complete valid game."]
    a, b = source.game, uploaded.game
    issues = []
    if a.board().fen() != b.board().fen():
        issues.append("Starting position changed.")
    if _tree(a) != _tree(b):
        issues.append("Moves, variations, comments, or NAGs differ.")
    changed = [k for k, v in a.headers.items() if b.headers.get(k) != v]
    if changed:
        issues.append("Changed or missing tags: " + ", ".join(changed))
    return issues
