"""Serial uploads, durable intent, and reconciliation of interrupted uploads."""
import json
import re
from .lichess import ApiError, Uncertain, RateLimited, RequestCancelled
from .pgn import one_game, parse_games


def study_series(name):
    """Recognize our part suffix without changing an ordinary title's numbers."""
    match = re.fullmatch(r"(.+?)\s+pt\s*(\d+)", name.strip(), re.IGNORECASE)
    if match and int(match[2]) > 0:
        return match[1], int(match[2])
    return name.strip(), 1


def part_name(base, number):
    suffix = f" pt {number}"
    return base[:100 - len(suffix)].rstrip() + suffix


class Uploader:
    def __init__(self, api, store, account, ask, progress, cancel, waiting=lambda seconds: None):
        self.api, self.store, self.account = api, store, account
        self.ask, self.progress, self.cancel = ask, progress, cancel
        self.snapshots = {}
        self.waiting = waiting

    def report(self, row, status, message, **fields):
        self.store.update(row["id"], status=status, message=message, **fields)
        self.progress(row["id"], status, message)

    def _snapshot(self, study_id):
        if study_id in self.snapshots:
            return self.snapshots[study_id]
        study = self.api.study_details(study_id)
        games = parse_games(self.api.export(study_id))
        if len(games) != len(study.chapters) or any(g.error for g in games):
            raise ApiError("Study export and chapter list disagree, or a chapter could not be read. Refresh before uploading.")
        self.snapshots[study_id] = (study, games)
        return study, games

    def _new_study(self, name):
        pending = [r for r in self.store.creations(self.account) if r["state"] == "pending"]
        if pending:
            raise Uncertain("A previous study creation has an unknown outcome. Use Refresh studies to find it; no extra study was created.")
        baseline = [s["id"] for s in self.api.list_studies(self.account)]
        key = self.store.begin_creation(name, baseline, self.account)
        try:
            study_id = self.api.create(name)
        except Uncertain:
            # Never repeat the POST. Compare the durable pre-request list.
            try:
                candidates = [s for s in self.api.list_studies(self.account)
                              if s["id"] not in baseline and s["name"] == name]
            except ApiError:
                candidates = []
            if len(candidates) != 1:
                raise Uncertain("Study creation outcome is uncertain. Refresh studies; do not create it again yet.") from None
            study_id = candidates[0]["id"]
        except ApiError:
            self.store.update_creation(key, state="done")
            raise
        # Record the ID before further reads, so a lost connection cannot lose it.
        self.store.update_creation(key, study=study_id, state="created")
        self.store.set("last_study", study_id)
        study, games = self._snapshot(study_id)
        if study.owner != self.account or len(study.chapters) != 1 or list(games[0].game.mainline_moves()):
            raise ApiError("New study has unexpected content. Inspect it before continuing; nothing was deleted.")
        self.store.update_creation(key, starter=study.chapters[0]["id"], state="starter")
        self.store.set("last_study", study_id)
        return study_id

    def recover_creations(self, studies):
        for creation in self.store.creations(self.account):
            if creation["state"] != "pending":
                continue
            baseline = json.loads(creation["baseline"])
            candidates = [s for s in studies
                          if s["id"] not in baseline and s["name"] == creation["name"]]
            if len(candidates) == 1:
                self.store.update_creation(creation["id"], study=candidates[0]["id"], state="created")

    def _forget_starter(self, study_id, starter, chapters):
        if study_id in self.snapshots:
            study, games = self.snapshots[study_id]
            games[:] = [game for chapter, game in zip(study.chapters, games) if chapter["id"] != starter]
            study.chapters = chapters

    def _cleanup_starter(self, study_id):
        for creation in self.store.creations(self.account):
            if creation["study"] != study_id or creation["state"] not in {"starter", "created"}:
                continue
            study = self.api.study_details(study_id)
            starter = creation["starter"]
            # If the process stopped before recording a starter ID, never guess
            # which existing chapter can be deleted.
            if not starter:
                raise ApiError("Study creation was interrupted before its starter chapter was recorded. Inspect the empty starter on Lichess; no chapter was deleted.")
            if starter not in {c["id"] for c in study.chapters}:
                self._forget_starter(study_id, starter, study.chapters)
                self.store.update_creation(creation["id"], state="done")
                continue
            game = one_game(self.api.export(study_id, starter))
            if study.owner != self.account or len(study.chapters) < 2 or list(game.game.mainline_moves()) or game.game.comment:
                raise ApiError("Starter chapter changed or is still the only chapter; it was not deleted.")
            # Only the exact app-created empty chapter is eligible for deletion.
            self.api.delete_starter(study_id, starter)
            check = self.api.study_details(study_id)
            if starter in {c["id"] for c in check.chapters}:
                raise ApiError("The starter chapter could not be removed. Inspect the study before continuing.")
            self._forget_starter(study_id, starter, check.chapters)
            self.store.update_creation(creation["id"], state="done")

    def _complete(self, row, study_id, chapter_id):
        # Lichess has confirmed creation, or reconciliation has found its chapter.
        # Content review is manual: never re-export an uploaded chapter here.
        self.store.finish_attempt(row["id"], "success", chapter_id)
        self.report(row, "success", "Uploaded. Review the game on Lichess.",
                    study=study_id, chapter=chapter_id, selected=0)
        if study_id in self.snapshots:
            study, games = self.snapshots[study_id]
            study.chapters.append({"id": chapter_id, "name": row["name"]})
            games.append(one_game(row["pgn"]))
        self._cleanup_starter(study_id)
        return True

    def reconcile(self, row, attempt):
        if attempt["account"] != self.account:
            raise ApiError("This upload belongs to another connected account. Reconnect that account before checking it.")
        # An interrupted request needs fresh chapter IDs, not a visibility check.
        self.snapshots.pop(attempt["study"], None)
        study = self.api.study_details(attempt["study"])
        baseline = set(json.loads(attempt["baseline"]))
        candidates = [c for c in study.chapters if c["id"] not in baseline]
        if attempt["chapter"]:
            candidates = [c for c in candidates if c["id"] == attempt["chapter"]]
        else:
            candidates = [c for c in candidates if c.get("name") == row["name"]]
        if len(candidates) == 1:
            return self._complete(row, attempt["study"], candidates[0]["id"])
        self.report(row, "uncertain", "Could not uniquely identify the upload. Nothing was resent; inspect the study and check again.")
        raise Uncertain("Upload outcome remains uncertain. No duplicate upload was attempted.")

    def run(self, rows, destination="", new_name=""):
        with self.api.upload_session(self.cancel, self.waiting):
            try:
                return self._run(rows, destination, new_name)
            except RequestCancelled:
                return self.store.get("last_study", destination)

    def _run(self, rows, destination="", new_name=""):
        # Cache only for this upload pass; update it from successful responses.
        self.snapshots.clear()
        study_id = destination
        series_base, number = study_series(new_name) if not destination else ("", 1)
        seen = set()
        permitted_duplicates = set()
        remaining = []
        for row in rows:
            if self.cancel.is_set():
                break
            if row["status"] in {"success", "skipped", "invalid"}:
                continue
            fingerprint = row["fingerprint"]
            if fingerprint in seen and not self.store.attempt(row["id"]):
                if not self.ask("duplicate", f'“{row["name"]}” matches an earlier selected game. Upload this additional copy? Choose No to skip it.'):
                    if self.cancel.is_set():
                        break
                    self.report(row, "skipped", "Selection duplicate skipped by your choice.", selected=0)
                    continue
                permitted_duplicates.add(row["id"])
            seen.add(fingerprint)
            remaining.append(row)
        fresh_count = sum(not self.store.attempt(row["id"]) or self.store.attempt(row["id"])["state"] == "failed"
                          for row in remaining)
        first_name = part_name(series_base, number) if fresh_count > 64 or number > 1 else series_base
        for row in remaining:
            if self.cancel.is_set():
                break
            if row["status"] in {"success", "skipped", "invalid"}:
                continue
            attempt = self.store.attempt(row["id"])
            if attempt and attempt["state"] != "failed":
                # Reconcile durable intent even if the UI was stale after a crash.
                self.reconcile(row, attempt)
                continue
            if row["status"] == "discrepancy":
                raise Uncertain("This older upload has no usable upload record. Check it on Lichess; nothing was resent.")
            source = one_game(row["pgn"])
            if not study_id:
                study_id = self._new_study(first_name)
            study, games = self._snapshot(study_id)
            if not series_base:
                series_base, number = study_series(study.name)
            if len(study.chapters) >= 64:
                next_name = part_name(series_base, number + 1)
                if self.cancel.is_set():
                    break
                self.progress(row["id"], "creating", f'Creating “{next_name}” and continuing the batch…')
                number += 1
                study_id = self._new_study(next_name)
                study, games = self._snapshot(study_id)
            if row["id"] not in permitted_duplicates and source.fingerprint in {g.fingerprint for g in games}:
                if not self.ask("duplicate", f'“{row["name"]}” matches a game already in this study (including earlier selections). Upload another copy? Choose No to skip it.'):
                    if self.cancel.is_set():
                        break
                    self.report(row, "skipped", "Duplicate skipped by your choice.", selected=0)
                    continue
            if self.cancel.is_set():
                break
            baseline = [c["id"] for c in study.chapters]
            self.store.set("last_study", study_id)
            self.store.begin_attempt(row["id"], study_id, baseline, self.account)
            self.progress(row["id"], "uploading", "Sending one chapter…")
            try:
                chapter = self.api.upload(study_id, source.export(), row["name"])
                self.store.finish_attempt(row["id"], "pending", chapter["id"])
            except Uncertain:
                self.reconcile(row, self.store.attempt(row["id"]))
                continue
            except RequestCancelled:
                self.store.finish_attempt(row["id"], "failed")
                self.report(row, "ready", "Stopped before sending. Ready to resume.")
                raise
            except ApiError as exc:
                self.store.finish_attempt(row["id"], "failed")
                self.report(row, "failed", str(exc))
                if isinstance(exc, RateLimited):
                    raise
                continue
            self._complete(row, study_id, chapter["id"])
        return study_id
