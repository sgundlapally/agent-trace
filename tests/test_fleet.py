"""Promises of the fleet control plane."""

import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.request import Request, urlopen

from agent_trace import audit, control, costs, deps, engine, rules, status
from agent_trace.fleet_store import FleetStore
from agent_trace.live import load_live
from agent_trace.seed import DEMO_NOW, load_demo
from agent_trace.server import make_server
from agent_trace.store import SQLiteStore


def demo_store():
    tmp = tempfile.TemporaryDirectory()
    store = FleetStore(Path(tmp.name) / "fleet.db")
    load_demo(store)
    store._tmp = tmp
    return store


class StatusRules(unittest.TestCase):
    def test_quiet_run_is_stuck_not_running(self):
        run = {"role": "build", "started_at": "2026-12-30T02:00:00+00:00",
               "last_event_at": "2026-12-30T02:00:00+00:00"}
        self.assertEqual(status.decide(run, "2026-12-30T02:10:00+00:00")[0], "stuck")

    def test_recent_event_is_running(self):
        run = {"role": "build", "started_at": "2026-12-30T03:28:00+00:00",
               "last_event_at": "2026-12-30T03:28:00+00:00"}
        self.assertEqual(status.decide(run, DEMO_NOW)[0], "running")

    def test_performance_threshold_is_longer(self):
        run = {"role": "performance", "started_at": "2026-12-30T03:20:00+00:00",
               "last_event_at": "2026-12-30T03:20:00+00:00"}
        self.assertEqual(status.decide(run, DEMO_NOW)[0], "running")

    def test_failed_test_is_failed(self):
        run = {"ended_at": DEMO_NOW, "last_test": "failed", "outcome": "failed"}
        self.assertEqual(status.decide(run, DEMO_NOW)[0], "failed")


class AlertsAndCost(unittest.TestCase):
    def test_alert_uses_the_same_stuck_rule(self):
        run = {"id": "r1", "app_id": "ledger", "role": "build",
               "started_at": "2026-12-30T02:00:00+00:00", "last_event_at": "2026-12-30T02:00:00+00:00"}
        found, current, _ = rules.alerts_for(run, DEMO_NOW)
        self.assertEqual(current, "stuck")
        self.assertEqual(found[0]["rule"], "stuck")

    def test_edit_outside_allowed_paths_is_drift(self):
        run = {"id": "r1", "app_id": "shop", "role": "build", "ended_at": DEMO_NOW,
               "allowed_paths": ["live-run/"], "edited_paths": ["secrets.env"]}
        found, _, _ = rules.alerts_for(run, DEMO_NOW)
        self.assertTrue(any(a["rule"] == "drift_path" for a in found))

    def test_many_path_drifts_make_one_alert(self):
        run = {"id": "r1", "app_id": "shop", "role": "build", "ended_at": DEMO_NOW,
               "allowed_paths": ["live-run/"], "edited_paths": ["a.py", "b.py", "c.py"]}
        found, _, _ = rules.alerts_for(run, DEMO_NOW)
        drift = [a for a in found if a["rule"] == "drift_path"]
        self.assertEqual(len(drift), 1)
        self.assertEqual(drift[0]["id"], "r1:drift_path")

    def test_missing_usage_is_unknown(self):
        self.assertEqual(costs.cost_of({"model": "headless"}), (None, None))

    def test_price_table_version_is_stored(self):
        cost, version = costs.cost_of({"model": "coding-model-m", "input_tokens": 1_000_000,
                                       "output_tokens": 0, "at": "2026-12-29"})
        self.assertEqual((cost, version), (0.8, "2026-12-01"))


class AuditAndGate(unittest.TestCase):
    def test_audit_chain_detects_edits(self):
        first = audit.next_entry(None, "a", "sign_in", "s", DEMO_NOW, {})
        second = audit.next_entry(first, "a", "uat_approve", "rel", DEMO_NOW, {})
        self.assertTrue(audit.verify([first, second]))
        second["actor"] = "b"
        self.assertFalse(audit.verify([first, second]))

    def test_promote_without_approval_is_refused(self):
        store = demo_store()
        session = control.sign_in(store, "Riley", "release_manager")[1]
        code, body = control.promote(store, session["id"], "storefront-SHOP-214")
        self.assertEqual(code, 409)
        self.assertFalse(body["promoted"])

    def test_approval_then_promote(self):
        store = demo_store()
        reviewer = control.sign_in(store, "Riley", "reviewer")[1]
        code, _ = control.uat(store, reviewer["id"], "storefront-SHOP-214", {"decision": "approve"})
        self.assertEqual(code, 200)
        manager = control.sign_in(store, "Morgan", "release_manager")[1]
        code, body = control.promote(store, manager["id"], "storefront-SHOP-214")
        self.assertEqual(code, 200)
        self.assertTrue(body["promoted"])

    def test_new_commit_invalidates_approval(self):
        store = demo_store()
        reviewer = control.sign_in(store, "Riley", "reviewer")[1]
        control.uat(store, reviewer["id"], "storefront-SHOP-214", {"decision": "approve"})
        control.note_commit(store, "storefront-SHOP-214", "ddd444")
        manager = control.sign_in(store, "Morgan", "release_manager")[1]
        code, body = control.promote(store, manager["id"], "storefront-SHOP-214")
        self.assertEqual(code, 409)
        self.assertIn("commit", body["error"])


