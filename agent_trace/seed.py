"""Demo fleet: the three prototype apps, plus the recorded SHOP-201 run.

Synthetic apps keep the UAT workspace. SHOP-201 comes from the existing
pipeline, so the dashboard shows a real recorded run beside the prototype.
"""

from dataclasses import asdict
from pathlib import Path

from .adapter import read_log
from .costs import attach
from .deps import edges_from_runs
from .pipeline import build
from .snapshot import evidence_hash
from .transcripts import fill_gaps

ROOT = Path(__file__).resolve().parent.parent
RECORDED = ROOT / "fixtures" / "recorded-multi-agent.jsonl"
DEMO_NOW = "2026-12-30T03:30:00+00:00"  # Dec 29, 2026, 9:30 PM CT


def _step(seq, kind, target, status, at, diff=None, output=None):
    step = {"seq": seq, "kind": kind, "target": target, "status": status, "at": at, "ms": 40 + seq * 120}
    if diff:
        step["diff"] = diff
    if output:
        step["output"] = output
    return step


def prototype_apps():
    """The prototype catalog, with timestamps the status rules can judge."""
    return [
        {
            "id": "storefront", "name": "Northwind Storefront", "kind": "Customer web app",
            "summary": "Product pages, cart, and checkout for Northwind retail customers.",
            "health": "healthy", "healthNote": "All SLOs met over the last 30 days",
            "owners": ["storefront-team"], "repositories": ["northwind/storefront"],
            "published": ["northwind/storefront"],
            "release": {
                "id": "storefront-SHOP-214", "ticket": "SHOP-214", "title": "Guest checkout with saved addresses",
                "version": "v2.14.0-rc.3", "commit": "aaa111",
                "requirement": "Guests can check out without an account and reuse a saved address after signing in. Checkout must finish in under 2 seconds at the 95th percentile.",
                "design": "docs/design/SHOP-214-guest-checkout.md, approved by the storefront tech lead on Dec 28.",
                "environments": [
                    {"name": "Dev", "version": "v2.14.0-rc.3", "state": "pass", "at": "Dec 29, 4:12 PM",
                     "note": "Promoted automatically after build and unit tests passed"},
                    {"name": "Staging", "version": "v2.14.0-rc.3", "state": "pass", "at": "Dec 29, 6:48 PM",
                     "note": "Promoted automatically after integration, security, and performance checks passed"},
                    {"name": "Production", "version": "v2.13.2", "state": "pending", "at": "Waiting for UAT",
                     "note": "Promotion requires a human decision"},
                ],
                "uat": {
                    "state": "ready",
                    "demo": {
                        "title": "SHOP-214 staging demo · recorded by the test agent · 1 min 48 s",
                        "scenes": [
                            {"t": "0:00", "url": "staging.northwind.example/cart", "title": "Cart · 2 items · $48.00",
                             "lines": ["Wireless mouse ×1", "USB-C cable ×1", "Checkout"],
                             "caption": "A shopper starts checkout with a full cart."},
                            {"t": "0:14", "url": "staging.northwind.example/checkout", "title": "Checkout",
                             "lines": ["Sign in", "Continue as guest"],
                             "caption": "Checkout offers guest checkout without an account."},
                            {"t": "0:29", "url": "staging.northwind.example/checkout/guest", "title": "Guest checkout",
                             "lines": ["Email: guest@example.com", "Address: 14 Oak Street", "Delivery: Standard"],
                             "caption": "The guest enters contact and delivery details."},
                            {"t": "0:47", "url": "staging.northwind.example/checkout/guest", "title": "Payment",
                             "lines": ["✕ Card declined", "Cart kept: 2 items", "Try another card"],
                             "caption": "A declined card returns the shopper to checkout with the cart intact."},
                            {"t": "1:05", "url": "staging.northwind.example/order/NW-58213", "title": "Order confirmed",
                             "lines": ["✓ Order NW-58213", "Deliver to: 14 Oak Street", "Checkout step took 1.3 s"],
                             "caption": "The order completes and shows the delivery address."},
                            {"t": "1:22", "url": "staging.northwind.example/checkout", "title": "Signed-in checkout",
                             "lines": ["Saved addresses: 14 Oak Street", "Use this address", "☐ Save this address"],
                             "caption": "After signing in, the shopper reuses the saved address."},
                            {"t": "1:40", "url": "staging.northwind.example/account", "title": "Another account",
                             "lines": ["Signed in as second test shopper", "✓ Saved addresses: none",
                                       "✓ Direct link to the first shopper's address: access denied"],
                             "caption": "A different account cannot see the first shopper's saved address."},
                        ],
                    },
                    "sandbox": {"url": "staging.northwind.example/checkout",
                                "hint": "Try: continue as guest, pay (the first payment is declined on purpose), then sign in, save an address, and reuse it."},
                    "criteria": [
                        {"id": "guest", "text": "A shopper can complete checkout without creating an account.", "scene": 4},
                        {"id": "reuse", "text": "A signed-in shopper can reuse a saved address.", "scene": 5},
                        {"id": "save", "text": "A new address entered at checkout can be saved.", "scene": 5},
                        {"id": "private", "text": "Saved addresses are visible only to the account owner.", "scene": 6, "manual": True},
                        {"id": "payment", "text": "A failed payment returns the shopper to checkout with the cart intact.", "scene": 3},
                        {"id": "speed", "text": "Checkout completes in under 2 seconds at the 95th percentile.", "scene": 4, "manual": True},
                    ],
                    "evidence": [
                        {"group": "Unit tests", "source": "GitHub Actions · unittest", "result": "pass", "detail": "412 of 412 passed", "at": "Dec 29, 4:05 PM"},
                        {"group": "Integration tests", "source": "Staging test suite", "result": "pass", "detail": "86 of 86 passed, including guest checkout and saved addresses", "at": "Dec 29, 6:31 PM"},
                        {"group": "Security scan", "source": "Snyk dependency scan", "result": "pass", "detail": "0 critical, 0 high, 2 low (accepted)", "at": "Dec 29, 6:40 PM"},
                        {"group": "Code quality", "source": "SonarQube quality gate", "result": "pass", "detail": "Gate passed · 0 new bugs · 0.4% duplicated lines", "at": "Dec 29, 6:41 PM"},
                        {"group": "Performance test", "source": "k6 load test on staging", "result": "pass", "detail": "Checkout p95 1.42 s (target under 2.0 s) at 300 requests/s", "at": "Dec 29, 6:46 PM"},
                        {"group": "SLO compliance", "source": "Staging monitoring, 2-hour soak", "result": "pass", "detail": "Availability 99.97% (target 99.9%) · error rate 0.08%", "at": "Dec 29, 8:50 PM"},
                    ],
                },
            },
        },
        {
            "id": "ledger", "name": "Harbor Ledger API", "kind": "Payments service",
            "summary": "Records charges, refunds, and account balances for every Northwind order.",
            "health": "degraded", "healthNote": "Refund latency above its SLO since Dec 29, 7:10 PM",
            "owners": ["payments-team"], "repositories": ["northwind/ledger"],
            "published": ["harbor-ledger", "packages/harbor-ledger"],
            "release": {
                "id": "ledger-PAY-88", "ticket": "PAY-88", "title": "Idempotent refund requests",
                "version": "v5.2.0-rc.1", "commit": "bbb222", "failing_version": "v5.2.0-rc.1",
                "requirement": "Retrying a refund request with the same idempotency key must never refund twice. Refund p95 latency must stay under 800 ms.",
                "design": "docs/design/PAY-88-idempotent-refunds.md, approved on Dec 27.",
                "environments": [
                    {"name": "Dev", "version": "v5.2.0-rc.1", "state": "pass", "at": "Dec 29, 5:02 PM",
                     "note": "Promoted automatically after build and unit tests passed"},
                    {"name": "Staging", "version": "v5.2.0-rc.1", "state": "fail", "at": "Dec 29, 7:10 PM",
                     "note": "Promotion stopped: performance test failed"},
                    {"name": "Production", "version": "v5.1.4", "state": "pending", "at": "Not reached",
                     "note": "Promotion requires a human decision"},
                ],
                "uat": {
                    "state": "blocked",
                    "evidence": [
                        {"group": "Unit tests", "source": "GitHub Actions · pytest", "result": "pass", "detail": "1,208 of 1,208 passed", "at": "Dec 29, 4:58 PM"},
                        {"group": "Integration tests", "source": "Staging test suite", "result": "pass", "detail": "143 of 143 passed", "at": "Dec 29, 6:55 PM"},
                        {"group": "Security scan", "source": "Snyk dependency scan", "result": "pass", "detail": "0 critical, 0 high", "at": "Dec 29, 6:58 PM"},
                        {"group": "Code quality", "source": "SonarQube quality gate", "result": "warn", "detail": "Gate passed with 3 new minor code smells", "at": "Dec 29, 6:59 PM"},
                        {"group": "Performance test", "source": "k6 load test on staging", "result": "fail", "detail": "Refund p95 1.36 s (target under 0.8 s) at 150 requests/s", "at": "Dec 29, 7:10 PM"},
                        {"group": "SLO compliance", "source": "Staging monitoring", "result": "fail", "detail": "Refund latency SLO missed for 40 minutes", "at": "Dec 29, 7:50 PM"},
                    ],
                },
            },
        },
        {
            "id": "clinic", "name": "Lumen Clinic Portal", "kind": "Patient-facing clinical app",
            "summary": "Lets patients of the fictional Lumen Clinic book visits, view results, and message their care team.",
            "health": "healthy", "healthNote": "All SLOs met over the last 30 days",
            "owners": ["clinic-team"], "repositories": ["lumen/clinic"],
            "published": ["lumen/clinic"],
            "release": {
                "id": "clinic-CARE-37", "ticket": "CARE-37", "title": "Online appointment booking",
                "version": "v3.4.0", "commit": "ccc333",
                "requirement": "Patients can book, reschedule, and cancel visits online. A slot can never be double-booked. The booking page must load in under 3 seconds.",
                "design": "docs/design/CARE-37-online-booking.md, approved by the clinical product owner on Dec 22.",
                "environments": [
                    {"name": "Dev", "version": "v3.4.0", "state": "pass", "at": "Dec 23, 10:15 AM", "note": "Promoted automatically"},
                    {"name": "Staging", "version": "v3.4.0", "state": "pass", "at": "Dec 23, 1:30 PM", "note": "Promoted automatically"},
                    {"name": "Production", "version": "v3.4.0", "state": "pass", "at": "Dec 23, 3:05 PM", "note": "Promoted after UAT approval"},
                ],
                "uat": {
                    "state": "approved", "approver": "Dana R., Clinic operations lead", "decidedAt": "Dec 23, 3:02 PM",
                    "signoff": "Watched the staging demo and booked, rescheduled, and cancelled a visit on staging.",
                    "comment": "Booked, moved, and cancelled a test visit. Confirmation messages arrived each time.",
                    "evidence": [
                        {"group": "Unit tests", "source": "GitHub Actions · vitest", "result": "pass", "detail": "341 of 341 passed", "at": "Dec 23, 10:02 AM"},
                        {"group": "Integration tests", "source": "Staging test suite", "result": "pass", "detail": "64 of 64 passed, including two patients booking the same slot", "at": "Dec 23, 1:12 PM"},
                        {"group": "Security scan", "source": "Snyk dependency scan", "result": "pass", "detail": "0 critical, 0 high", "at": "Dec 23, 1:18 PM"},
                        {"group": "Code quality", "source": "SonarQube quality gate", "result": "pass", "detail": "Gate passed · 0 new bugs", "at": "Dec 23, 1:19 PM"},
                        {"group": "Performance test", "source": "Lighthouse on staging", "result": "pass", "detail": "Booking page load 1.8 s (target under 3.0 s)", "at": "Dec 23, 1:25 PM"},
                        {"group": "SLO compliance", "source": "Staging monitoring, 24-hour soak", "result": "pass", "detail": "Availability 99.96% · error rate 0.03%", "at": "Dec 23, 2:50 PM"},
                    ],
                },
            },
        },
    ]


