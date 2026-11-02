# Analyze with Lichess

A portable Windows desktop app for uploading supplied PGN games to **Lichess studies**, one game per chapter. New studies are private by default. It does not download games, run an engine, or analyze games itself.

## Start the portable app

Open `dist/Analyze with Lichess` and double-click **Analyze with Lichess.exe**. No Python installation, terminal, or administrator access is required. Keep the executable and `_internal` folder together. See **START HERE.txt** for the first-upload steps.

This is the portable edition only. It is an unsigned x64 Windows build. No installer or extra launcher is created.

1. Connect to Lichess in your normal browser.
2. Open/drop PGN files or paste PGN text.
3. Select games and edit chapter names as needed.
4. Name a new private study, refresh your existing studies, or paste a study link.
5. Upload, review each game's status, and choose **Open study**.

Use **Clear list** to reset the working game list. Confirming clears the visible rows while retaining the connection, appearance, upload records, and destination. It does not delete source PGN files or Lichess studies. Retained records stay in the same SQLite database; no backup copies are made.

For a large multi-game PGN, use **Unselect all** below the list, then check only the games you want to upload or export. **Select N games…** lets you enter a count, such as 300: it checks that many valid games at random and unchecks the rest, keeping the original list order. **Select all** checks every valid game; **Select all ready** checks only unfinished games. These controls change checkmarks without removing games or contacting Lichess. The selected count updates as you check individual games. Loading a file or changing selection never starts an upload; **Upload selected games** sends only the checked games.

The list uses a lightweight Qt table model and renders the visible cells. Bulk selection writes its changes in one SQLite transaction and updates checkmarks without rebuilding the table or rereading PGNs. During uploads, progress updates only the affected game's checkmark/status and the counters. Chapter names remain editable by double-clicking.

## Local data and privacy

The portable app stores its queue, PGN text, upload journal, last study, and theme in `data/app.sqlite3` **beside its executable**. A source checkout uses its own `data` folder. There is no fallback to an installed edition or another application. The OAuth token is encrypted with user-bound Windows DPAPI before it enters SQLite; another Windows account or machine may require reconnecting. Passwords and authenticator codes are entered only on Lichess.

No user data is bundled. Never share your `data` directory. Builds update the existing canonical distribution in place and preserve that directory. No automatic backups, logs, synchronization, or migrations from other applications are created. Source PGNs are read without modification. **Export selected** is an explicit user-initiated export.

Internet is required for Lichess sign-in, listing studies, and uploads. PGN input/export is local. Connect opens a temporary HTTP listener on `127.0.0.1` at an OS-selected port for OAuth PKCE, and closes it on success, cancellation, or a three-minute timeout. The rest of the app needs no local server.

## Upload guarantees and practical limits

