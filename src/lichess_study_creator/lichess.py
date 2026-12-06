"""Small synchronous client; the UI always calls it on a worker thread."""
from dataclasses import dataclass
from contextlib import contextmanager
from email.utils import parsedate_to_datetime
import json
import math
import re
import time
import httpx
from .diagnostics import describe_response

BASE = "https://lichess.org"


class ApiError(RuntimeError):
    pass


class Uncertain(ApiError):
    """A mutation may have reached Lichess. Never blindly repeat it."""


class RateLimited(ApiError):
    pass


class RequestCancelled(ApiError):
    """Stopped before sending a request, including a rejected request's retry."""


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9]{8}", value):
        raise ApiError("Lichess returned an invalid study/chapter identifier.")
    return value


@dataclass
class Study:
    id: str
    name: str
    chapters: list[dict]
    owner: str


class Lichess:
    def __init__(self, token, transport=None, *, interval=1.0):
        self.client = httpx.Client(base_url=BASE, headers={"Authorization": f"Bearer {token}",
                    "User-Agent": "Lichess-Study-Creator/0.2.0"}, timeout=40,
                    follow_redirects=False, transport=transport)
        self.next_request = 0.0
        self.next_start = 0.0
        self.interval = interval
        self._clock = time.monotonic
        self._cancel = None
        self._waiting = None
        self.on_diagnostic = None
        self.request_number = 0

    def _record_response(self, method, path, response, kwargs, wait=0, rejection=0):
        if self.on_diagnostic is not None:
            token = self.client.headers.get("Authorization", "").removeprefix("Bearer ")
            self.on_diagnostic(describe_response(method, path, response, token=token,
                submitted=kwargs.get("data"), number=self.request_number, wait=wait, rejection=rejection))

    @contextmanager
    def upload_session(self, cancel, waiting):
        self._cancel, self._waiting = cancel, waiting
        try:
            yield
        finally:
            self._cancel = self._waiting = None

    def _sleep(self, seconds):
        if self._cancel is not None:
            self._cancel.wait(seconds)
        else:
            time.sleep(seconds)

    def _wait_for_turn(self):
        notified = False
        while True:
            if self._cancel is not None and self._cancel.is_set():
                raise RequestCancelled("Stopped before sending the next request.")
            now = self._clock()
            limited = self.next_request > now
            if limited and self._cancel is None:
                raise RateLimited("Lichess asked us to wait. Try again later.")
            remaining = max(self.next_request, self.next_start) - now
            if remaining <= 0:
                if notified and self._waiting:
                    self._waiting(0)
                return
            if limited and self._waiting:
                self._waiting(math.ceil(self.next_request - now))
                notified = True
            self._sleep(min(1.0, remaining))

    @staticmethod
    def retry_delay(value):
        try:
            delay = int(value)
        except (ValueError, TypeError):
            try:
                delay = math.ceil(parsedate_to_datetime(value).timestamp() - time.time())
            except (ValueError, TypeError, OverflowError):
                delay = 60
        return max(60, delay)

    def close(self):
        self.client.close()

    def request(self, method, path, **kwargs):
        mutation = method not in {"GET", "HEAD"}
        rejections = 0
        while True:
            self._wait_for_turn()
            # Space request STARTS, so slow responses do not add another full delay.
            self.next_start = self._clock() + self.interval
            self.request_number += 1
            try:
                r = self.client.request(method, path, **kwargs)
            except httpx.HTTPError:
                if mutation:
                    raise Uncertain("Connection interrupted. Checking the destination before any retry.") from None
                raise ApiError("Could not reach Lichess. Check your connection and retry.") from None
            if r.status_code != 429:
                if not 200 <= r.status_code < 300:
                    self._record_response(method, path, r, kwargs)
                break
            rejections += 1
            delay = max(self.retry_delay(r.headers.get("Retry-After")),
                        min(3600, 60 * 2 ** min(rejections - 1, 6)))
            self.next_request = self._clock() + delay
            self._record_response(method, path, r, kwargs, delay, rejections)
            # A limited connection resumes more gently; no extra probes or polling.
            self.interval = min(5.0, max(2.0, self.interval + 1.0))
            if self._cancel is None:
                raise RateLimited(f"Lichess rate limit: wait at least {delay} seconds, then retry.")
            # Only an explicit rejection is retried. Timeouts/ambiguous writes are not.
        if r.status_code in {401, 403}:
            raise ApiError("Lichess denied access. Reconnect or check study ownership and permissions.")
        if r.status_code >= 500 and mutation:
            raise Uncertain("Lichess had a server error. The upload outcome needs checking.")
        if not 200 <= r.status_code < 300:
            raise ApiError(f"Lichess rejected the request (HTTP {r.status_code}). No automatic retry was made.")
        return r

    @staticmethod
    def json(response, mutation=False):
        try:
            return response.json()
        except ValueError:
            cls = Uncertain if mutation else ApiError
            raise cls("Lichess returned an unexpected response. Refresh before continuing.") from None

    def account(self):
        body = self.json(self.request("GET", "/api/account"))
        if not isinstance(body, dict) or not body.get("id") or not body.get("username"):
            raise ApiError("Could not confirm the connected account.")
        return body

    def list_studies(self, username):
        if not re.fullmatch(r"[A-Za-z0-9_-]+", username):
            raise ApiError("Invalid account name.")
        response = self.request("GET", f"/api/study/by/{username}")
        try:
            result = [json.loads(line) for line in response.text.splitlines() if line.strip()]
            for item in result:
                identifier(item["id"])
                if not isinstance(item["name"], str):
                    raise ValueError()
            return result
        except (ValueError, KeyError, TypeError):
            raise ApiError("Unexpected study list. Nothing has been uploaded.") from None

    def study_details(self, study_id):
        # Read chapters for upload bookkeeping; visibility is never checked.
        body = self.json(self.request("GET", f"/study/{identifier(study_id)}",
                        params={"chapters": "true"}, headers={"Accept": "application/json"}))
        try:
            study = body["study"]
            if study["id"] != study_id:
                raise ValueError()
            chapters = study["chapters"]
            if not isinstance(chapters, list) or not chapters:
                raise ValueError()
            ids = [identifier(c["id"]) for c in chapters]
            if len(set(ids)) != len(ids) or len(ids) > 64:
                raise ValueError()
            return Study(study_id, study["name"], chapters, study["ownerId"])
        except (KeyError, TypeError, ValueError):
            raise ApiError("Could not read the study's chapter list. Please try again.") from None

    def create(self, name):
        if not 2 <= len(name.strip()) <= 100:
            raise ApiError("Study names must contain 2–100 characters.")
        body = self.json(self.request("POST", "/api/study", data={"name": name.strip(),
            "visibility": "private", "computer": "owner", "explorer": "owner",
            "cloneable": "owner", "shareable": "owner", "chat": "owner"}), mutation=True)
        try:
            return identifier(body["id"])
        except (KeyError, TypeError, ApiError):
            raise Uncertain("Study creation returned no usable ID. Refresh studies before trying again.") from None

    def export(self, study_id, chapter_id=None):
        path = f"/api/study/{identifier(study_id)}"
        if chapter_id:
            path += "/" + identifier(chapter_id)
        return self.request("GET", path + ".pgn", params={"comments": "true", "variations": "true", "clocks": "true"}).text

    def upload(self, study_id, pgn, name):
        body = self.json(self.request("POST", f"/api/study/{identifier(study_id)}/import-pgn",
                        data={"pgn": pgn, "name": name}), mutation=True)
        if not isinstance(body, dict) or body.get("error") or not isinstance(body.get("chapters"), list) or len(body["chapters"]) != 1:
            raise Uncertain("Lichess did not report one completely successful chapter. Checking the destination.")
        chapter = body["chapters"][0]
        try:
            identifier(chapter["id"])
            if not isinstance(chapter["name"], str) or "status" not in chapter:
                raise ValueError()
        except (KeyError, TypeError, ValueError, ApiError):
            raise Uncertain("Incomplete chapter result. Checking the destination.") from None
        return chapter

    def delete_starter(self, study_id, chapter_id):
        self.request("DELETE", f"/api/study/{identifier(study_id)}/{identifier(chapter_id)}")

    def revoke(self):
        self.request("DELETE", "/api/token")