def prototype_runs():
    """Agent runs for the prototype apps, with last-event times for status rules."""
    t = "2026-12-30T03:24:00+00:00"
    stuck_at = "2026-12-30T02:40:00+00:00"  # 50 minutes before DEMO_NOW
    running_at = "2026-12-30T03:28:00+00:00"
    return [
        _run("storefront", "req", "Requirements agent", "requirements", "SHOP-214", "done",
             "Write acceptance criteria for guest checkout", "2026-12-28T15:10:00+00:00",
             "2026-12-28T15:16:00+00:00", "coding-model-xl",
             [_step(1, "read", "docs/requirements/SHOP-201.md", "ok", "2026-12-28T15:11:00+00:00"),
              _step(2, "edit", "docs/requirements/SHOP-214.md", "ok", "2026-12-28T15:14:00+00:00",
                    diff="@@ -0,0 +1,2 @@\n+# SHOP-214 Guest checkout\n+1. Guest checkout without an account.")],
             allowed=["docs/requirements/"], usage=(12000, 3000)),
        _run("storefront", "design", "Design agent", "design", "SHOP-214", "done",
             "Design the guest checkout flow", "2026-12-28T19:15:00+00:00",
             "2026-12-28T19:29:00+00:00", "coding-model-xl",
             [_step(1, "read", "docs/requirements/SHOP-214.md", "ok", "2026-12-28T19:16:00+00:00"),
              _step(2, "edit", "docs/design/SHOP-214-guest-checkout.md", "ok", "2026-12-28T19:22:00+00:00",
                    diff="@@ -0,0 +1,2 @@\n+# Design: guest checkout\n+- New route /checkout/guest.")],
             allowed=["docs/design/"], usage=(14000, 4000)),
        _run("storefront", "build", "Coding agent", "build", "SHOP-214", "done",
             "Implement guest checkout and saved addresses", "2026-12-29T20:30:00+00:00",
             "2026-12-29T21:08:00+00:00", "coding-model-xl",
             [_step(1, "read", "packages/harbor-ledger/client.ts", "ok", "2026-12-29T20:31:00+00:00"),
              _step(2, "edit", "src/checkout/GuestCheckout.tsx", "ok", "2026-12-29T20:40:00+00:00",
                    diff="@@ -40,6 +40,8 @@\n+  if (guest) {\n+    return <GuestForm />;\n+  }"),
              _step(3, "test", "npm test -- --run", "ok", "2026-12-29T21:05:00+00:00", output="Tests  412 passed (412)")],
             allowed=["src/", "tests/"], usage=(80000, 22000), consumed_version="v5.1.4"),
        _run("storefront", "test", "Test agent", "test", "SHOP-214", "done",
             "Add integration tests for guest checkout", "2026-12-29T22:20:00+00:00",
             "2026-12-29T22:42:00+00:00", "coding-model-m",
             [_step(1, "edit", "tests/integration/guest_checkout.spec.ts", "ok", "2026-12-29T22:28:00+00:00",
                    diff="@@ -0,0 +1,1 @@\n+test(\"guest checkout places an order\", ...);"),
              _step(2, "test", "npm run test:integration -- --env staging", "ok", "2026-12-29T22:40:00+00:00",
                    output="Tests  86 passed (86)")],
             allowed=["tests/"], usage=(30000, 8000)),
        _run("storefront", "sec", "Security agent", "security", "SHOP-214", "done",
             "Scan dependencies and review address handling", "2026-12-30T00:35:00+00:00",
             "2026-12-30T00:44:00+00:00", "coding-model-m",
             [_step(1, "command", "snyk test --severity-threshold=high", "ok", "2026-12-30T00:38:00+00:00",
                    output="0 critical, 0 high, 2 low")],
             allowed=["security/"], commands_ok=["snyk test"], usage=(9000, 2000)),
        _run("storefront", "perf", "Performance agent", "performance", "SHOP-214", "done",
             "Load test checkout on staging", "2026-12-30T00:44:00+00:00",
             "2026-12-30T00:56:00+00:00", "coding-model-m",
             [_step(1, "command", "k6 run perf/checkout-load.js", "ok", "2026-12-30T00:50:00+00:00",
                    output="p(95)=1.42s")],
             allowed=["perf/"], usage=(7000, 1500)),
        _run("ledger", "build", "Coding agent", "build", "PAY-88", "done",
             "Make refund requests idempotent", "2026-12-29T21:40:00+00:00",
             "2026-12-29T22:31:00+00:00", "coding-model-xl",
             [_step(1, "edit", "ledger/idempotency.py", "ok", "2026-12-29T21:50:00+00:00",
                    diff="@@ -0,0 +1,2 @@\n+def remember(key, refund_id):\n+    ..."),
              _step(2, "test", "python -m pytest -q", "ok", "2026-12-29T22:28:00+00:00", output="1208 passed")],
             allowed=["ledger/"], usage=(60000, 18000)),
        _run("ledger", "test", "Test agent", "test", "PAY-88", "done",
             "Test duplicate refund retries", "2026-12-29T23:10:00+00:00",
             "2026-12-29T23:37:00+00:00", "coding-model-m",
             [_step(1, "test", "python -m pytest tests/integration -q --env staging", "ok",
                    "2026-12-29T23:35:00+00:00", output="143 passed")],
             allowed=["tests/"], usage=(20000, 5000)),
        _run("ledger", "sec", "Security agent", "security", "PAY-88", "done",
             "Scan dependencies and review refund authorization", "2026-12-30T00:56:00+00:00",
             "2026-12-30T01:04:00+00:00", "coding-model-m",
             [_step(1, "command", "snyk test --severity-threshold=high", "ok", "2026-12-30T01:00:00+00:00",
                    output="0 critical, 0 high")],
             allowed=["security/"], usage=(8000, 1600)),
        _run("ledger", "perf", "Performance agent", "performance", "PAY-88", "failed",
             "Load test refunds on staging", "2026-12-30T01:00:00+00:00",
             "2026-12-30T01:10:00+00:00", "coding-model-m",
             [_step(1, "command", "k6 run perf/refunds-load.js", "failed", "2026-12-30T01:08:00+00:00",
                    output="p(95)=1.36s FAILED")],
             allowed=["perf/"], last_test="failed", fail_reason="The last test failed.",
             usage=(11000, 2400)),
        _run("ledger", "fix", "Coding agent", "build", "PAY-88", "running",
             "Rework: cache idempotency lookups to meet the latency target",
             "2026-12-30T02:05:00+00:00", None, "coding-model-xl",
             [_step(1, "read", "perf/PAY-88-results.json", "ok", stuck_at),
              _step(2, "edit", "migrations/0088_idempotency_index.sql", "ok", stuck_at,
                    diff="@@ -0,0 +1,1 @@\n+CREATE UNIQUE INDEX CONCURRENTLY idempotency_keys_key_idx ON idempotency_keys (key);"),
              _step(3, "test", "python -m pytest -q", "running", stuck_at, output="Running...")],
             allowed=["ledger/", "migrations/"], last_event_at=stuck_at, heartbeat_at=stuck_at,
             reachable=True, control_agent_id="local-ledger", budget=0.50, usage=(90000, 25000)),
        _run("clinic", "build", "Coding agent", "build", "CARE-37", "done",
             "Build online booking, rescheduling, and cancellation", "2026-12-22T20:00:00+00:00",
             "2026-12-22T20:47:00+00:00", "coding-model-xl",
             [_step(1, "edit", "src/api/slots.ts", "ok", "2026-12-22T20:20:00+00:00",
                    diff="@@ -20,5 +20,6 @@\n+  if (updated.count === 0) throw new SlotTakenError(slotId);"),
              _step(2, "test", "npm test -- --run", "ok", "2026-12-22T20:44:00+00:00", output="Tests  341 passed (341)")],
             allowed=["src/"], usage=(50000, 14000)),
        _run("clinic", "test", "Test agent", "test", "CARE-37", "done",
             "Test booking, double-booking, and cancellation", "2026-12-23T15:30:00+00:00",
             "2026-12-23T15:56:00+00:00", "coding-model-m",
             [_step(1, "test", "npm run test:integration -- --env staging", "ok", "2026-12-23T15:54:00+00:00",
                    output="Tests  64 passed (64)")],
             allowed=["tests/"], usage=(18000, 4000)),
        _run("clinic", "sec", "Security agent", "security", "CARE-37", "done",
             "Check that patients can only see their own visits", "2026-12-23T19:14:00+00:00",
             "2026-12-23T19:20:00+00:00", "coding-model-m",
             [_step(1, "command", "snyk test --severity-threshold=high", "ok", "2026-12-23T19:16:00+00:00",
                    output="0 critical, 0 high")],
             allowed=["security/"], usage=(6000, 1200)),
        _run("clinic", "perf", "Performance agent", "performance", "CARE-37", "done",
             "Measure booking page load time", "2026-12-23T19:21:00+00:00",
             "2026-12-23T19:28:00+00:00", "coding-model-m",
             [_step(1, "command", "lighthouse https://staging.lumen.example/book --preset=desktop", "ok",
                    "2026-12-23T19:25:00+00:00", output="LCP 1.8 s")],
             allowed=["perf/"], usage=(5000, 900)),
        _run("clinic", "watch", "Test agent", "test", "CARE-41", "running",
             "Watch booking on staging after the CARE-37 release",
             "2026-12-30T03:20:00+00:00", None, "coding-model-m",
             [_step(1, "command", "npm run test:integration -- --env staging --grep booking", "running",
                    running_at, output="Running...")],
             allowed=["tests/"], last_event_at=running_at, heartbeat_at=running_at,
             reachable=True, control_agent_id="local-clinic", usage=(4000, 800)),
    ]


