"""SQLite storage for fleet state, the event stream, commands, and the audit log.

Raw events stay append-only. Derived run status is rebuilt from them.
Audit rows are inserted and never updated.
"""

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from . import audit


class FleetStore:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = str(path)
        with self._connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, body TEXT);
                CREATE TABLE IF NOT EXISTS events (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, at TEXT, body TEXT);
                CREATE TABLE IF NOT EXISTS apps (id TEXT PRIMARY KEY, body TEXT);
                CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, app_id TEXT, body TEXT);
                CREATE TABLE IF NOT EXISTS alerts (id TEXT PRIMARY KEY, body TEXT);
                CREATE TABLE IF NOT EXISTS commands (id TEXT PRIMARY KEY, body TEXT);
                CREATE TABLE IF NOT EXISTS releases (id TEXT PRIMARY KEY, body TEXT);
                CREATE TABLE IF NOT EXISTS usage (id TEXT PRIMARY KEY, run_id TEXT, body TEXT);
                CREATE TABLE IF NOT EXISTS dependencies (id TEXT PRIMARY KEY, body TEXT);
                CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, body TEXT);
                CREATE TABLE IF NOT EXISTS audit (
                    sequence INTEGER PRIMARY KEY, body TEXT);
            """)

    @contextmanager
    def _connect(self):
        db = sqlite3.connect(self.path)
        try:
            with db:
                yield db
        finally:
            db.close()

    def put_meta(self, key, value):
        with self._connect() as db:
            db.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (key, json.dumps(value)))

    def get_meta(self, key, default=None):
        with self._connect() as db:
            row = db.execute("SELECT body FROM meta WHERE key = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def append_event(self, run_id, at, body):
        with self._connect() as db:
            db.execute("INSERT INTO events (run_id, at, body) VALUES (?, ?, ?)",
                       (run_id, at, json.dumps(body)))
            return db.execute("SELECT last_insert_rowid()").fetchone()[0]

    def list_events(self, run_id=None):
        with self._connect() as db:
            if run_id:
                rows = db.execute("SELECT seq, body FROM events WHERE run_id = ? ORDER BY seq", (run_id,)).fetchall()
            else:
                rows = db.execute("SELECT seq, body FROM events ORDER BY seq").fetchall()
        return [{"seq": seq, **json.loads(body)} for seq, body in rows]

    def replace_apps(self, apps):
        with self._connect() as db:
            db.execute("DELETE FROM apps")
            db.executemany("INSERT INTO apps VALUES (?, ?)", [(a["id"], json.dumps(a)) for a in apps])

    def list_apps(self):
        with self._connect() as db:
            rows = db.execute("SELECT body FROM apps").fetchall()
        return [json.loads(body) for (body,) in rows]

    def get_app(self, app_id):
        with self._connect() as db:
            row = db.execute("SELECT body FROM apps WHERE id = ?", (app_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def put_app(self, app):
        with self._connect() as db:
            db.execute("INSERT OR REPLACE INTO apps VALUES (?, ?)", (app["id"], json.dumps(app)))

    def replace_runs(self, runs):
        with self._connect() as db:
            db.execute("DELETE FROM runs")
            db.executemany("INSERT INTO runs VALUES (?, ?, ?)",
                           [(r["id"], r.get("app_id"), json.dumps(r)) for r in runs])

    def list_runs(self):
        with self._connect() as db:
            rows = db.execute("SELECT body FROM runs").fetchall()
        return [json.loads(body) for (body,) in rows]

    def get_run(self, run_id):
        with self._connect() as db:
            row = db.execute("SELECT body FROM runs WHERE id = ?", (run_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def put_run(self, run):
        with self._connect() as db:
            db.execute("INSERT OR REPLACE INTO runs VALUES (?, ?, ?)",
                       (run["id"], run.get("app_id"), json.dumps(run)))

    def replace_alerts(self, alerts):
        with self._connect() as db:
            db.execute("DELETE FROM alerts")
            db.executemany("INSERT INTO alerts VALUES (?, ?)", [(a["id"], json.dumps(a)) for a in alerts])

    def list_alerts(self):
        with self._connect() as db:
            rows = db.execute("SELECT body FROM alerts").fetchall()
        return [json.loads(body) for (body,) in rows]

    def get_alert(self, alert_id):
        with self._connect() as db:
            row = db.execute("SELECT body FROM alerts WHERE id = ?", (alert_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def put_alert(self, alert):
        with self._connect() as db:
            db.execute("INSERT OR REPLACE INTO alerts VALUES (?, ?)", (alert["id"], json.dumps(alert)))

    def put_command(self, command):
        with self._connect() as db:
            db.execute("INSERT OR REPLACE INTO commands VALUES (?, ?)", (command["id"], json.dumps(command)))

    def get_command(self, command_id):
        with self._connect() as db:
            row = db.execute("SELECT body FROM commands WHERE id = ?", (command_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def list_commands(self):
        with self._connect() as db:
            rows = db.execute("SELECT body FROM commands").fetchall()
        return [json.loads(body) for (body,) in rows]

    def put_release(self, release):
        with self._connect() as db:
            db.execute("INSERT OR REPLACE INTO releases VALUES (?, ?)", (release["id"], json.dumps(release)))

    def get_release(self, release_id):
        with self._connect() as db:
            row = db.execute("SELECT body FROM releases WHERE id = ?", (release_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def list_releases(self):
        with self._connect() as db:
            rows = db.execute("SELECT body FROM releases").fetchall()
        return [json.loads(body) for (body,) in rows]

    def replace_usage(self, rows):
        with self._connect() as db:
            db.execute("DELETE FROM usage")
            db.executemany("INSERT INTO usage VALUES (?, ?, ?)",
                           [(u["id"], u["run_id"], json.dumps(u)) for u in rows])

    def list_usage(self):
        with self._connect() as db:
            rows = db.execute("SELECT body FROM usage").fetchall()
        return [json.loads(body) for (body,) in rows]

    def replace_dependencies(self, rows):
        with self._connect() as db:
            db.execute("DELETE FROM dependencies")
            db.executemany("INSERT INTO dependencies VALUES (?, ?)",
                           [(f"{d['consumer_app']}:{d['provider_app']}:{d['artifact']}", json.dumps(d)) for d in rows])

    def list_dependencies(self):
        with self._connect() as db:
            rows = db.execute("SELECT body FROM dependencies").fetchall()
        return [json.loads(body) for (body,) in rows]

    def put_session(self, session):
        with self._connect() as db:
            db.execute("INSERT OR REPLACE INTO sessions VALUES (?, ?)", (session["id"], json.dumps(session)))

    def get_session(self, session_id):
        with self._connect() as db:
            row = db.execute("SELECT body FROM sessions WHERE id = ?", (session_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def append_audit(self, actor, action, target, at, details):
        previous = self.last_audit()
        entry = audit.next_entry(previous, actor, action, target, at, details)
        with self._connect() as db:
            db.execute("INSERT INTO audit VALUES (?, ?)", (entry["sequence"], json.dumps(entry)))
        return entry

    def last_audit(self):
        with self._connect() as db:
            row = db.execute("SELECT body FROM audit ORDER BY sequence DESC LIMIT 1").fetchone()
        return json.loads(row[0]) if row else None

    def list_audit(self, release_id=None):
        with self._connect() as db:
            rows = db.execute("SELECT body FROM audit ORDER BY sequence").fetchall()
        entries = [json.loads(body) for (body,) in rows]
        if release_id:
            entries = [e for e in entries if e.get("target") == release_id
                       or (e.get("details") or {}).get("release_id") == release_id]
        return entries
