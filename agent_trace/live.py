"""Turn captured agent runs into the fleet dashboard.

The existing pipeline still decides stage and outcome. This module only
places those runs on an application so the fleet view can judge status.
"""

from pathlib import Path

from .adapter import read_log
from .deps import edges_from_runs
from .pipeline import build
from .seed import releases_from
from .snapshot import evidence_hash
from .transcripts import fill_gaps

KEEP = ("paused", "killed", "reachable", "heartbeat_at", "control_agent_id")


def _steps(run):
    rows = []
    for step in run.steps:
        row = {"seq": step.seq, "kind": step.kind, "target": step.target, "status": step.status,
               "at": step.at, "ms": int(step.duration_ms or 0)}
        if step.detail.get("diff"):
            row["diff"] = step.detail["diff"]
        if step.detail.get("output") or step.detail.get("summary"):
            row["output"] = step.detail.get("output") or step.detail.get("summary")
        rows.append(row)
    return rows


def _last_event(run):
    if run.steps:
        return run.steps[-1].at
    return run.ended_at or run.started_at


def load_live(store, log_paths):
    records = [item for path in log_paths if Path(path).exists() for item in read_log(path)]
    runs, items = build(fill_gaps(records)) if records else ([], [])
    previous = {r["id"]: r for r in store.list_runs()}
    item_by_run = {run_id: item for item in items for run_id in item.run_ids}
    parents = {run.parent_id for run in runs if run.parent_id}
    fleet_runs = []
    for run in runs:
        if run.id in parents or run.agent == "Coordinator":
            continue
        if not run.steps and not run.parent_id:
            continue
        item = item_by_run.get(run.id)
        ticket = (item.key if item else None) or "LIVE"
        last_test = next((s.status for s in reversed(run.steps) if s.kind == "test"), None)
        row = {
            "id": run.id, "app_id": "live", "release_id": f"live-{ticket}",
            "name": run.agent, "role": run.stage if run.stage != "unknown" else "unknown",
            "ticket": ticket, "task": (run.title or run.prompt or "").split("\n")[0],
            "prompt": run.prompt or run.title, "model": None,
            "started_at": run.started_at, "ended_at": run.ended_at, "outcome": run.outcome,
            "stop_status": run.stop_status, "last_test": last_test, "fail_reason": run.reason,
            "steps": _steps(run),
            "edited_paths": [s.target for s in run.steps if s.kind == "edit"],
            "commands": [s.target for s in run.steps if s.kind == "command"],
            "allowed_paths": ["live-run/"], "command_allowlist": None,
            "retries": max((s.attempt for s in run.steps), default=1) - 1,
            "last_event_at": _last_event(run), "heartbeat_at": None,
            "reachable": False, "control_agent_id": None, "budget": None,
            "paused": False, "killed": False, "source": "live",
            "stage_reason": run.stage_reason, "work_item_id": item.id if item else None,
            "cost": None,
        }
        old = previous.get(run.id)
        if old:
            for key in KEEP:
                row[key] = old.get(key, row[key])
            if old.get("killed"):
                row["ended_at"] = old.get("ended_at") or row["ended_at"]
                row["fail_reason"] = old.get("fail_reason") or row["fail_reason"]
        fleet_runs.append(row)

    ticket = next((item.key for item in items if item.key), "LIVE")
    title = next((item.title for item in items if item.key == ticket), "Live agent run")
    tests = [r for r in fleet_runs if r["role"] == "test"]
    evidence = []
    if tests:
        last = next((s for s in reversed(tests[-1]["steps"]) if s["kind"] == "test"), None)
        if last:
            evidence.append({"group": "Unit tests", "source": "Live test agent",
                             "result": "pass" if last["status"] == "ok" else "fail" if last["status"] == "failed" else "running",
                             "detail": (last.get("output") or last["status"])[:120], "at": last["at"]})
    app = {
        "id": "live", "name": "Live workspace", "kind": "Captured agent runs",
        "summary": "Runs recorded from this machine. Cost stays unknown until usage is reported.",
        "health": "unknown", "healthNote": "Live capture. Status comes from event timing.",
        "owners": ["local"], "repositories": ["live-run"],
        "published": ["live-run/pricing.py"],
        "source": "live",
        "release": {
            "id": f"live-{ticket}", "ticket": ticket, "title": title,
            "version": f"local-{ticket}", "commit": "live",
            "requirement": title,
            "design": "No design document is required for this local run.",
            "environments": [
                {"name": "Dev", "version": f"local-{ticket}", "state": "pass" if fleet_runs else "pending",
                 "at": "Live", "note": "Updated from captured agent events"},
                {"name": "Staging", "version": "—", "state": "pending", "at": "Not reached",
                 "note": "This local run stops at review"},
                {"name": "Production", "version": "—", "state": "pending", "at": "Not reached",
                 "note": "Promotion requires a human decision"},
            ],
            "uat": {"state": "blocked", "evidence": evidence or [
                {"group": "Unit tests", "source": "Live capture", "result": "pending",
                 "detail": "Waiting for a test run", "at": "Live"}
            ]},
        },
    }
    store.put_meta("demo", False)
    store.put_meta("now", None)
    store.put_meta("as_of", "Live")
    store.replace_apps([app])
    store.replace_runs(fleet_runs)
    store.replace_usage([])
    store.replace_dependencies(edges_from_runs([app], fleet_runs))
    for release in releases_from([app]):
        existing = store.get_release(release["id"])
        if existing and existing.get("approval_id"):
            release["approval_id"] = existing["approval_id"]
            release["approval_version"] = existing.get("approval_version")
            release["approval_snapshot"] = existing.get("approval_snapshot")
            release["approval_commit"] = existing.get("approval_commit")
            release["uat_decision"] = existing.get("uat_decision")
            release["environments"] = existing.get("environments") or release["environments"]
        release["evidence_snapshot"] = evidence_hash(app["release"]["uat"].get("evidence"))
        store.put_release(release)
    if not store.list_audit():
        store.append_audit("system", "live_start", "fleet", app["release"]["ticket"], {"runs": len(fleet_runs)})
    return [app], fleet_runs
