import threading
from contextlib import nullcontext
import pytest
from lichess_study_creator.storage import Store
from lichess_study_creator.pgn import one_game
from lichess_study_creator.lichess import Study, ApiError, Uncertain
from lichess_study_creator.uploads import Uploader

PGN = '[White "Alice"]\n[Black "Bob"]\n[Result "*"]\n\n1. e4 e5 *'
EMPTY = '[Result "*"]\n\n*'


class FakeApi:
    def __init__(self):
        self.studies = {"study001": {"name": "Existing", "chapters": [{"id": "chap0001", "name": "Existing", "pgn": EMPTY}]}}
        self.upload_calls = 0
        self.create_calls = 0
        self.deleted = []
        self.timeout = False
        self.no_commit = False
        self.truncate = False
        self.details_calls = []
        self.exports = []

    def upload_session(self, cancel, waiting):
        return nullcontext()

    def account(self):
        return {"id": "tester", "username": "Tester"}

    def study_details(self, study_id):
        self.details_calls.append(study_id)
        s = self.studies[study_id]
        return Study(study_id, s["name"], list(s["chapters"]), "tester")

    def list_studies(self, account):
        return [{"id": key, "name": value["name"]} for key, value in self.studies.items()]

    def create(self, name):
        self.create_calls += 1
        key = f"new{self.create_calls:05d}"
        self.studies[key] = {"name": name, "chapters": [{"id": f"zero{self.create_calls:04d}", "name": "Chapter 1", "pgn": EMPTY}]}
        return key

    def export(self, study_id, chapter_id=None):
        self.exports.append((study_id, chapter_id))
        chapters = self.studies[study_id]["chapters"]
        return "\n\n".join(c["pgn"] for c in chapters if not chapter_id or c["id"] == chapter_id)

    def upload(self, study_id, pgn, name):
        self.upload_calls += 1
        assert len(self.studies[study_id]["chapters"]) < 64
        chapter = {"id": f"sent{self.upload_calls:04d}", "name": name, "status": "*", "pgn": "1. e4 *" if self.truncate else pgn}
        if not self.no_commit:
            self.studies[study_id]["chapters"].append(chapter)
        if self.timeout:
            raise Uncertain("Synthetic timeout")
        return chapter

    def delete_starter(self, study_id, chapter_id):
        self.deleted.append(chapter_id)
        self.studies[study_id]["chapters"] = [c for c in self.studies[study_id]["chapters"] if c["id"] != chapter_id]


def setup(tmp_path, ask=lambda *_: True):
    store = Store(tmp_path / "test.sqlite3")
    game = one_game(PGN)
    store.add(game.raw, game.name, game.fingerprint)
    api = FakeApi()
    return store, api, Uploader(api, store, "tester", ask, lambda *_: None, threading.Event())


def test_normal_upload_and_retry_do_not_duplicate(tmp_path):
    store, api, uploader = setup(tmp_path)
    uploader.run(store.games(), "study001")
    assert store.games()[0]["status"] == "success"
    uploader.run(store.games(), "study001")
    assert api.upload_calls == 1
    assert api.deleted == []


def test_duplicate_selection_can_be_skipped(tmp_path):
    store, api, uploader = setup(tmp_path, lambda *_: False)
    game = one_game(PGN)
    store.add(game.raw, game.name, game.fingerprint)
    uploader.run(store.games(), "study001")
    assert [r["status"] for r in store.games()] == ["success", "skipped"]
    assert api.upload_calls == 1


def test_destination_duplicate_can_be_uploaded_when_chosen(tmp_path):
    store, api, uploader = setup(tmp_path)
    api.studies["study001"]["chapters"][0]["pgn"] = PGN
    uploader.run(store.games(), "study001")
    assert api.upload_calls == 1


def test_new_study_removes_only_its_empty_starter(tmp_path):
    store, api, uploader = setup(tmp_path)
    study_id = uploader.run(store.games(), new_name="New private study")
    assert len(api.studies[study_id]["chapters"]) == 1
    assert api.deleted == ["zero0001"]