def _run(app_id, run_id, name, role, ticket, outcome, task, started, ended, model, steps,
         allowed=None, commands_ok=None, last_test=None, fail_reason=None, last_event_at=None,
         heartbeat_at=None, reachable=False, control_agent_id=None, budget=None, usage=None,
         consumed_version=None):
    last = last_event_at or (steps[-1]["at"] if steps else started)
    run = {
        "id": f"{app_id}-{run_id}", "app_id": app_id, "release_id": f"{app_id}-{ticket}",
        "name": name, "role": role, "ticket": ticket, "task": task, "prompt": task,
        "model": model, "started_at": started, "ended_at": ended, "outcome": outcome,
        "stop_status": "error" if outcome == "failed" and last_test != "failed" else ("completed" if ended else None),
        "last_test": last_test, "fail_reason": fail_reason, "steps": steps,
        "edited_paths": [s["target"] for s in steps if s["kind"] == "edit"],
        "commands": [s["target"] for s in steps if s["kind"] == "command"],
        "allowed_paths": allowed or [], "command_allowlist": commands_ok,
        "retries": 0, "last_event_at": last, "heartbeat_at": heartbeat_at,
        "reachable": reachable, "control_agent_id": control_agent_id, "budget": budget,
        "paused": False, "killed": False, "consumed_version": consumed_version,
        "source": "prototype", "usage_tokens": usage,
    }
    if ended and outcome == "failed":
        run["stop_status"] = "completed"
        run["last_test"] = last_test or "failed"
    return run


