"""Virtual time and mocked HTTP only: no real waits, listener, or account access."""
from email.utils import formatdate
import threading
import httpx
import pytest
from lichess_study_creator.lichess import Lichess, RateLimited, RequestCancelled, Uncertain
from lichess_study_creator.pgn import one_game
from lichess_study_creator.storage import Store
from lichess_study_creator.uploads import Uploader
from test_uploads import FakeApi, PGN


class Clock:
    def __init__(self):
        self.now = 0.0

    def sleep(self, seconds):
        self.now += seconds


def simulated_client(handler):
    clock = Clock()
    api = Lichess("synthetic-test-value", transport=httpx.MockTransport(handler))
    api._clock = lambda: clock.now
    api._sleep = clock.sleep
    return api, clock


def test_one_second_between_starts_without_extra_wait_after_slow_response():
    starts = []
    durations = iter((.25, 1.5, .25))
    def handler(request):
        starts.append(clock.now)
        clock.sleep(next(durations))
        return httpx.Response(200)
    api, clock = simulated_client(handler)
    for _ in range(3):
        api.request("GET", "/synthetic")
    assert starts == [0, 1, 2.5]
    api.close()


def test_429_honors_retry_after_and_retries_only_same_rejected_request():
    requests, countdown = [], []
    def handler(request):
        requests.append((clock.now, request.method, request.url.path, request.content))
        return httpx.Response(429, headers={"Retry-After": "90"}) if len(requests) == 1 else httpx.Response(200)
    api, clock = simulated_client(handler)
    with api.upload_session(threading.Event(), countdown.append):
        api.request("POST", "/synthetic", data={"pgn": PGN})
    assert [row[0] for row in requests] == [0, 90]
    assert requests[0][1:] == requests[1][1:]
    assert countdown == list(range(90, -1, -1))
    assert api.interval == 2
    assert api._cancel is api._waiting is None
    api.close()


def test_repeated_429_increases_waits_without_extra_server_probes():
    starts = []
    def handler(request):
        starts.append(clock.now)
        return httpx.Response(429 if len(starts) < 4 else 200)
    api, clock = simulated_client(handler)
    with api.upload_session(threading.Event(), lambda _: None):
        api.request("POST", "/synthetic")
    assert starts == [0, 60, 180, 420]
    assert api.interval == 4
    api.close()


def test_stop_during_countdown_does_not_send_retry_or_allow_early_other_request():
    requests = []
    cancel = threading.Event()
    api, clock = simulated_client(lambda request: requests.append(request) or httpx.Response(429))
    with api.upload_session(cancel, lambda _: cancel.set()):
        with pytest.raises(RequestCancelled):
            api.request("POST", "/synthetic")
    with pytest.raises(RateLimited):
        api.request("GET", "/synthetic")
    assert len(requests) == 1
    api.close()


def test_stop_during_normal_spacing_does_not_send_next_request():
    requests = []
    cancel = threading.Event()
    api, clock = simulated_client(lambda request: requests.append(request) or httpx.Response(200))
    with api.upload_session(cancel, lambda _: None):
        api.request("GET", "/synthetic")
        api._sleep = lambda _: cancel.set()
        with pytest.raises(RequestCancelled):
            api.request("POST", "/synthetic")
    assert len(requests) == 1
    api.close()


def test_automatic_retry_never_repeats_ambiguous_post_timeout():
    requests = []
    def handler(request):
        requests.append(request)
        raise httpx.ReadTimeout("Synthetic timeout")
    api, clock = simulated_client(handler)
    with api.upload_session(threading.Event(), lambda _: None):
        with pytest.raises(Uncertain):
            api.request("POST", "/synthetic")
    assert len(requests) == 1
    api.close()


def test_retry_after_accepts_http_date_and_rejects_invalid_values(monkeypatch):
    monkeypatch.setattr("lichess_study_creator.lichess.time.time", lambda: 1000000)
    assert Lichess.retry_delay(formatdate(1000120, usegmt=True)) == 120
    for value in (None, "garbage", "0", "-1", "10"):
        assert Lichess.retry_delay(value) == 60


