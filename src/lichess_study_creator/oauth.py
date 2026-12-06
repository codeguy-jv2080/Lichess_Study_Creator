"""PKCE with a short-lived loopback listener, started only by Connect."""
import base64
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import secrets
import threading
import time
from urllib.parse import parse_qs, urlencode, urlsplit
import httpx
from .lichess import ApiError, BASE

# Retain the original OAuth identity across the application rebrand.
# This is a compatibility identifier, not the current UI/package name.
CLIENT_ID = "analyze-with-lichess-desktop"


def make_pkce():
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge, secrets.token_urlsafe(32)


def validate_callback(path, expected_state):
    parsed = urlsplit(path)
    if parsed.path != "/callback":
        raise ValueError("Wrong callback path")
    args = parse_qs(parsed.query)
    state = args.get("state", [])
    if len(state) != 1 or not secrets.compare_digest(state[0], expected_state):
        raise ValueError("Sign-in state mismatch")
    if "error" in args:
        raise ApiError("Lichess sign-in was cancelled or declined.")
    codes = args.get("code", [])
    if len(codes) != 1 or not codes[0] or len(codes[0]) > 4096:
        raise ValueError("Missing authorization code")
    return codes[0]


def connect(open_browser, cancel: threading.Event, timeout=180):
    verifier, challenge, state = make_pkce()
    received = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass  # OAuth queries must never enter logs.

        def do_GET(self):
            try:
                if self.headers.get("Host") != f"127.0.0.1:{server.server_port}":
                    raise ValueError("Invalid callback host")
                received["code"] = validate_callback(self.path, state)
                status, message = 200, "Connected. You can close this tab and return to Lichess Study Creator."
            except ApiError as exc:
                received["error"] = str(exc)
                status, message = 400, "Sign-in was declined. Return to the app to try again."
            except ValueError:
                status, message = 400, "Invalid sign-in response. Return to the app."
            data = message.encode()
            self.send_response(status)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def setup(self):
            super().setup()
            self.connection.settimeout(2)

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        server.timeout = 0.25
        redirect = f"http://127.0.0.1:{server.server_port}/callback"
        url = BASE + "/oauth?" + urlencode({"response_type": "code", "client_id": CLIENT_ID,
            "redirect_uri": redirect, "code_challenge_method": "S256", "code_challenge": challenge,
            "state": state, "scope": "study:read study:write"})
        open_browser(url)
        deadline = time.monotonic() + timeout
        while not received and not cancel.is_set() and time.monotonic() < deadline:
            server.handle_request()
    if cancel.is_set():
        raise ApiError("Sign-in cancelled.")
    if received.get("error"):
        raise ApiError(received["error"])
    if not received.get("code"):
        raise ApiError("Sign-in timed out. Click Connect to try again.")
    try:
        response = httpx.post(BASE + "/api/token", data={"grant_type": "authorization_code",
            "code": received["code"], "code_verifier": verifier, "redirect_uri": redirect,
            "client_id": CLIENT_ID}, timeout=30, follow_redirects=False)
        response.raise_for_status()
        result = response.json()
        if result.get("token_type", "").lower() != "bearer" or not result.get("access_token"):
            raise ValueError()
        return result
    except (httpx.HTTPError, ValueError):
        raise ApiError("Could not complete sign-in securely. Please connect again.") from None