def shop_app_and_runs():
    records = [item for item in read_log(RECORDED)]
    runs, items = build(fill_gaps(records))
    item = items[0]
    children = [r for r in runs if r.steps]
    agents = []
    fleet_runs = []
    for run in children:
        role = run.stage if run.stage != "unknown" else "unknown"
        steps = []
        for step in run.steps:
            row = {"seq": step.seq, "kind": step.kind, "target": step.target, "status": step.status,
                   "at": step.at, "ms": int(step.duration_ms or 0)}
            if step.detail.get("diff"):
                row["diff"] = step.detail["diff"]
            if step.detail.get("output") or step.detail.get("summary"):
                row["output"] = step.detail.get("output") or step.detail.get("summary")
            steps.append(row)
        last_test = next((s.status for s in reversed(run.steps) if s.kind == "test"), None)
        fleet_runs.append({
            "id": run.id, "app_id": "shop", "release_id": "shop-SHOP-201",
            "name": run.agent, "role": role, "ticket": "SHOP-201",
            "task": (run.title or run.prompt or "").split("\n")[0],
            "prompt": run.prompt or run.title, "model": "headless",
            "started_at": run.started_at, "ended_at": run.ended_at, "outcome": run.outcome,
            "stop_status": run.stop_status, "last_test": last_test, "fail_reason": run.reason,
            "steps": steps, "edited_paths": [s.target for s in run.steps if s.kind == "edit"],
            "commands": [s.target for s in run.steps if s.kind == "command"],
            "allowed_paths": ["live-run/"], "command_allowlist": ["python3 -m unittest"],
            "retries": max((s.attempt for s in run.steps), default=1) - 1,
            "last_event_at": run.ended_at or run.started_at, "heartbeat_at": None,
            "reachable": False, "control_agent_id": None, "budget": None,
            "paused": False, "killed": False, "source": "recorded",
            "stage_reason": run.stage_reason, "work_item_id": item.id,
        })
        agents.append(run.id)
    tests = next((r for r in children if r.stage == "test"), None)
    test_summary = "Tests recorded in the SHOP-201 run"
    if tests:
        last = next((s for s in reversed(tests.steps) if s.kind == "test"), None)
        if last:
            test_summary = last.detail.get("summary") or last.detail.get("output") or test_summary
    app = {
        "id": "shop", "name": "Northwind Pricing", "kind": "Recorded agent run",
        "summary": "The real SHOP-201 run: four agents took one discount fix through requirements, build, test, and review.",
        "health": "healthy", "healthNote": "Recorded locally. Cost is unknown because the recording has no token usage.",
        "owners": ["pricing"], "repositories": ["live-run"],
        "published": ["live-run/pricing.py"],
        "source": "recorded",
        "release": {
            "id": "shop-SHOP-201", "ticket": "SHOP-201", "title": item.title,
            "version": "local-SHOP-201", "commit": "recorded",
            "requirement": "order_total must apply a percentage discount, reject discounts above 100, and cap the discount at 50.",
            "design": "No design document was recorded. The coding agent implemented the requirements directly.",
            "environments": [
                {"name": "Dev", "version": "local-SHOP-201", "state": "pass", "at": "Dec 29, 4:06 PM",
                 "note": "Recorded agent run finished"},
                {"name": "Staging", "version": "—", "state": "pending", "at": "Not recorded",
                 "note": "This recording stopped at review"},
                {"name": "Production", "version": "—", "state": "pending", "at": "Not reached",
                 "note": "Promotion requires a human decision"},
            ],
            "uat": {
                "state": "blocked",
                "evidence": [
                    {"group": "Unit tests", "source": "Recorded test agent", "result": "pass",
                     "detail": str(test_summary).strip().split("\n")[0][:120], "at": "Dec 29, 4:06 PM"},
                    {"group": "Review", "source": "Recorded review agent", "result": "pass",
                     "detail": "Review agent approved the discount change", "at": "Dec 29, 4:06 PM"},
                ],
            },
        },
        "agent_ids": agents,
    }
    return app, fleet_runs