def test_capacity_rollover_is_automatic_and_preserves_order(tmp_path):
    store, api, uploader = setup(tmp_path, lambda *_: pytest.fail("Rollover must not ask for confirmation"))
    api.studies["study001"]["chapters"] = [{"id": f"old{i:05d}", "name": "Existing", "pgn": EMPTY} for i in range(64)]
    result = uploader.run(store.games(), "study001")
    assert result != "study001" and api.create_calls == 1
    assert len(api.studies["study001"]["chapters"]) == 64
    assert len(api.studies[result]["chapters"]) == 1


def test_cancellation_before_rollover_preserves_queue(tmp_path):
    store, api, uploader = setup(tmp_path)
    api.studies["study001"]["chapters"] = [{"id": f"old{i:05d}", "name": "Existing", "pgn": EMPTY} for i in range(64)]
    original_details = api.study_details
    def cancel_after_details(study_id):
        study = original_details(study_id)
        uploader.cancel.set()
        return study
    api.study_details = cancel_after_details
    uploader.run(store.games(), "study001")
    assert api.create_calls == 0 and api.upload_calls == 0
    assert store.games()[0]["status"] == "ready"


def test_timeout_after_server_commit_is_reconciled(tmp_path):
    store, api, uploader = setup(tmp_path)
    api.timeout = True
    uploader.run(store.games(), "study001")
    assert store.games()[0]["status"] == "success"
    assert api.upload_calls == 1


def test_unknown_timeout_is_never_blindly_retried(tmp_path):
    store, api, uploader = setup(tmp_path)
    api.timeout = api.no_commit = True
    with pytest.raises(Uncertain):
        uploader.run(store.games(), "study001")
    with pytest.raises(Uncertain):
        uploader.run(Store(store.path).games(), "study001")
    assert api.upload_calls == 1
    assert store.games()[0]["status"] == "uncertain"


def test_successful_response_continues_batch_without_comparing_chapters(tmp_path):
    store, api, uploader = setup(tmp_path)
    game = one_game(PGN.replace("Alice", "Carol"))
    store.add(game.raw, game.name, game.fingerprint)
    api.truncate = True
    uploader.run(store.games(), "study001")
    assert [row["status"] for row in store.games()] == ["success", "success"]
    assert api.upload_calls == 2
    assert all(chapter is None for _, chapter in api.exports)
    uploader.run(store.games(), "study001")
    assert api.upload_calls == 2


def test_old_discrepancy_reconciliation_uses_chapter_id_without_comparison(tmp_path):
    store, api, uploader = setup(tmp_path)
    row = store.games()[0]
    store.begin_attempt(row["id"], "study001", ["chap0001"], "tester")
    api.truncate = True
    chapter = api.upload("study001", row["pgn"], row["name"])
    store.finish_attempt(row["id"], "discrepancy", chapter["id"])
    store.update(row["id"], status="discrepancy", study="study001", chapter=chapter["id"])
    uploader.run(store.games(), "study001")
    assert store.games()[0]["status"] == "success"
    assert api.upload_calls == 1 and api.exports == []


def test_missing_old_upload_is_not_assumed_successful_or_resent(tmp_path):
    store, api, uploader = setup(tmp_path)
    row = store.games()[0]
    store.begin_attempt(row["id"], "study001", ["chap0001"], "tester")
    store.finish_attempt(row["id"], "pending", "missing1")
    with pytest.raises(Uncertain):
        uploader.run(store.games(), "study001")
    assert api.upload_calls == 0


def test_new_study_still_removes_starter_when_uploaded_content_is_different(tmp_path):
    store, api, uploader = setup(tmp_path)
    api.truncate = True
    study_id = uploader.run(store.games(), new_name="Private study")
    assert store.games()[0]["status"] == "success"
    assert len(api.studies[study_id]["chapters"]) == 1
    assert api.deleted == ["zero0001"]
    assert (study_id, "sent0001") not in api.exports


