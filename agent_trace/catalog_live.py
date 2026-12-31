"""Load Model Board catalog-agent events into the fleet dashboard."""

import json
from pathlib import Path

from .model import Run, Step
from .snapshot import evidence_hash


def dedupe_events(events):
    found, seen = [], set()
    for event in events:
        if event.get("source") != "catalog-agent" or not event.get("run_id"):
            continue
        key = (event.get("run_id"), event.get("kind"), event.get("at"),
               json.dumps(event.get("step"), sort_keys=True) if event.get("step") else "")
        if key in seen:
            continue
        seen.add(key)
        found.append(event)
    found.sort(key=lambda event: event.get("at") or "")
    return found


def read_events(path):
    paths = path if isinstance(path, (list, tuple)) else [path]
    events = []
    for item in paths:
        item = Path(item)
        if not item.exists():
            continue
        for line in item.read_text().splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            events.append(event)
    return dedupe_events(events)


def _steps(events):
    rows = []
    for event in events:
        step = event.get("step")
        if not step:
            continue
        row = {"seq": step.get("seq") or len(rows) + 1, "kind": step.get("kind") or "other",
               "target": step.get("target") or "", "status": step.get("status") or "unknown",
               "at": step.get("at") or event.get("at"), "ms": 0}
        if step.get("output"):
            row["output"] = step["output"]
        rows.append(row)
    return rows


def catalog_runs(events):
    grouped = {}
    order = []
    for event in events:
        run_id = event["run_id"]
        if run_id not in grouped:
            grouped[run_id] = []
            order.append(run_id)
        grouped[run_id].append(event)
    runs = []
    for run_id in order:
        rows = grouped[run_id]
        start = next((e for e in rows if e.get("kind") == "start"), rows[0])
        end = next((e for e in reversed(rows) if e.get("kind") == "end" or e.get("ended")), None)
        steps = _steps(rows)
        failed = (end or {}).get("stop_status") == "error" or any(s["status"] == "failed" for s in steps)
        runs.append({
            "id": run_id, "app_id": "models", "release_id": f"models-{(start.get('ticket') or 'MOD')}",
            "name": start.get("agent") or run_id, "role": start.get("role") or "unknown",
            "ticket": start.get("ticket"), "task": (start.get("prompt") or "").split("\n")[0],
            "prompt": start.get("prompt"), "model": None,
            "started_at": start.get("at"), "ended_at": (end or {}).get("at"),
            "outcome": "failed" if failed else ("done" if end else "running"),
            "stop_status": (end or {}).get("stop_status"),
            "last_test": next((s["status"] for s in reversed(steps) if s["kind"] == "test"), None),
            "fail_reason": (end or {}).get("reason") or "",
            "steps": steps,
            "edited_paths": [s["target"] for s in steps if s["kind"] == "edit"],
            "commands": [s["target"] for s in steps if s["kind"] == "command"],
            "allowed_paths": ["web/", "catalog/", "models.json"], "command_allowlist": None,
            "retries": 0, "last_event_at": rows[-1].get("at"),
            "heartbeat_at": None, "reachable": False, "control_agent_id": None,
            "budget": None, "paused": False, "killed": False, "source": "catalog-agent",
            "stage_reason": f"Catalog agent role is {start.get('role')}",
            "work_item_id": start.get("ticket"), "cost": None,
        })
    return runs