def study_transport(backend, reject):
    from urllib.parse import parse_qs
    def handler(request):
        path = request.url.path
        if reject(request):
            return httpx.Response(429)
        if path == "/api/study/by/tester":
            import json
            return httpx.Response(200, text="\n".join(json.dumps(s) for s in backend.list_studies("tester")))
        if path == "/api/study":
            form = parse_qs(request.content.decode())
            return httpx.Response(200, json={"id": backend.create(form["name"][0])})
        if path.startswith("/study/"):
            study = backend.study_details(path.split("/")[-1])
            return httpx.Response(200, json={"study": {"id": study.id, "name": study.name,
                "ownerId": study.owner, "chapters": study.chapters}})
        parts = path.split("/")
        if path.endswith(".pgn"):
            study_id = parts[3].removesuffix(".pgn")
            chapter_id = parts[4].removesuffix(".pgn") if len(parts) == 5 else None
            return httpx.Response(200, text=backend.export(study_id, chapter_id))
        if path.endswith("/import-pgn"):
            form = parse_qs(request.content.decode())
            return httpx.Response(200, json={"chapters": [backend.upload(parts[3], form["pgn"][0], form["name"][0])]})
        assert request.method == "DELETE"
        backend.delete_starter(parts[3], parts[4])
        return httpx.Response(204)
    return handler


def test_batch_resumes_rejected_upload_cleanup_and_rollover_without_duplicates(tmp_path):
    store = Store(tmp_path / "app.sqlite3")
    for index in range(65):
        game = one_game(PGN.replace("Alice", f"Player {index}"))
        store.add(game.raw, game.name, game.fingerprint)
    backend = FakeApi()
    rejected = set()
    calls, countdown = [], []
    def reject(request):
        calls.append((clock.now, request.method, request.url.path))
        key = None
        if request.method == "DELETE":
            key = "cleanup"
        elif request.url.path.endswith("/import-pgn") and backend.upload_calls == 1:
            key = "chapter"
        elif request.url.path == "/api/study" and backend.create_calls == 1:
            key = "rollover"
        if key and key not in rejected:
            rejected.add(key)
            return True
        return False
    api, clock = simulated_client(study_transport(backend, reject))
    uploader = Uploader(api, store, "tester", lambda *_: pytest.fail("Unexpected prompt"),
                        lambda *_: None, threading.Event(), countdown.append)
    uploader.run(store.games(), new_name="Batch")
    assert rejected == {"cleanup", "chapter", "rollover"}
    assert countdown.count(60) == 3 and countdown.count(0) == 3
    assert backend.create_calls == 2 and backend.upload_calls == 65
    created = [s for key, s in backend.studies.items() if key != "study001"]
    assert [s["name"] for s in created] == ["Batch pt 1", "Batch pt 2"]
    assert [len(s["chapters"]) for s in created] == [64, 1]
    assert all(row["status"] == "success" for row in store.games())
    assert all(later[0] - earlier[0] >= 1 for earlier, later in zip(calls, calls[1:]))
    api.close()


def test_stopped_rate_limited_game_remains_ready_and_can_resume(tmp_path):
    store = Store(tmp_path / "app.sqlite3")
    game = one_game(PGN)
    key = store.add(game.raw, game.name, game.fingerprint)
    cancel = threading.Event()
    backend = FakeApi()
    reject_upload = True
    api, clock = simulated_client(study_transport(backend,
        lambda request: reject_upload and request.url.path.endswith("/import-pgn")))
    uploader = Uploader(api, store, "tester", lambda *_: True, lambda *_: None, cancel, lambda _: cancel.set())
    uploader.run(store.games(), "study001")
    assert backend.upload_calls == 0
    assert store.game_state(key)["status"] == "ready" and store.game_state(key)["selected"]
    assert store.attempt(key)["state"] == "failed"
    reject_upload = False
    cancel.clear()
    uploader.waiting = lambda _: None
    uploader.run(store.games(), "study001")
    assert backend.upload_calls == 1
    assert store.game_state(key)["status"] == "success"
    api.close()