- Explicit `visibility=private` on creation. Existing studies keep their current settings; the app does not check or restrict their visibility. Choose the intended destination and manage its visibility on Lichess.
- **Refresh studies** makes one study-list request using the connected account. It does not fetch each study, filter by visibility, or recheck the account. Recovering an interrupted study creation uses that same list without extra requests.
- Uploads read the chosen study's chapter list and PGN once per batch, then update chapter counts, duplicate fingerprints, and upload records locally from successful responses. Chapter metadata still uses Lichess's authenticated `/study/{id}?chapters=true` JSON endpoint outside the published OpenAPI contract; visibility fields are ignored. Additional chapter reads are needed only for interrupted uploads or removal of an app-created empty starter.
- Reject illegal moves, unmatched structures, omitted termination markers, and text a permissive PGN parser would discard. PGNs must be UTF-8; files over 50 MB must be split first. Null moves are rejected.
- Preserve source tags, moves, comments, variations, NAGs, and starting positions in the submitted PGN. A successful chapter response from Lichess marks the row **Uploaded** and continues the batch. There is no post-upload content comparison: use **Open study** to check the games manually. Lichess may normalize or omit content; **Uploaded** confirms chapter creation, not an exact content match.
- Warn about duplicates in the selection and destination; skip or append by user choice. Existing chapters are never overwritten.
- Automatically create the next private study when the known chapter count reaches 64 and selected games remain. **Upload selected games** authorizes the whole batch; no confirmation is requested between parts. Use **Stop** to halt the batch. Lichess enforces its limits if another session adds chapters during the batch.
- For a new batch of 64 or fewer games (after selection-duplicate choices), use the plain study title. Larger batches use the same base title with `pt 1`, `pt 2`, and subsequent numbers. Each later part is created only when needed. Game/chapter names never receive these part numbers. Continuing an existing numbered study increments its part number without repeating suffixes; an existing unnumbered study keeps its title and the next study gets `pt 2`.
- Remove only the exact empty starter chapter recorded for an app-created study, after a real chapter has been uploaded. If creation or cleanup is interrupted, report it and preserve the study. An interrupted creation may require the user to inspect an empty starter manually; the app never guesses which chapter to delete.
- Persist upload intent before sending. Retry definite failures; reconcile uncertain outcomes against the pre-upload chapter IDs and recorded name/ID. An ambiguous outcome remains blocked rather than risking another copy. **Retry / check unfinished** checks pending outcomes without resending them.
- Old **Discrepancy** rows with matching recorded study/chapter IDs become **Uploaded** on next launch without sending anything to Lichess. The source PGNs, upload IDs, settings, and connection are retained. Uncertain outcomes without such records still require checking before retrying.
- Lichess's own permissions and rate limits still apply. The client respects a received rate-limit response, but does not add an artificial delay between successful requests.

The API integrations were checked against official Lichess documentation and source on 2026-11-02. Automated checks use simulated HTTP responses; real-account OAuth, private-study creation/upload, and actual service normalization still require a manual end-to-end check. No live account was accessed during the build.

## Source setup and tests

Use 64-bit Python 3.12 on Windows:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-lock.txt
.\.venv\Scripts\python.exe -m pip install --no-deps -e .
New-Item -ItemType Directory -Path build -Force
.\.venv\Scripts\python.exe -m pytest -q --basetemp build/test-temp
.\.venv\Scripts\python.exe -m analyze_with_lichess
```

The tests do not open desktop windows, browsers, a listener, or a live Lichess connection. UI tests use Qt's offscreen platform, including bulk selection and an exact 300-game selection from 3,238 rows, plus a real upload worker and a 118-game simulated batch automatically split into 64 and 54 chapters without a prompt. Duplicate choices remain nonblocking. Test data is synthetic and confined to the build cache.

## Build/update the portable edition

Close the app, then run:

```powershell
.\scripts\build.ps1
```

The script checks running processes, runs focused tests, compiles using PyInstaller, rechecks the running state, and updates the established `dist/Analyze with Lichess` folder. It stops on a running app or file lock. It never closes the app, makes a second release, or removes `data`. Compiler outputs remain in `build`; there is one canonical runnable distribution. The package is exercised with a hidden/offscreen self-test covering HTTPS client/certificate initialization (without network requests), SQLite, PGN parsing, DPAPI, and both themes. The build also includes any supplementary certificate-policy file required by its Python runtime; TLS verification remains enabled.

## Project layout

`src/analyze_with_lichess`: native UI, PGN validation, SQLite, DPAPI, OAuth, Lichess client, upload coordinator. `tests`: focused offline tests. `scripts` and the `.spec` file: build and package checks. `requirements-lock.txt`: exact initial build dependencies. Third-party licensing information is in `THIRD_PARTY_NOTICES.txt` and the packaged license files.

Local Git is initialized on `main`. No GitHub remote, upload, workflow, or GitLab change is included in this task. A future GitHub delivery must include clean runnable packages as well as source; the ignored local `dist` folder does not waive that requirement.
