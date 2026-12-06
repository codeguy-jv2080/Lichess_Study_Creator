# Preparing a release

The current edition is the portable Windows x64 application. There is no installer. The canonical working folder is `dist/Lichess Study Creator`; updates preserve its executable name and local `data` directory.

Version **0.2.0** rebrands Analyze with Lichess. The build adopts the original `dist/Analyze with Lichess` folder by renaming it in place after compilation, retaining `data` and renaming the EXE. It checks both process names and refuses to merge two existing distribution folders. The original OAuth client identifier is retained. No schema or encryption change is required. Update existing shortcuts to the new EXE; no additional launcher is created.

The historical **v0.1.0** GitHub release, tag, and assets remain unchanged. Preparing 0.2.0 locally does not authorize publishing it. When publication is explicitly requested, publish a new matching release and update the README's download status. Repository visibility stays private unless separately authorized; existing workflows and GitLab configuration are outside the rebrand.

## Build and verify

Use the Python environment and pinned dependencies described in README.md. Close the app, then run:

```powershell
.\scripts\build.ps1
```

The build checks that the application is closed, runs offline/offscreen tests, updates the existing app folder, and runs its hidden self-test. It does not access a Lichess account, open a desktop window, reset data, or create backups.

The icon artwork is `assets/app-icon.svg`: a white knight and open book on solid blue. The build renders it into nine Windows icon sizes using `scripts/build_icon.py`. The generated `src/lichess_study_creator/resources/app-icon.ico` is embedded in the EXE and bundled for the window and taskbar. Keep the SVG, generated icon, and build script in the matching source archive.

The app supplies Windows with explicit pinning properties for its current EXE, bundled icon, display name, and application identity. Paths are resolved at launch, with no owner-specific paths in shared files. Existing pins are not modified automatically: unpin an old generic entry, launch the updated EXE, and pin it again. The package self-test reads back and clears the native properties on a hidden test window; the visible pinned icon still requires a manual check.

## Prepare the two downloads

Stage the intended project files in Git first. The source archive includes only staged, unchanged project files. Review the staged files for private data before proceeding.

```powershell
.\.venv\Scripts\python.exe scripts/prepare_release.py --download-sources
```

`--download-sources` explicitly permits downloading the public, checksum-pinned source archives listed in `dependency-sources.json`. It never contacts Lichess. If the archives are already available in `build/dependency-sources` or the source distribution's `dependencies` directory, omit that option for an offline run.

The script writes these canonical publication artifacts in `dist`, replacing the same filenames on later runs:

- **Lichess Study Creator-portable.zip** — the existing EXE, its required companion files, user guide, GPL license, notices, and source-access instructions.
- **Lichess Study Creator-source.zip** — the matching application source, build scripts, documentation, tests, license notices, and dependency source archives.
- **SHA256SUMS.txt** — SHA-256 hashes for both downloads.

The rebrand replaces the old local archive names with these names; do not retain a second current portable distribution. Historical GitHub assets keep their original names. If GitHub normalizes spaces in newly uploaded filenames, the published checksum file must use the actual asset names.

Only compiler-manifest runtime files and explicitly listed public documents enter the portable ZIP. The local app's `data` directory, credentials, games, settings, logs, and unrelated files are excluded; the working originals remain in place. A fresh extracted portable package creates empty storage on first use. Do not zip the working application folder manually.

The script verifies every ZIP entry and runs the portable ZIP's self-test offscreen from a temporary extraction in the build cache. That test extraction is removed afterward. It records a local verification report under `build`; the report is build output, not a user log or a published file. Dependency archive checksums and the staged source contents are checked before archives are replaced. No additional runnable distribution or launcher is retained.

## Publishing

Publish the source commit and **both** matching ZIPs plus their checksum file. Make source and binaries available to the same audience; keep the source archive available alongside the corresponding binary. GPL source obligations also apply when sharing the binary privately. SOURCE_CODE.txt explains the source archive and rebuilding to recipients.

Before reporting publication complete, verify the remote commit, access to each download, and each download's SHA-256 against SHA256SUMS.txt. The app is unsigned; do not describe it as signed or as an installer. Never include the owner's `data` directory. Preserve existing GitHub workflows and repository visibility.

Preparing these files does not publish them, create a GitHub repository, or change any remote service.
