"""The rename must retain one portable store and its Windows credentials."""
import importlib.util
from pathlib import Path
import sys

import pytest

from lichess_study_creator import paths
from lichess_study_creator.credentials import protect, unprotect
from lichess_study_creator.storage import Store


spec = importlib.util.spec_from_file_location(
    "verify_package", Path(__file__).resolve().parents[1] / "scripts/verify_package.py")
package = importlib.util.module_from_spec(spec)
spec.loader.exec_module(package)


def test_rebrand_keeps_existing_portable_store_and_encrypted_sign_in(tmp_path, monkeypatch):
    original = tmp_path / "dist/Analyze with Lichess"
    original.mkdir(parents=True)
    (original / "Analyze with Lichess.exe").write_bytes(b"synthetic executable")
    store = Store(original / "data/app.sqlite3")
    token = "synthetic-rebrand-test-token"
    store.set("connection", {"token": protect(token), "account": "synthetic-user"})
    store.set("theme", "dark")
    key = store.add("1. e4 *", "Unfinished game", "synthetic-fingerprint")
    store.begin_attempt(key, "study001", ["chapter1"], "synthetic-user")
    before = store.path.read_bytes()

    renamed = package.adopt_existing_distribution(tmp_path)
    assert not original.exists()
    assert sorted(p.name for p in (tmp_path / "dist").iterdir()) == ["Lichess Study Creator"]
    assert (renamed / "Lichess Study Creator.exe").read_bytes() == b"synthetic executable"
    assert (renamed / "data/app.sqlite3").read_bytes() == before
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(renamed / "Lichess Study Creator.exe"))
    reopened = Store(paths.data_dir() / "app.sqlite3")
    assert unprotect(reopened.get("connection")["token"]) == token
    assert reopened.get("theme") == "dark"
    assert reopened.attempt(key)["state"] == "pending"
    assert reopened.games()[0]["name"] == "Unfinished game"
    assert package.adopt_existing_distribution(tmp_path) == renamed
    assert list(renamed.glob("*.exe")) == [renamed / "Lichess Study Creator.exe"]


def test_rebrand_refuses_two_existing_distribution_folders(tmp_path):
    for name in ("Analyze with Lichess", "Lichess Study Creator"):
        folder = tmp_path / "dist" / name
        folder.mkdir(parents=True)
        (folder / "keep.txt").write_text(name)
    with pytest.raises(RuntimeError, match="Both app folders"):
        package.adopt_existing_distribution(tmp_path)
    for name in ("Analyze with Lichess", "Lichess Study Creator"):
        assert (tmp_path / "dist" / name / "keep.txt").read_text() == name


def test_rebrand_finishes_executable_rename_after_folder_was_renamed(tmp_path):
    folder = tmp_path / "dist/Lichess Study Creator"
    folder.mkdir(parents=True)
    (folder / "Analyze with Lichess.exe").write_bytes(b"synthetic executable")
    assert package.adopt_existing_distribution(tmp_path) == folder
    assert (folder / "Lichess Study Creator.exe").read_bytes() == b"synthetic executable"
    assert not (folder / "Analyze with Lichess.exe").exists()


def test_rebrand_refuses_duplicate_executables_without_changing_files(tmp_path):
    folder = tmp_path / "dist/Analyze with Lichess"
    folder.mkdir(parents=True)
    for name in ("Analyze with Lichess.exe", "Lichess Study Creator.exe"):
        (folder / name).write_text(name)
    with pytest.raises(RuntimeError, match="Both executable names"):
        package.adopt_existing_distribution(tmp_path)
    assert folder.exists()
    assert not (tmp_path / "dist/Lichess Study Creator").exists()
