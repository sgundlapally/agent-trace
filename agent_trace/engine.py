"""Rebuild fleet views from stored runs: status, alerts, costs, dependencies."""

from datetime import datetime, timezone

from . import deps, rules, status
from .audit import verify
from .costs import PRICE_TABLE


def now_of(store):
    frozen = store.get_meta("now")
    if frozen and store.get_meta("demo"):
        return frozen
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def refresh(store):
    """Recompute status and alerts. Acknowledgements already stored are kept."""
    now = now_of(store)
    previous = {a["id"]: a for a in store.list_alerts()}
    runs = store.list_runs()
    apps = store.list_apps()
    open_alerts = []
    for run in runs:
        found, current, reason = rules.alerts_for(run, now)
        previous_status = run.get("status")
        run["status"] = current
        run["status_reason"] = reason
        if previous_status != current or not run.get("status_since"):
            run["status_since"] = run.get("last_event_at") or run.get("started_at") or now
        run["last_status"] = current
        store.put_run(run)
        for alert in found:
            old = previous.get(alert["id"])
            if old:
                alert["opened_at"] = old.get("opened_at") or alert["opened_at"]
                alert["acknowledged_by"] = old.get("acknowledged_by")
                alert["acknowledged_at"] = old.get("acknowledged_at")
                alert["resolved_at"] = old.get("resolved_at")
            if not alert.get("resolved_at"):
                open_alerts.append(alert)
    dependencies = store.list_dependencies()
    for alert in deps_alerts(apps, dependencies, now):
        old = previous.get(alert["id"])
        if old:
            alert["opened_at"] = old.get("opened_at") or alert["opened_at"]
            alert["acknowledged_by"] = old.get("acknowledged_by")
            alert["acknowledged_at"] = old.get("acknowledged_at")
            alert["resolved_at"] = old.get("resolved_at")
        if not alert.get("resolved_at"):
            open_alerts.append(alert)
    # Keep resolved alerts that no longer fire, so the history stays visible.
    firing = {a["id"] for a in open_alerts}
    for old in previous.values():
        if old["id"] not in firing:
            if not old.get("resolved_at"):
                old["resolved_at"] = now
            open_alerts.append(old)
    store.replace_alerts(open_alerts)
    return now


def deps_alerts(apps, dependencies, now):
    return rules.dependency_alerts(apps, dependencies, now)


def fleet_view(store, app=None, status_filter=None, role=None):
    refresh(store)
    now = now_of(store)
    rows = []
    apps = {a["id"]: a for a in store.list_apps()}
    for run in store.list_runs():
        if run.get("status") not in status.OPEN and run.get("status") not in ("failed", "killed"):
            # Fleet lists open work and recent failures. Catalog agents finish
            # quickly, so keep their last completed cycle visible.
            if run.get("status") == "done" and run.get("source") != "catalog-agent":
                continue
        if app and run.get("app_id") != app:
            continue
        if status_filter and run.get("status") != status_filter:
            continue
        if role and run.get("role") != role:
            continue
        started = run.get("status_since") or run.get("last_event_at") or run.get("started_at")
        rows.append({
            "id": run["id"], "app_id": run["app_id"],
            "app": apps.get(run["app_id"], {}).get("name"),
            "ticket": run.get("ticket"), "role": run.get("role"), "name": run.get("name"),
            "status": run.get("status"), "reason": run.get("status_reason"),
            "current_step": (run.get("steps") or [{}])[-1].get("target") if run.get("steps") else None,
            "status_since": run.get("status_since"),
            "time_in_status_s": status.seconds_between(started, now) if started else None,
            "cost": run.get("cost"), "reachable": run.get("reachable"),
            "task": run.get("task"),
        })
    rows.sort(key=lambda r: ({"stuck": 0, "failed": 1, "killed": 1, "paused": 2, "running": 3}.get(r["status"], 9), r["app"] or ""))
    return {"now": now, "as_of": store.get_meta("as_of"), "runs": rows}