def test_batch_reads_destination_once_then_tracks_chapter_ids_locally(tmp_path):
    store, api, uploader = setup(tmp_path)
    for player in ("Carol", "Dave"):
        game = one_game(PGN.replace("Alice", player))
        store.add(game.raw, game.name, game.fingerprint)
    uploader.run(store.games(), "study001")
    assert api.upload_calls == 3
    assert api.details_calls == ["study001"]
    assert api.exports == [("study001", None)]
    import json
    assert [json.loads(store.attempt(row["id"])["baseline"]) for row in store.games()] == [
        ["chap0001"], ["chap0001", "sent0001"], ["chap0001", "sent0001", "sent0002"]]


def test_cached_chapter_count_rolls_over_when_batch_fills_study(tmp_path):
    store, api, uploader = setup(tmp_path)
    game = one_game(PGN.replace("Alice", "Carol"))
    store.add(game.raw, game.name, game.fingerprint)
    api.studies["study001"]["chapters"] = [{"id": f"old{i:05d}", "name": "Existing", "pgn": EMPTY} for i in range(63)]
    study_id = uploader.run(store.games(), "study001")
    assert len(api.studies["study001"]["chapters"]) == 64
    assert study_id != "study001"
    assert len(api.studies[study_id]["chapters"]) == 1
    assert api.details_calls.count("study001") == 1
    assert all(row["status"] == "success" for row in store.games())


def test_cached_new_study_drops_deleted_starter_from_upload_baseline(tmp_path):
    store, api, uploader = setup(tmp_path)
    game = one_game(PGN.replace("Alice", "Carol"))
    store.add(game.raw, game.name, game.fingerprint)
    study_id = uploader.run(store.games(), new_name="New study")
    import json
    assert json.loads(store.attempt(store.games()[1]["id"])["baseline"]) == ["sent0001"]
    assert len(api.studies[study_id]["chapters"]) == 2
    assert api.exports.count((study_id, None)) == 1


def test_interrupted_journal_can_recover_after_restart(tmp_path):
    store, api, uploader = setup(tmp_path)
    row = store.games()[0]
    store.begin_attempt(row["id"], "study001", ["chap0001"], "tester")
    api.upload("study001", row["pgn"], row["name"])
    uploader.store = Store(store.path)
    uploader.run(uploader.store.games(), "study001")
    assert store.games()[0]["status"] == "success" and api.upload_calls == 1


@pytest.mark.parametrize("count, expected_names, expected_sizes", [
    (1, ["Batch"], [1]),
    (64, ["Batch"], [64]),
    (65, ["Batch pt 1", "Batch pt 2"], [64, 1]),
    (130, ["Batch pt 1", "Batch pt 2", "Batch pt 3"], [64, 64, 2]),
])
def test_part_names_apply_only_to_multi_study_batches(tmp_path, count, expected_names, expected_sizes):
    store, api, uploader = setup(tmp_path, lambda *_: pytest.fail("Unique games should continue without prompts"))
    for index in range(1, count):
        game = one_game(PGN.replace("Alice", f"Player {index}"))
        store.add(game.raw, game.name, game.fingerprint)
    uploader.run(store.games(), new_name="Batch")
    created = [value for key, value in api.studies.items() if key != "study001"]
    assert [study["name"] for study in created] == expected_names
    assert [len(study["chapters"]) for study in created] == expected_sizes
    assert api.upload_calls == count
    assert all(row["status"] == "success" for row in store.games())
    assert all(" pt " not in chapter["name"] for study in created for chapter in study["chapters"])


def test_skipping_selection_duplicates_can_keep_a_single_plain_study_name(tmp_path):
    store, api, uploader = setup(tmp_path, lambda *_: False)
    for _ in range(64):
        game = one_game(PGN)
        store.add(game.raw, game.name, game.fingerprint)
    study_id = uploader.run(store.games(), new_name="Batch")
    assert api.studies[study_id]["name"] == "Batch"
    assert api.upload_calls == 1 and api.create_calls == 1


def test_existing_part_continues_same_series_without_repeating_suffix(tmp_path):
    store, api, uploader = setup(tmp_path)
    api.studies["study001"]["name"] = "Batch pt 2"
    api.studies["study001"]["chapters"] = [{"id": f"old{i:05d}", "name": "Existing", "pgn": EMPTY} for i in range(64)]
    result = uploader.run(store.games(), "study001", new_name="Unrelated stale entry")
    assert api.studies[result]["name"] == "Batch pt 3"