def catalog_app(runs):
    ticket = next((r.get("ticket") for r in reversed(runs) if r.get("ticket")), "MOD")
    latest = [r for r in runs if r.get("ticket") == ticket] or runs
    failed = [r for r in latest if r.get("outcome") == "failed"]
    tests = [r for r in latest if r.get("role") == "test"]
    evidence = []
    if tests:
        steps = [s for s in tests[-1]["steps"] if s["kind"] == "test"]
        if steps:
            passed = sum(1 for s in steps if s["status"] == "ok")
            evidence.append({"group": "Source check", "source": "Checker",
                             "result": "pass" if passed == len(steps) else "fail",
                             "detail": f"{passed}/{len(steps)} source checks passed",
                             "at": steps[-1]["at"]})
    return {
        "id": "models", "name": "Model Board", "kind": "Catalog agents",
        "summary": "Company watchers, a checker, and a publisher keep the public model catalog current.",
        "health": "degraded" if failed else "healthy",
        "healthNote": "A failed check holds the catalog back.",
        "owners": ["catalog"], "repositories": ["model-board"],
        "published": ["web/models.json"],
        "source": "catalog-agent",
        "release": {
            "id": f"models-{ticket}", "ticket": ticket, "title": "Publish checked model cards",
            "version": ticket, "commit": "catalog",
            "requirement": "Publish a model card only when the official source supports every field.",
            "design": "Watchers propose. The checker verifies. The publisher writes.",
            "environments": [
                {"name": "Dev", "version": ticket, "state": "pass" if runs else "pending",
                 "at": "Live", "note": "Watchers read official pages"},
                {"name": "Staging", "version": ticket if tests else "—",
                 "state": "fail" if failed else ("pass" if tests else "pending"),
                 "at": "Live", "note": "Checker compares fields to the source"},
                {"name": "Production", "version": ticket if not failed and runs else "—",
                 "state": "fail" if failed else ("pass" if runs else "pending"),
                 "at": "Live", "note": "Publisher writes the public catalog"},
            ],
            "uat": {
                "state": "blocked" if failed else "ready",
                "demo": {
                    "title": f"{ticket} catalog demo · recorded by the catalog agents",
                    "scenes": [
                        {"t": "0:00", "url": "model-board/jobs", "title": "Start with the job",
                         "lines": ["Hardest work", "Coding and agents", "Cheap at volume"],
                         "caption": "The catalog opens on the job, not a dump of specs."},
                        {"t": "0:12", "url": "model-board/jobs/code", "title": "Coding and agents",
                         "lines": ["Claude Opus 5.6", "GPT-6.2 Sol", "Grok 4.7", "Gemini Neon"],
                         "caption": "A job click shortlists the models that fit that work."},
                        {"t": "0:24", "url": "model-board/models", "title": "GPT-6.2 Sol",
                         "lines": ["Context 1.05M", "Input $2.00 / 1M", "Official source"],
                         "caption": "Each card shows price, context, and the official source."},
                        {"t": "0:36", "url": "model-board/compare", "title": "Compare side by side",
                         "lines": ["GPT-6.2 Sol", "Claude Opus 5.6", "Price, context, role"],
                         "caption": "Two models can be compared before a decision."},
                    ],
                },
                "sandbox": {
                    "kind": "catalog",
                    "url": "djhdq5nlf5o5k.cloudfront.net",
                    "hint": "Open the catalog, pick a job, open a card, and compare two models.",
                },
                "criteria": [
                    {"id": "jobs", "text": "Picking a job shows a shortlist of models for that work.", "scene": 1, "manual": True},
                    {"id": "card", "text": "Each card shows price, context, and an official source.", "scene": 2, "manual": True},
                    {"id": "compare", "text": "Two models can be compared side by side.", "scene": 3, "manual": True},
                    {"id": "checked", "text": "A published card is backed by the checker against the official page.", "scene": 2, "manual": True},
                ],
                "evidence": evidence or [
                    {"group": "Source check", "source": "Checker", "result": "pending",
                     "detail": "Waiting for a checker run", "at": "Live"}
                ],
            },
        },
    }


def catalog_release(app, store):
    release = dict(app["release"])
    release["app_id"] = app["id"]
    release["evidence_snapshot"] = evidence_hash(release.get("uat", {}).get("evidence"))
    existing = store.get_release(release["id"])
    if existing and existing.get("approval_id"):
        release["approval_id"] = existing["approval_id"]
        release["approval_version"] = existing.get("approval_version")
        release["approval_snapshot"] = existing.get("approval_snapshot")
        release["approval_commit"] = existing.get("approval_commit")
        release["uat_decision"] = existing.get("uat_decision")
    else:
        release["approval_id"] = None
    return release


def trace_runs(events):
    """Turn catalog-agent events into the same Run objects Live trace uses."""
    grouped, order = {}, []
    for event in events:
        run_id = event["run_id"]
        if run_id not in grouped:
            grouped[run_id] = []
            order.append(run_id)
        grouped[run_id].append(event)
    runs = []
    for run_id in order:
        rows = grouped[run_id]
        start = next((e for e in rows if e.get("kind") == "start"), rows[0])
        end = next((e for e in reversed(rows) if e.get("kind") == "end" or e.get("ended")), None)
        prompt = start.get("prompt") or start.get("agent") or run_id
        run = Run(
            id=run_id, source="catalog-agent", session_id=run_id, repo="model-board",
            branch=None, base_commit=None, prompt=prompt, started_at=start.get("at") or "",
            ended_at=(end or {}).get("at"), stop_status=(end or {}).get("stop_status") or ("completed" if end else None),
            agent=start.get("agent") or run_id, agent_type=start.get("role"),
            title=prompt,
        )
        run.stage = start.get("role") if start.get("role") in ("requirements", "design", "build", "test", "review", "release") else "unknown"
        run.stage_reason = f"Catalog agent role is {start.get('role')}"
        for index, event in enumerate(rows, 1):
            step = event.get("step")
            if not step:
                continue
            detail = {}
            if step.get("output"):
                detail["output"] = step["output"]
            run.steps.append(Step(
                seq=step.get("seq") or len(run.steps) + 1,
                kind=step.get("kind") or "other",
                target=step.get("target") or "",
                status=step.get("status") or "unknown",
                at=step.get("at") or event.get("at") or run.started_at,
                detail=detail,
                source_ref=f"catalog:{run_id}:{index}",
            ))
        runs.append(run)
    return runs


def merge_catalog(store, path):
    events = read_events(path)
    if not events:
        return []
    runs = catalog_runs(events)
    app = catalog_app(runs)
    store.put_app(app)
    store.put_release(catalog_release(app, store))
    for run in runs:
        store.put_run(run)
    return runs
