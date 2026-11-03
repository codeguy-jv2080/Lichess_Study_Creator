"""Assemble one canonical portable folder without deleting or touching data/."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist" / "Analyze with Lichess"


def assemble():
    manifest = json.loads((ROOT / "build/runtime-manifest.json").read_text(encoding="utf-8"))
    DIST.mkdir(parents=True, exist_ok=True)
    internal = (DIST / "_internal").resolve()
    runtime_names = {name.replace('\\', '/').lower() for name, _, _ in manifest["files"]}
    # Remove only obsolete compiler-generated ICU files from the initial build.
    # User storage is exclusively under data/ and is never touched.
    for obsolete in ("icuuc.dll", "icudt78.dll"):
        target = (internal / obsolete).resolve()
        if obsolete not in runtime_names and target.is_relative_to(internal) and target.is_file():
            target.unlink()
    for name, source, kind in manifest["files"]:
        target = (internal / name).resolve()
        if not target.is_relative_to(internal):
            raise RuntimeError("Unsafe runtime target")
        if kind == "SYMLINK":
            raise RuntimeError("Unexpected symbolic link in Windows build")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    # Replace the executable only after its dependencies have been copied.
    compiler_exe = Path(manifest["executable"]).resolve()
    if not compiler_exe.is_relative_to((ROOT / "build").resolve()):
        raise RuntimeError("Compiler executable is outside the build cache")
    shutil.copy2(compiler_exe, DIST / "Analyze with Lichess.exe")
    for name in ("START HERE.txt", "THIRD_PARTY_NOTICES.txt", "LICENSE", "COPYRIGHT.txt", "SOURCE_CODE.txt"):
        shutil.copy2(ROOT / name, DIST / name)


def verify():
    executable = DIST / "Analyze with Lichess.exe"
    for relative in ["Analyze with Lichess.exe", "_internal/python312.dll", "_internal/PySide6/Qt6Widgets.dll", "START HERE.txt",
                     "LICENSE", "COPYRIGHT.txt", "SOURCE_CODE.txt", "_internal/licenses/upstream/qtbase.txt",
                     "_internal/licenses/upstream/pyside-setup.txt"]:
        if not (DIST / relative).is_file():
            raise RuntimeError(f"Missing runtime file: {relative}")
    # Local data may already exist after user operation. Never erase or export it.
    private = [p for p in DIST.rglob("*") if p.is_file() and "data" not in p.relative_to(DIST).parts
               and (p.suffix.lower() in {".sqlite3", ".db", ".pgn", ".log", ".env"} or p.name == "app.lock")]
    if private:
        raise RuntimeError("Unexpected private runtime files outside the data folder")
    report = ROOT / "build/package-smoke.json"
    result = subprocess.run([str(executable), "--self-test", str(report)],
                            creationflags=subprocess.CREATE_NO_WINDOW, capture_output=True, timeout=120)
    if result.returncode or not report.exists() or not json.loads(report.read_text())["ok"]:
        detail = result.stderr.decode(errors="replace")
        raise RuntimeError(f"Packaged offscreen smoke test failed (exit {result.returncode}). {detail} Inspect build/package-smoke.json.")
    metadata = {"executable_sha256": hashlib.sha256(executable.read_bytes()).hexdigest(),
                "file_count": sum(p.is_file() for p in DIST.rglob('*')),
                "smoke_test": json.loads(report.read_text()), "contains_user_data": (DIST / 'data').exists()}
    (ROOT / "build/package-verification.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    print(json.dumps(metadata, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--assemble", action="store_true")
    args = parser.parse_args()
    if args.assemble:
        assemble()
    verify()
