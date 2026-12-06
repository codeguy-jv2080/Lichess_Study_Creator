from pathlib import Path
import sqlite3
import pytest
from lichess_study_creator.storage import Store
from lichess_study_creator.credentials import protect, unprotect


def test_new_storage_and_reopen_preserve_data(tmp_path):
    path = tmp_path / "app.sqlite3"
    store = Store(path)
    assert store.games() == [] and store.get("connection") is None
    store.set("theme", "dark")
    key = store.add("1. e4 *", "Test", "hash")
    store.begin_attempt(key, "abcdefgh", ["chapter1"], "tester")
    reopened = Store(path)
    assert reopened.get("theme") == "dark"
    assert reopened.attempt(key)["state"] == "pending"
    assert reopened.games()[0]["status"] == "pending"
    assert list(tmp_path.iterdir()) == [path]


def test_stores_are_independent(tmp_path):
    a, b = Store(tmp_path / "portable" / "app.sqlite3"), Store(tmp_path / "separate" / "app.sqlite3")
    a.set("theme", "dark")
    assert b.get("theme") is None


def test_future_schema_is_not_reset(tmp_path):
    path = tmp_path / "app.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute("PRAGMA user_version=999")
    with pytest.raises(RuntimeError, match="newer"):
        Store(path)
    with sqlite3.connect(path) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 999


def test_windows_protected_credentials():
    token = "synthetic-test-credential-not-a-real-token"
    encrypted = protect(token)
    assert token not in encrypted
    assert unprotect(encrypted) == token


def test_old_comparison_flags_become_uploaded_without_losing_data(tmp_path):
    path = tmp_path / "app.sqlite3"
    store = Store(path)
    store.set("theme", "dark")
    store.set("connection", {"token": "synthetic-protected-value"})
    key = store.add("1. e4 *", "My chapter", "hash")
    store.begin_attempt(key, "study001", ["starter1"], "tester")
    store.finish_attempt(key, "discrepancy", "chapter1")
    store.update(key, status="discrepancy", study="study001", chapter="chapter1", message="Tag changed")
    # Simulate the version-1 schema this update must preserve.
    with store.connect() as db:
        db.execute("ALTER TABLE games DROP COLUMN listed")
        db.execute("PRAGMA user_version=1")
    reopened = Store(path)
    row = reopened.games()[0]
    assert row["status"] == "success" and row["selected"] == 0
    assert row["pgn"] == "1. e4 *" and row["name"] == "My chapter"
    assert row["chapter"] == "chapter1" and reopened.attempt(key)["state"] == "success"
    assert reopened.get("theme") == "dark"
    assert reopened.get("connection") == {"token": "synthetic-protected-value"}
    assert list(tmp_path.iterdir()) == [path]


def test_unrecorded_discrepancy_is_not_migrated_to_success(tmp_path):
    path = tmp_path / "app.sqlite3"
    store = Store(path)
    key = store.add("1. e4 *", "Test", "hash")
    store.update(key, status="discrepancy")
    assert Store(path).games()[0]["status"] == "discrepancy"


def test_clear_list_preserves_upload_records_settings_and_stays_clear(tmp_path):
    path = tmp_path / "app.sqlite3"
    store = Store(path)
    store.set("theme", "dark")
    store.set("connection", {"token": "synthetic-protected-value"})
    store.set("last_study", "study001")
    key = store.add("1. e4 *", "Test", "hash")
    store.begin_attempt(key, "study001", ["starter1"], "tester")
    store.finish_attempt(key, "success", "chapter1")
    store.clear_list()
    reopened = Store(path)
    assert reopened.games() == []
    assert reopened.attempt(key)["chapter"] == "chapter1"
    assert reopened.get("theme") == "dark" and reopened.get("last_study") == "study001"
    assert reopened.get("connection") == {"token": "synthetic-protected-value"}
    with reopened.connect() as db:
        assert db.execute("SELECT pgn FROM games WHERE id=?", (key,)).fetchone()[0] == "1. e4 *"
    reopened.add("1. d4 *", "Next", "new-hash")
    assert len(reopened.games()) == 1
    assert list(tmp_path.iterdir()) == [path]


def test_random_selection_is_exact_and_excludes_hidden_and_invalid_games(tmp_path):
    store = Store(tmp_path / "app.sqlite3")
    hidden = store.add("1. e4 *", "Hidden", "hidden")
    store.clear_list()
    invalid = store.add("bad", "Invalid", "invalid", "Invalid PGN")
    for index in range(400):
        store.add("1. e4 *", f"Game {index}", str(index))
    original = [(row["id"], row["pgn"], row["name"], row["status"]) for row in store.games()]
    chosen = store.select_random_games(300)
    assert len(chosen) == 300 and hidden not in chosen and invalid not in chosen
    assert {row["id"] for row in store.games() if row["selected"]} == chosen
    assert [(row["id"], row["pgn"], row["name"], row["status"]) for row in store.games()] == original
    assert {row["id"] for row in Store(store.path).games() if row["selected"]} == chosen
    for invalid_count in (0, 401, -1, True):
        with pytest.raises(ValueError):
            store.select_random_games(invalid_count)
        assert {row["id"] for row in store.games() if row["selected"]} == chosen
