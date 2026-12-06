"""Release boundaries: never publish working data, and verify source archives."""
import importlib.util
import json
from pathlib import Path
import zipfile

import pytest

spec = importlib.util.spec_from_file_location("prepare_release", Path(__file__).resolve().parents[1] / "scripts/prepare_release.py")
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


def test_portable_allowlist_excludes_working_data_and_unrelated_files(tmp_path):
    app = tmp_path / "dist/Lichess Study Creator"
    app.mkdir(parents=True)
    for name in release.PUBLIC_DOCS:
        (tmp_path / name).write_text("Public guide")
        (app / name).write_text("Public guide")
    (app / "Lichess Study Creator.exe").write_bytes(b"synthetic executable")
    (app / "_internal").mkdir()
    (app / "_internal/runtime.dll").write_bytes(b"synthetic runtime")
    (app / "data").mkdir()
    private = app / "data/app.sqlite3"
    private.write_bytes(b"private working database")
    (app / "private-notes.txt").write_text("Private notes")
    files = release.portable_files(tmp_path, {"files": [["runtime.dll", "ignored", "BINARY"]]})
    output = tmp_path / "portable.zip"
    release.write_archive(output, files)
    with zipfile.ZipFile(output) as archive:
        assert "_internal/runtime.dll" in archive.namelist()
        assert not any("data/" in name or "private" in name for name in archive.namelist())
    assert private.read_bytes() == b"private working database"
    assert (app / "private-notes.txt").read_text() == "Private notes"


@pytest.mark.parametrize("name", ["data/app.sqlite3", "notes.pgn", "dist/app.exe", ".env.local", "build/log.txt", "../secret", "C:/secret"])
def test_private_and_unsafe_source_files_are_rejected(name):
    with pytest.raises(ValueError):
        release.public_source(name)


def test_cached_dependency_must_match_published_digest(tmp_path):
    (tmp_path / "dependencies").mkdir()
    archive = tmp_path / "dependencies/library.tar.gz"
    archive.write_bytes(b"synthetic source archive")
    record = {"filename": archive.name, "sha256": release.sha256(archive)}
    (tmp_path / "dependency-sources.json").write_text(json.dumps({"sources": [record]}))
    assert release.dependency_files(tmp_path) == {archive.name: archive}
    archive.write_bytes(b"changed contents")
    with pytest.raises(ValueError, match="checksum"):
        release.dependency_files(tmp_path)


def test_stale_bundled_guide_blocks_publication(tmp_path):
    app = tmp_path / "dist/Lichess Study Creator"
    app.mkdir(parents=True)
    for name in release.PUBLIC_DOCS:
        (tmp_path / name).write_text("Current")
        (app / name).write_text("Current")
    (app / "Lichess Study Creator.exe").write_bytes(b"synthetic")
    (app / "START HERE.txt").write_text("Out of date")
    with pytest.raises(ValueError, match="stale"):
        release.portable_files(tmp_path, {"files": []})
