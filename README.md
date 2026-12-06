# Lichess Study Creator

**Transform your PGN collections into organized Lichess studies.**

Lichess Study Creator is a free, open-source, portable Windows application for chess players, coaches, and instructors who want to automate the creation and population of Lichess studies.

Build an opening repertoire, tactical exercise library, endgame training collection, or annotated game database from your PGN files, with one game or position per chapter. The app does not download games, run an engine, or perform chess analysis itself.

Licensed under GPL-3.0 or later. This is an independent application and is not officially affiliated with Lichess.

### Key features

- Batch PGN uploads: create new studies or append to existing studies.
- Automatically split large collections into numbered studies.
- Select specific games or randomly select a specified number of games.
- Edit individual chapter names.
- Duplicate detection within the selected games and current destination study.
- Request pacing, rate-limit countdowns, and retry management.
- Persistent upload tracking and reconciliation of interrupted uploads.
- Private studies by default.
- OAuth sign-in with encrypted credential storage.
- Visible Light and Dark buttons.
- Portable Windows application: no installation or Python required.

**Less importing. More chess.** Load. Select. Upload. Turn PGN collections into organized studies without importing each chapter manually. Large collections can be processed in batches, subject to Lichess limits and the practical limits documented below.

## Download

Get **version 0.2.0** from the [GitHub Release](https://github.com/codeguy-jv2080/Lichess_Study_Creator/releases/tag/v0.2.0). This version rebrands Analyze with Lichess as Lichess Study Creator and adds the approved blue-and-white knight-and-book icon with explicit Windows taskbar pinning information. The historical **0.1.0** release retains its original name and files.

Download **Lichess.Study.Creator-portable.zip**, extract it, and open **Lichess Study Creator.exe** inside the extracted folder. Older 0.1.0 downloads contain **Analyze with Lichess.exe**. Keep the companion files together; Python and an installer are not required.

Each release also includes the matching source archive and SHA256SUMS.txt. Releases follow the repository's access permissions; a private repository requires an authorized GitHub account to view and download them.

## License

This application is licensed under **GNU GPL version 3 or later**. See [LICENSE](LICENSE), [COPYRIGHT.txt](COPYRIGHT.txt), and [THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt). Third-party components retain their own licenses. This is an independent project, not an official Lichess application.

Portable downloads must be accompanied by the matching source archive. [SOURCE_CODE.txt](SOURCE_CODE.txt) explains source access and rebuilding; [RELEASE.md](RELEASE.md) describes preparing clean portable and source ZIPs while preserving local user data.

## Start the portable app

Open `dist/Lichess Study Creator` and double-click **Lichess Study Creator.exe**. No Python installation, terminal, or administrator access is required. Keep the executable and `_internal` folder together. See **START HERE.txt** for the first-upload steps.

This is the portable edition only. It is an unsigned x64 Windows build. No installer or extra launcher is created.

### Upgrading from Analyze with Lichess

Close the app first. Rename your existing portable folder to **Lichess Study Creator** and its executable to **Lichess Study Creator.exe**. Extract the new package into that same folder, replacing application files. Keep the existing `data` folder in place to retain your sign-in and other saved state; clean downloads never contain or replace it. Update any shortcut's target to the new executable. Keep one working app folder rather than extracting a second copy alongside it.

When rebuilding this checkout, `scripts/build.ps1` checks for both executable names and performs that one-time folder/executable rename after compilation succeeds. If both distribution folders already exist, it stops without merging them. The local source-checkout directory may retain its original name; it is not an application setting.

Storage stays at `data/app.sqlite3` beside the EXE, with the same schema, settings keys, and Windows encryption. No data reset, cross-edition migration, backup, or live Lichess request is needed for the rename. The original OAuth identifier, `analyze-with-lichess-desktop`, is intentionally retained for authentication continuity; Lichess may still display that identifier during authorization.

1. Connect to Lichess in your normal browser.
2. Open/drop PGN files or paste PGN text.
3. Select games and edit chapter names as needed.
4. Use the **Study** selector: **New study**, **Existing study** (then **Refresh studies**), or **Paste link / ID**. Only the fields for that choice are shown.
5. Upload, review each game's status, and choose **Open study**.

Use **Clear list** to reset the working game list. Confirming clears the visible rows while retaining the connection, appearance, upload records, and destination. It does not delete source PGN files or Lichess studies. Retained records stay in the same SQLite database; no backup copies are made.

For a large multi-game PGN, use **Unselect all** above the list, then check only the games you want to upload or export. **Select N games…** lets you enter a count, such as 300: it checks that many valid games at random and unchecks the rest, keeping the original list order. **Select all** checks every valid game; **Select all ready** checks only unfinished games. These controls change checkmarks without removing games or contacting Lichess. The selected count updates as you check individual games. Loading a file or changing selection never starts an upload; **Upload selected games** sends only checked, valid, unfinished games.

| Button | What it does |
| --- | --- |
| **Export selected…** | Saves the checked, valid games into a PGN file you choose on your computer. It does not upload them or change the source files. Already-uploaded games can be exported too. |
| **Select all ready** | Checks unfinished games, including failed or uncertain uploads that may need another attempt or a check. It unchecks uploaded, skipped, and invalid rows. It does not start an upload. |
| **Clear finished rows** | Removes uploaded, skipped, and invalid rows from the visible list. Unfinished rows stay. Source files, Lichess studies, and local upload records are retained. |
| **Clear list** | After confirmation, removes every loaded row from the visible list. Your connection, appearance, upload records, and destination are retained. |

The list uses a lightweight Qt table model and renders the visible cells. Bulk selection writes its changes in one SQLite transaction and updates checkmarks without rebuilding the table or rereading PGNs. During uploads, progress updates only the affected game's checkmark/status and the counters. Chapter names remain editable by double-clicking.

The compact header keeps connection and appearance controls together. File and selection actions sit above the game list; the destination, counts, upload actions, and progress sit below it. The game list receives the remaining window space, with the same readable 11-point text in Light and Dark modes.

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
- Warn about duplicates in the selection and the current destination study; choose **No** to skip or **Yes** to upload another copy. Matching uses the starting position, variant, player names, date, result, and main-line moves, not the chapter title. Existing chapters are never overwritten. The app does not search all studies, earlier parts, or the full upload history. When a destination is full, it switches to the next part before checking that game's match in the destination. Clearing the list retains records, but reloading the PGN does not trigger a search across those records; duplicates are checked when you upload to the chosen study.
- Automatically create the next private study when the known chapter count reaches 64 and selected games remain. **Upload selected games** authorizes the whole batch; no confirmation is requested between parts. Use **Stop** to halt the batch. Lichess enforces its limits if another session adds chapters during the batch.
- For a new batch of 64 or fewer games (after selection-duplicate choices), use the plain study title. Larger batches use the same base title with `pt 1`, `pt 2`, and subsequent numbers. Each later part is created only when needed. Game/chapter names never receive these part numbers. Continuing an existing numbered study increments its part number without repeating suffixes; an existing unnumbered study keeps its title and the next study gets `pt 2`.
- Remove only the exact empty starter chapter recorded for an app-created study, after a real chapter has been uploaded. If creation or cleanup is interrupted, report it and preserve the study. An interrupted creation may require the user to inspect an empty starter manually; the app never guesses which chapter to delete.
- Persist upload intent before sending. Retry definite failures; reconcile uncertain outcomes against the pre-upload chapter IDs and recorded name/ID. An ambiguous outcome remains blocked rather than risking another copy. **Retry / check unfinished** checks pending outcomes without resending them.
- Old **Discrepancy** rows with matching recorded study/chapter IDs become **Uploaded** on next launch without sending anything to Lichess. The source PGNs, upload IDs, settings, and connection are retained. Uncertain outcomes without such records still require checking before retrying.
- Requests start at least one second apart, with only one request in flight. A response that takes longer than one second does not incur another full second of waiting. This spaces chapter uploads and study setup requests without extra server calls.
- During an upload batch, an explicit HTTP 429 pauses requests, shows a live countdown, then retries that rejected request automatically. It honors `Retry-After` (seconds or an HTTP date), with a minimum 60-second wait. Repeated rejections of that request extend waits to 2, 4, 8 minutes and onward, capped at an hour unless the server asks for longer. No polling or other requests occur during the wait. The connection also resumes at a gentler pace after a rate limit (2–5 seconds between starts).
- **Stop** immediately cancels pacing/countdown waits. A definitely unsent or rate-rejected chapter stays ready to resume; successful chapters remain uploaded. Timeouts and ambiguous writes still use the existing reconciliation rules instead of automatic resubmission. Refresh/sign-in operations do not enter the upload retry loop.
- **Details…** becomes available after an HTTP failure. It shows the operation, masked endpoint, actual HTTP status, server `Retry-After` header, sanitized response message, and the wait chosen by the app. A missing header is explicitly shown as **Not provided**; the app's minimum wait is not presented as a server-supplied value. The latest ten failures stay in memory until the app closes. The nonmodal window remains usable during a countdown and makes no requests. Credentials and submitted game content are omitted; no diagnostic logs or backups are written.
- Pacing reduces bursts; it cannot guarantee avoiding all server limits or reset a longer-term quota. Lichess can also count earlier account/IP activity. See [Lichess API tips](https://lichess.org/page/api-tips) and the [current server limit definitions](https://github.com/lichess-org/lila/blob/master/modules/web/src/main/Limiters.scala).

## Troubleshooting

- **HTTP 404 — not found:** the selected study or another requested resource may no longer exist. If you deleted a study on Lichess, its old entry can remain in the dropdown until you click **Refresh studies**. Select a current study afterward. For a pasted link, replace it with the intended study's current link. If the cause is unclear, dismiss the message and open **Details…** to see which request failed. The app does not automatically retry a 404.
- **HTTP 429 — too many requests:** Lichess rejected the request because of a server limit. During uploads the app waits and shows a countdown. **Details…** distinguishes any server-provided wait from the app's chosen wait; reaching zero does not guarantee the restriction has cleared. **Stop** cancels the wait. Clearing the list or reconnecting does not reset a server limit.
- **Uploaded:** Lichess confirmed chapter creation. Use **Open study** to inspect the game's contents manually; this status does not mean an exact content comparison was performed.

## Validation

The API integrations were checked against official Lichess documentation and source on 2026-11-02. Automated checks use simulated HTTP responses; no live account was accessed during the build.

Manual Windows testing reported on 2026-11-02 completed a 10-game upload and a later 300-game upload without rate limits. The 300-game run finished with zero failures and zero rows needing attention, automatically creating five numbered studies with **64 + 64 + 64 + 64 + 44 chapters**. This exercised real sign-in, uploads, automatic part creation, naming, and the current pacing. The result confirms those upload runs, not an exact comparison of every chapter's contents or a guarantee against future server limits.

## Source setup and tests

Use 64-bit Python 3.12 on Windows:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-lock.txt
.\.venv\Scripts\python.exe -m pip install --no-deps -e .
New-Item -ItemType Directory -Path build -Force
.\.venv\Scripts\python.exe -m pytest -q --basetemp build/test-temp
.\.venv\Scripts\python.exe -m lichess_study_creator
```

The tests do not open desktop windows, browsers, a listener, or a live Lichess connection. UI tests use Qt's offscreen platform, including bulk selection and an exact 300-game selection from 3,238 rows, plus a real upload worker and a 118-game simulated batch automatically split into 64 and 54 chapters without a prompt. Virtual-time HTTP tests cover one-second spacing, `Retry-After`, repeated rejection backoff, cancellation, and rate limits during chapter upload, starter cleanup, and part rollover. A real worker test checks that the countdown stays responsive and Stop cancels it without another request. Duplicate choices remain nonblocking. Test data is synthetic and confined to the build cache.

## Build/update the portable edition

Close the app, then run:

```powershell
.\scripts\build.ps1
```

The script checks running processes, runs focused tests, compiles using PyInstaller, rechecks the running state, and updates the established `dist/Lichess Study Creator` folder. It stops on a running app or file lock. It never closes the app, makes a second release, or removes `data`. Compiler outputs remain in `build`; there is one canonical runnable distribution. The package is exercised with a hidden/offscreen self-test covering HTTPS client/certificate initialization (without network requests), SQLite, PGN parsing, DPAPI, and both themes. The build also includes any supplementary certificate-policy file required by its Python runtime; TLS verification remains enabled.

## Project layout

`src/lichess_study_creator`: native UI, PGN validation, SQLite, DPAPI, OAuth, Lichess client, upload coordinator. `tests`: focused offline tests. `scripts` and the `.spec` file: build and package checks. `requirements-lock.txt`: exact initial build dependencies. Third-party licensing information is in `THIRD_PARTY_NOTICES.txt` and the packaged license files.

The source, tests, build scripts, user guide, license texts, and dependency-source manifest belong in Git. Prepared downloads live under `dist`; publish both the clean portable ZIP and the matching source ZIP with SHA256SUMS.txt. An ignored `dist` folder does not replace or waive delivery of runnable downloads. See RELEASE.md for the complete procedure.
