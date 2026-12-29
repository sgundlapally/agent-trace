"""Step 4: save analyzed runs and work items.

The rest of the app only calls the methods on TraceStore. Moving to AWS
later means writing a second class with the same methods (for example one
backed by DynamoDB) and leaving everything else alone.
"""

import json
import sqlite3
from abc import ABC, abstractmethod
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path


class TraceStore(ABC):
    @abstractmethod
    def replace_all(self, runs, items=()): ...

    @abstractmethod
    def list_runs(self): ...

    @abstractmethod
    def get_run(self, run_id): ...

    @abstractmethod
    def list_items(self): ...

    @abstractmethod
    def get_item(self, item_id): ...


def summarize(run):
    summary = {k: v for k, v in run.items() if k != "steps"}
    summary["step_count"] = len(run["steps"])
    summary["attempts"] = run["steps"][-1]["attempt"] if run["steps"] else 0
    return summary


class SQLiteStore(TraceStore):
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = str(path)
        with self._connect() as db:
            for table in ("runs", "items"):
                db.execute(f"CREATE TABLE IF NOT EXISTS {table} (id TEXT PRIMARY KEY, started_at TEXT, body TEXT)")

    @contextmanager
    def _connect(self):
        # One connection per call keeps this safe across server threads.
        db = sqlite3.connect(self.path)
        try:
            with db:
                yield db
        finally:
            db.close()

    def replace_all(self, runs, items=()):
        # The raw log is the source of truth, so rebuilding is always safe.
        with self._connect() as db:
            for table, rows in (("runs", runs), ("items", items)):
                db.execute(f"DELETE FROM {table}")
                db.executemany(f"INSERT OR REPLACE INTO {table} VALUES (?, ?, ?)",
                               [(r.id, r.started_at, json.dumps(asdict(r))) for r in rows])

    def _all(self, table):
        with self._connect() as db:
            rows = db.execute(f"SELECT body FROM {table} ORDER BY started_at DESC").fetchall()
        return [json.loads(body) for (body,) in rows]

    def _one(self, table, key):
        with self._connect() as db:
            row = db.execute(f"SELECT body FROM {table} WHERE id = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def list_runs(self):
        return [summarize(r) for r in self._all("runs")]

    def get_run(self, run_id):
        return self._one("runs", run_id)

    def list_items(self):
        return self._all("items")

    def get_item(self, item_id):
        """A work item together with a summary of each of its runs."""
        item = self._one("items", item_id)
        if item:
            item["runs"] = [summarize(self.get_run(r)) for r in item["run_ids"]]
        return item