def releases_from(apps):
    rows = []
    for app in apps:
        release = dict(app["release"])
        release["app_id"] = app["id"]
        release["evidence_snapshot"] = evidence_hash(release.get("uat", {}).get("evidence"))
        release["approval_id"] = None
        release["previous_production"] = next(
            (e["version"] for e in release.get("environments", []) if e["name"] == "Production"), None)
        rows.append(release)
    return rows


def usage_from(runs):
    rows = []
    for run in runs:
        usage = run.pop("usage_tokens", None)
        if not usage:
            run["cost"] = None
            continue
        row = attach({
            "id": f"{run['id']}:usage", "run_id": run["id"], "app_id": run["app_id"],
            "release_id": run.get("release_id"), "step": len(run.get("steps") or []),
            "model": run.get("model"), "input_tokens": usage[0], "output_tokens": usage[1],
            "at": run.get("ended_at") or run.get("last_event_at") or run.get("started_at"),
        })
        run["cost"] = row["cost"]
        rows.append(row)
    return rows


def load_demo(store):
    apps = prototype_apps()
    shop, shop_runs = shop_app_and_runs()
    apps.append(shop)
    runs = prototype_runs()
    runs.extend(shop_runs)
    usage = usage_from(runs)
    store.put_meta("now", DEMO_NOW)
    store.put_meta("demo", True)
    store.put_meta("as_of", "Dec 29, 2026, 9:30 PM CT")
    store.replace_apps(apps)
    store.replace_runs(runs)
    store.replace_usage(usage)
    store.replace_dependencies(edges_from_runs(apps, runs))
    for release in releases_from(apps):
        store.put_release(release)
    with store._connect() as db:
        db.execute("DELETE FROM audit")
        db.execute("DELETE FROM commands")
        db.execute("DELETE FROM sessions")
        db.execute("DELETE FROM alerts")
    store.append_audit("system", "seed", "fleet", DEMO_NOW, {"apps": [a["id"] for a in apps]})
    return apps, runs
