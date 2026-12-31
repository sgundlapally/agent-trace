import json
import tempfile
import unittest
from pathlib import Path

from agent_trace.catalog_live import merge_catalog
from agent_trace.fleet_store import FleetStore
from agent_trace.live import load_live
from agent_trace.pipeline import build_lines, sync
from agent_trace.store import SQLiteStore
from agent_trace import control, engine


class CatalogFleet(unittest.TestCase):
    def test_catalog_agents_appear_beside_live_runs(self):
        tmp = tempfile.TemporaryDirectory()
        store = FleetStore(Path(tmp.name) / "fleet.db")
        recorded = Path(__file__).resolve().parent.parent / "fixtures" / "recorded-multi-agent.jsonl"
        load_live(store, [recorded])
        log = Path(tmp.name) / "catalog.jsonl"
        events = [
            {"source": "catalog-agent", "kind": "start", "run_id": "mod-1-openai",
             "at": "2026-12-31T05:00:00+00:00", "agent": "OpenAI watcher",
             "role": "requirements", "ticket": "MOD-1", "prompt": "MOD-1: Gather OpenAI models."},
            {"source": "catalog-agent", "kind": "step", "run_id": "mod-1-openai",
             "at": "2026-12-31T05:00:01+00:00",
             "step": {"seq": 1, "kind": "read", "target": "https://example.com", "status": "ok",
                      "at": "2026-12-31T05:00:01+00:00"}},
            {"source": "catalog-agent", "kind": "end", "run_id": "mod-1-openai",
             "at": "2026-12-31T05:00:02+00:00", "ended": True, "stop_status": "completed"},
        ]
        log.write_text("".join(json.dumps(e) + "\n" for e in events))
        merge_catalog(store, log)
        data = engine.dashboard(store)
        ids = {app["id"] for app in data["apps"]}
        self.assertIn("live", ids)
        self.assertIn("models", ids)
        models = next(app for app in data["apps"] if app["id"] == "models")
        self.assertEqual(models["agents"][0]["name"], "OpenAI watcher")
        fleet = engine.fleet_view(store)
        self.assertTrue(any(row["id"] == "mod-1-openai" for row in fleet["runs"]))
        release = store.get_release("models-MOD-1")
        self.assertIsNotNone(release)
        self.assertTrue(models["release"]["uat"]["demo"]["scenes"])
        self.assertTrue(models["release"]["uat"]["criteria"])
        reviewer = control.sign_in(store, "Riley", "reviewer")[1]
        code, body = control.uat(store, reviewer["id"], "models-MOD-1", {"decision": "approve"})
        self.assertEqual(code, 200)
        self.assertEqual(body["decision"], "approve")
        tmp.cleanup()

    def test_live_trace_shows_titled_catalog_work(self):
        lines = [
            json.dumps({"source": "catalog-agent", "kind": "start", "run_id": "mod-1-openai",
                        "at": "2026-12-31T05:00:00+00:00", "agent": "OpenAI watcher",
                        "role": "requirements", "ticket": "MOD-1",
                        "prompt": "MOD-1: Gather current OpenAI models from official pages."}),
            json.dumps({"source": "catalog-agent", "kind": "step", "run_id": "mod-1-openai",
                        "at": "2026-12-31T05:00:01+00:00",
                        "step": {"seq": 1, "kind": "read", "target": "https://example.com", "status": "ok",
                                 "at": "2026-12-31T05:00:01+00:00"}}),
            json.dumps({"source": "catalog-agent", "kind": "end", "run_id": "mod-1-openai",
                        "at": "2026-12-31T05:00:02+00:00", "ended": True, "stop_status": "completed"}),
        ]
        runs, items = build_lines(lines)
        self.assertEqual(runs[0].agent, "OpenAI watcher")
        self.assertEqual(items[0].key, "MOD-1")
        self.assertEqual(items[0].title, "Publish checked model cards")
        tmp = tempfile.TemporaryDirectory()
        log = Path(tmp.name) / "catalog.jsonl"
        log.write_text("\n".join(lines) + "\n")
        store = SQLiteStore(Path(tmp.name) / "traces.db")
        sync([log], store)
        listed = store.list_items()
        self.assertEqual(listed[0]["title"], "Publish checked model cards")
        self.assertNotEqual(listed[0]["title"], "Untitled work")
        tmp.cleanup()

    def test_dashboard_survives_repeated_path_drift(self):
        tmp = tempfile.TemporaryDirectory()
        store = FleetStore(Path(tmp.name) / "fleet.db")
        recorded = Path(__file__).resolve().parent.parent / "fixtures" / "recorded-multi-agent.jsonl"
        load_live(store, [recorded])
        run = store.list_runs()[0]
        run["allowed_paths"] = ["live-run/"]
        run["edited_paths"] = ["agent_trace/cloud.py", "web/app.js", "README.md"]
        store.put_run(run)
        data = engine.dashboard(store)
        drift = [a for a in store.list_alerts() if a["rule"] == "drift_path"]
        self.assertEqual(len(drift), 1)
        self.assertTrue(data["apps"])
        tmp.cleanup()
