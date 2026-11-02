"""Transactional local settings, queue, and upload journal. No backups."""
import json
import random
from pathlib import Path
import sqlite3
import uuid
from contextlib import contextmanager


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with self.connect() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > 2:
                raise RuntimeError("This data was created by a newer app. Please update the app.")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS games(
                    id TEXT PRIMARY KEY, pgn TEXT NOT NULL, name TEXT NOT NULL,
                    fingerprint TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'ready',
                    study TEXT NOT NULL DEFAULT '', chapter TEXT NOT NULL DEFAULT '',
                    message TEXT NOT NULL DEFAULT '', selected INTEGER NOT NULL DEFAULT 1,
                    added INTEGER NOT NULL DEFAULT (unixepoch()),
                    listed INTEGER NOT NULL DEFAULT 1);
                CREATE TABLE IF NOT EXISTS attempts(
                    game TEXT PRIMARY KEY, study TEXT NOT NULL, baseline TEXT NOT NULL,
                    chapter TEXT NOT NULL DEFAULT '', state TEXT NOT NULL,
                    account TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS creations(
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, baseline TEXT NOT NULL,
                    account TEXT NOT NULL, study TEXT NOT NULL DEFAULT '',
                    starter TEXT NOT NULL DEFAULT '', state TEXT NOT NULL);
            """)
            db.execute("BEGIN")
            columns = {r["name"] for r in db.execute("PRAGMA table_info(games)")}
            if "listed" not in columns:
                db.execute("ALTER TABLE games ADD COLUMN listed INTEGER NOT NULL DEFAULT 1")
            db.execute("PRAGMA user_version=2")
            # Earlier versions marked already-created chapters as discrepancies
            # after comparing content. Preserve their IDs and source PGNs, and
            # recognize those durable upload records without contacting Lichess.
            recorded = db.execute("""
                SELECT g.id FROM games g JOIN attempts a ON a.game=g.id
                WHERE g.status='discrepancy' AND a.state='discrepancy'
                  AND length(g.study)=8 AND length(g.chapter)=8
                  AND g.study=a.study AND g.chapter=a.chapter AND a.account!=''
            """).fetchall()
            for row in recorded:
                db.execute("UPDATE attempts SET state='success' WHERE game=?", (row["id"],))
                db.execute("""UPDATE games SET status='success',selected=0,
                    message='Uploaded. Review the game on Lichess.' WHERE id=?""", (row["id"],))

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def get(self, key, default=None):
        with self.connect() as db:
            row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set(self, key, value):
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, json.dumps(value)))

    def add(self, pgn, name, fingerprint, error=""):
        game_id = uuid.uuid4().hex
        with self.connect() as db:
            db.execute("INSERT INTO games(id,pgn,name,fingerprint,status,message,selected) VALUES (?,?,?,?,?,?,?)",
                       (game_id, pgn, name, fingerprint, "invalid" if error else "ready", error, not bool(error)))
        return game_id

    def games(self):
        with self.connect() as db:
            return [dict(r) for r in db.execute("SELECT * FROM games WHERE listed=1 ORDER BY added,rowid")]

    def game_state(self, game_id):
        # Progress refreshes need only this row's state, never the entire PGN queue.
        with self.connect() as db:
            row = db.execute("""SELECT id,name,status,message,selected FROM games
                                WHERE id=? AND listed=1""", (game_id,)).fetchone()
        return dict(row) if row else None

    def update(self, game_id, **fields):
        if not fields or not set(fields) <= {"name", "selected", "status", "study", "chapter", "message"}:
            raise ValueError("Invalid game fields")
        with self.connect() as db:
            db.execute("UPDATE games SET " + ",".join(f"{k}=?" for k in fields) + " WHERE id=?",
                       (*fields.values(), game_id))

    def clear_finished(self):
        with self.connect() as db:
            db.execute("UPDATE games SET listed=0,selected=0 WHERE status IN ('success','skipped','invalid')")

    def select_games(self, mode):
        choices = {
            "all": "status != 'invalid'",
            "none": "0",
            "ready": "status IN ('ready','failed','pending','uncertain','discrepancy')",
        }
        if mode not in choices:
            raise ValueError("Invalid selection mode")
        with self.connect() as db:
            db.execute("UPDATE games SET selected=" + choices[mode] + " WHERE listed=1")
            return {row[0] for row in db.execute("SELECT id FROM games WHERE listed=1 AND selected=1")}

    def select_random_games(self, count):
        with self.connect() as db:
            available = [row[0] for row in db.execute("SELECT id FROM games WHERE listed=1 AND status!='invalid' ORDER BY added,rowid")]
            if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= len(available):
                raise ValueError(f"Choose a number from 1 to {len(available)}.")
            chosen = set(random.sample(available, count))
            db.execute("UPDATE games SET selected=0 WHERE listed=1")
            db.executemany("UPDATE games SET selected=1 WHERE id=?", ((key,) for key in chosen))
            return chosen

    def game_counts(self):
        with self.connect() as db:
            return [dict(row) for row in db.execute("""
                SELECT status, count(*) AS total, sum(selected) AS selected
                FROM games WHERE listed=1 GROUP BY status
            """)]

    def clear_list(self):
        # Clear the working list without copying data or deleting upload records.
        with self.connect() as db:
            db.execute("UPDATE games SET listed=0,selected=0 WHERE listed=1")

    def attempt(self, game_id):
        with self.connect() as db:
            row = db.execute("SELECT * FROM attempts WHERE game=?", (game_id,)).fetchone()
        return dict(row) if row else None

    def begin_attempt(self, game_id, study, baseline, account):
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO attempts VALUES (?,?,?,?,?,?)",
                       (game_id, study, json.dumps(baseline), "", "pending", account))
            db.execute("UPDATE games SET status='pending',study=? WHERE id=?", (study, game_id))

    def finish_attempt(self, game_id, state, chapter=""):
        with self.connect() as db:
            db.execute("UPDATE attempts SET state=?,chapter=? WHERE game=?", (state, chapter, game_id))

    def begin_creation(self, name, baseline, account):
        key = uuid.uuid4().hex
        with self.connect() as db:
            db.execute("INSERT INTO creations(id,name,baseline,account,state) VALUES (?,?,?,?,?)",
                       (key, name, json.dumps(baseline), account, "pending"))
        return key

    def update_creation(self, key, **fields):
        if not set(fields) <= {"study", "starter", "state"}:
            raise ValueError("Invalid creation fields")
        with self.connect() as db:
            db.execute("UPDATE creations SET " + ",".join(f"{k}=?" for k in fields) + " WHERE id=?",
                       (*fields.values(), key))

    def creations(self, account):
        with self.connect() as db:
            return [dict(r) for r in db.execute("SELECT * FROM creations WHERE account=? AND state != 'done'", (account,))]