def dashboard(store):
    refresh(store)
    apps = store.list_apps()
    runs = store.list_runs()
    by_app = {}
    for run in runs:
        by_app.setdefault(run["app_id"], []).append(public_run(run))
    releases = {r["id"]: r for r in store.list_releases()}
    packed = []
    for app in apps:
        release = releases.get(app["release"]["id"], app["release"])
        packed.append({**app, "release": {**app["release"], **{k: release[k] for k in release if k in (
            "approval_id", "evidence_snapshot", "version", "commit", "uat_decision")}},
                       "agents": by_app.get(app["id"], [])})
        packed[-1]["release"]["uat"] = app["release"]["uat"]
        if release.get("uat_decision"):
            packed[-1]["release"]["uat"] = {**app["release"]["uat"], **release["uat_decision"]}
        packed[-1]["release"]["environments"] = release.get("environments") or app["release"]["environments"]
    return {
        "asOf": store.get_meta("as_of") or now_of(store),
        "demo": bool(store.get_meta("demo")),
        "apps": packed,
        "alerts": [a for a in store.list_alerts() if not a.get("resolved_at")],
        "dependencies": store.list_dependencies(),
    }


def public_run(run):
    state = {"done": "done", "failed": "failed", "running": "running", "stuck": "stuck",
             "paused": "paused", "killed": "failed"}.get(run.get("status") or run.get("outcome"), "waiting")
    if run.get("outcome") == "done" or run.get("status") == "done":
        state = "done"
    return {
        "id": run["id"], "name": run.get("name"), "role": run.get("role"), "ticket": run.get("ticket"),
        "state": state, "status": run.get("status"), "health": "degraded" if run.get("status") in ("stuck", "failed") else (
            "unknown" if run.get("cost") is None and run.get("source") == "recorded" else "healthy"),
        "task": run.get("task"), "prompt": run.get("prompt"), "model": run.get("model"),
        "started": run.get("started_at"), "duration": run.get("ended_at") or "in progress",
        "steps": run.get("steps") or [], "cost": run.get("cost"),
        "reachable": run.get("reachable"), "status_reason": run.get("status_reason"),
        "evidence": [],
        "contributions": [{"kind": "Changed" if s["kind"] == "edit" else "Reported",
                           "target": s["target"], "detail": s["kind"]}
                          for s in (run.get("steps") or []) if s["kind"] in ("edit", "command", "test")][:4],
    }


def costs(store, group="app"):
    refresh(store)
    usage = store.list_usage()
    runs = {r["id"]: r for r in store.list_runs()}
    buckets = {}
    unknown = []

    def key_for(run, row=None):
        if group == "agent":
            return (run or {}).get("name") or (row or {}).get("run_id") or "unknown"
        if group == "run":
            return (run or {}).get("id") or (row or {}).get("run_id") or "unknown"
        if group == "release":
            return (run or {}).get("release_id") or (row or {}).get("release_id") or "unknown"
        return (run or {}).get("app_id") or (row or {}).get("app_id") or "unknown"

    for run in runs.values():
        if run.get("cost") is None:
            unknown.append(run["id"])
            key = key_for(run)
            bucket = buckets.setdefault(key, {"key": key, "cost": None, "input_tokens": 0, "output_tokens": 0, "runs": 0})
            bucket["runs"] += 1
    for row in usage:
        run = runs.get(row["run_id"], {})
        key = key_for(run, row)
        bucket = buckets.setdefault(key, {"key": key, "cost": 0.0, "input_tokens": 0, "output_tokens": 0, "runs": 0})
        if row.get("cost") is None:
            continue
        if bucket["cost"] is None:
            bucket["cost"] = 0.0
        bucket["cost"] = round(bucket["cost"] + row["cost"], 6)
        bucket["input_tokens"] += row.get("input_tokens") or 0
        bucket["output_tokens"] += row.get("output_tokens") or 0
        bucket["runs"] += 1
    return {"group": group, "price_table": PRICE_TABLE, "rows": list(buckets.values()),
            "unknown_runs": unknown}


def audit_view(store, release_id=None):
    entries = store.list_audit(release_id)
    return {"intact": verify(store.list_audit()), "entries": entries}