class Intervention(unittest.TestCase):
    def test_kill_fails_closed_when_unreachable(self):
        store = demo_store()
        manager = control.sign_in(store, "Morgan", "release_manager")[1]
        code, body = control.command(store, manager["id"], "storefront-build",
                                     {"action": "kill", "id": "once"})
        self.assertEqual(code, 409)
        self.assertEqual(body["result"], "failed")

    def test_pause_is_idempotent(self):
        store = demo_store()
        reviewer = control.sign_in(store, "Riley", "reviewer")[1]
        first = control.command(store, reviewer["id"], "ledger-fix", {"action": "pause", "id": "p1"})[1]
        second = control.command(store, reviewer["id"], "ledger-fix", {"action": "pause", "id": "p1"})[1]
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(store.get_run("ledger-fix")["paused"], True)

    def test_reviewer_cannot_kill(self):
        store = demo_store()
        reviewer = control.sign_in(store, "Riley", "reviewer")[1]
        code, _ = control.command(store, reviewer["id"], "ledger-fix", {"action": "kill", "id": "k1"})
        self.assertEqual(code, 403)


class DependenciesAndDashboard(unittest.TestCase):
    def test_storefront_read_creates_ledger_edge(self):
        store = demo_store()
        edges = store.list_dependencies()
        self.assertTrue(any(e["consumer_app"] == "storefront" and e["provider_app"] == "ledger" for e in edges))

    def test_dashboard_includes_recorded_shop_run(self):
        store = demo_store()
        data = engine.dashboard(store)
        shop = next(a for a in data["apps"] if a["id"] == "shop")
        self.assertEqual(shop["release"]["ticket"], "SHOP-201")
        self.assertGreaterEqual(len(shop["agents"]), 4)
        fleet = engine.fleet_view(store)
        statuses = {r["status"] for r in fleet["runs"]}
        self.assertIn("stuck", statuses)
        self.assertIn("failed", statuses)
        self.assertIn("running", statuses)

    def test_consumed_failing_version_blocks_uat(self):
        store = demo_store()
        store.replace_dependencies([{
            "consumer_app": "storefront", "provider_app": "ledger",
            "artifact": "packages/harbor-ledger", "version": "v5.2.0-rc.1",
            "first_seen": DEMO_NOW, "run_id": "storefront-build",
        }])
        reviewer = control.sign_in(store, "Riley", "reviewer")[1]
        code, body = control.uat(store, reviewer["id"], "storefront-SHOP-214", {"decision": "approve"})
        self.assertEqual(code, 409)
        self.assertIn("failing", body["error"])


class LiveCapture(unittest.TestCase):
    def test_recorded_run_appears_on_the_live_fleet(self):
        tmp = tempfile.TemporaryDirectory()
        store = FleetStore(Path(tmp.name) / "fleet.db")
        recorded = Path(__file__).resolve().parent.parent / "fixtures" / "recorded-multi-agent.jsonl"
        load_live(store, [recorded])
        data = engine.dashboard(store)
        self.assertFalse(data["demo"])
        live = data["apps"][0]
        self.assertEqual(live["id"], "live")
        self.assertEqual(live["release"]["ticket"], "SHOP-201")
        self.assertGreaterEqual(len(live["agents"]), 4)
        self.assertTrue(all(a["cost"] is None for a in live["agents"]))
        tmp.cleanup()


class FleetHttp(unittest.TestCase):
    def test_fleet_routes_and_signin_cookie(self):
        traces = SQLiteStore(Path(tempfile.mkdtemp()) / "t.db")
        fleet = demo_store()
        server = make_server(traces, port=0, fleet=fleet)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_port}"
        try:
            dash = json.load(urlopen(base + "/api/dashboard"))
            self.assertTrue(any(a["id"] == "shop" for a in dash["apps"]))
            req = Request(base + "/api/session", data=json.dumps({"name": "Riley", "role": "reviewer"}).encode(),
                          method="POST", headers={"Content-Type": "application/json"})
            with urlopen(req) as res:
                cookie = res.headers.get("Set-Cookie")
                self.assertIn("aproof_session=", cookie)
            fleet_view = json.load(urlopen(base + "/api/fleet"))
            self.assertTrue(fleet_view["runs"])
        finally:
            server.shutdown()
            server.server_close()
