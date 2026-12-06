"""Prepare clean publication archives from the canonical app and staged source.

No visible windows, account requests, local server, user-data mutation, or backup.
Dependency downloads require the explicit --download-sources option.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import tempfile
import zipfile


ROOT = Path(__file__).resolve().parents[1]
PUBLIC_DOCS = ("START HERE.txt", "THIRD_PARTY_NOTICES.txt", "LICENSE", "COPYRIGHT.txt", "SOURCE_CODE.txt")
PRIVATE_PARTS = {"data", ".git", ".venv", "__pycache__", ".pytest_cache", ".codex", ".agents"}
PRIVATE_SUFFIXES = {".pgn", ".db", ".sqlite3", ".log", ".env"}


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def safe_name(name):
    name = name.replace("\\", "/")
    path = PurePosixPath(name)
    if path.is_absolute() or not path.parts or ".." in path.parts or ":" in name:
        raise ValueError("Unsafe archive path")
    return path


def public_source(name):
    path = safe_name(name)
    parts = {p.lower() for p in path.parts}
    lower = path.name.lower()
    if (parts & (PRIVATE_PARTS | {"build", "dist", "dependencies"})
            or path.suffix.lower() in PRIVATE_SUFFIXES
            or lower.startswith((".env", "app.sqlite3", "app.db"))
            or lower == "app.lock"):
        raise ValueError(f"Private or generated file is staged: {name}")
    return path


def portable_files(root, manifest):
    app = root / "dist/Lichess Study Creator"
    names = ["Lichess Study Creator.exe", *PUBLIC_DOCS]
    for name, _, kind in manifest["files"]:
        if kind == "SYMLINK":
            raise ValueError("Unexpected runtime symlink")
        relative = safe_name(name)
        if {p.lower() for p in relative.parts} & PRIVATE_PARTS:
            raise ValueError("Private path in runtime manifest")
        if relative.suffix.lower() in PRIVATE_SUFFIXES:
            raise ValueError("Private file in runtime manifest")
        names.append("_internal/" + relative.as_posix())
    result = {}
    for name in names:
        path = app / name
        if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(app.resolve()):
            raise ValueError(f"Missing or unsafe package member: {name}")
        result[name] = path
    for name in PUBLIC_DOCS:
        if sha256(root / name) != sha256(result[name]):
            raise ValueError(f"Bundled {name} is stale; update the canonical app first.")
    return result


def staged_files(root):
    output = subprocess.check_output(["git", "ls-files", "-z"], cwd=root)
    names = [name.decode("utf-8") for name in output.split(b"\0") if name]
    subprocess.run(["git", "diff", "--exit-code", "--quiet"], cwd=root, check=True)
    result = {}
    for name in names:
        relative = public_source(name)
        path = root / relative
        if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
            raise ValueError(f"Missing or unsafe source file: {name}")
        result[relative.as_posix()] = path
    for name in ("LICENSE", "pyproject.toml", "dependency-sources.json", "scripts/build.ps1"):
        if name not in result:
            raise ValueError(f"Required project file is not staged: {name}")
    return result


def dependency_files(root, allow_download=False):
    records = json.loads((root / "dependency-sources.json").read_text(encoding="utf-8"))["sources"]
    result = {}
    for record in records:
        filename = safe_name(record["filename"])
        if len(filename.parts) != 1:
            raise ValueError("Dependency filename must be a basename")
        candidates = [root / "dependencies" / filename, root / "build/dependency-sources" / filename]
        path = next((p for p in candidates if p.is_file()), candidates[-1])
        if not path.exists():
            if not allow_download:
                raise ValueError(f"Missing {filename}; use --download-sources to retrieve the pinned public archive.")
            import httpx
            if not record["url"].startswith("https://"):
                raise ValueError("Dependency URL must use HTTPS")
            path.parent.mkdir(parents=True, exist_ok=True)
            with httpx.stream("GET", record["url"], follow_redirects=True, timeout=60) as response:
                response.raise_for_status()
                with path.open("wb") as stream:
                    for chunk in response.iter_bytes(1024 * 1024):
                        stream.write(chunk)
        if path.is_symlink() or sha256(path) != record["sha256"]:
            raise ValueError(f"Dependency checksum mismatch: {filename}")
        result[filename.as_posix()] = path
    return result


def write_archive(target, members):
    """Overwrite the one canonical ZIP; include only caller-validated members."""
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for name, path in sorted(members.items()):
            safe_name(name)
            compression = zipfile.ZIP_STORED if path.suffix.lower() in {".xz", ".gz", ".zip"} else zipfile.ZIP_DEFLATED
            archive.write(path, name, compress_type=compression)
    with zipfile.ZipFile(target) as archive:
        if archive.testzip() is not None or set(archive.namelist()) != set(members):
            raise ValueError("Archive integrity verification failed")
        for name, path in members.items():
            with archive.open(name) as member:
                if hashlib.file_digest(member, "sha256").hexdigest() != sha256(path):
                    raise ValueError(f"Archive member mismatch: {name}")


def verify_portable_archive(target, root):
    """Exercise a pristine extraction offscreen, then remove test intermediates."""
    cache = (root / "build").resolve()
    with tempfile.TemporaryDirectory(prefix="package-check-", dir=cache) as temporary:
        staging = Path(temporary).resolve()
        if not staging.is_relative_to(cache):
            raise ValueError("Package test must stay in the build cache")
        with zipfile.ZipFile(target) as archive:
            for member in archive.infolist():
                path = staging / safe_name(member.filename)
                if not path.resolve().is_relative_to(staging):
                    raise ValueError("Unsafe package test path")
                path.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(member) as source, path.open("wb") as output:
                    shutil.copyfileobj(source, output)
        app = staging / "Lichess Study Creator"
        if (app / "data").exists():
            raise ValueError("The portable archive contains user storage")
        report = staging / "smoke.json"
        env = os.environ.copy()
        env["QT_QPA_PLATFORM"] = "offscreen"
        result = subprocess.run([str(app / "Lichess Study Creator.exe"), "--self-test", str(report)],
                                env=env, creationflags=subprocess.CREATE_NO_WINDOW,
                                capture_output=True, timeout=120)
        checks = json.loads(report.read_text(encoding="utf-8")) if report.exists() else {}
        if result.returncode or not checks.get("ok") or (app / "data").exists():
            raise ValueError(f"Pristine portable self-test failed: {checks.get('error', result.returncode)}")
        return checks


def prepare(root=ROOT, allow_download=False):
    source = staged_files(root)
    dependencies = dependency_files(root, allow_download)
    runtime = json.loads((root / "build/runtime-manifest.json").read_text(encoding="utf-8"))
    portable = portable_files(root, runtime)
    verification = json.loads((root / "build/package-verification.json").read_text(encoding="utf-8"))
    if not verification["smoke_test"]["ok"] or sha256(portable["Lichess Study Creator.exe"]) != verification["executable_sha256"]:
        raise ValueError("The canonical executable has not passed package verification.")
    # All prerequisites and input hashes are checked before replacing either ZIP.
    portable_members = {"Lichess Study Creator/" + name: path for name, path in portable.items()}
    source_members = {"Lichess Study Creator-source/" + name: path for name, path in source.items()}
    source_members.update({"Lichess Study Creator-source/dependencies/" + name: path for name, path in dependencies.items()})
    outputs = [(root / "dist/Lichess Study Creator-portable.zip", portable_members),
               (root / "dist/Lichess Study Creator-source.zip", source_members)]
    for target, members in outputs:
        write_archive(target, members)
    smoke = verify_portable_archive(outputs[0][0], root)
    sums = "".join(f"{sha256(target)}  {target.name}\n" for target, _ in outputs)
    (root / "dist/SHA256SUMS.txt").write_text(sums, encoding="utf-8")
    report = {"verified": True, "private_user_data_included": False, "pristine_portable_self_test": smoke,
              "artifacts": [{"name": target.name, "sha256": sha256(target), "bytes": target.stat().st_size,
                             "files": len(members)} for target, members in outputs]}
    (root / "build/release-verification.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download-sources", action="store_true")
    arguments = parser.parse_args()
    prepare(allow_download=arguments.download_sources)
