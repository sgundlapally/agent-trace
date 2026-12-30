"""Control actions: sign-in, commands, UAT, deploy gate, rollback, alert ack.

Control actions fail closed. A pause or kill that cannot be confirmed is
reported as failed, never assumed. Approvals are append-only audit records.
"""

import hashlib
import uuid
from datetime import datetime, timezone

from . import deps, engine
from .snapshot import evidence_hash

ROLES = {
    "reviewer": {"pause", "resume", "uat", "ack"},
    "release_manager": {"pause", "resume", "kill", "rollback", "uat", "ack", "promote"},
}
COMMAND_TIMEOUT_S = 15
SESSION_COOKIE = "aproof_session"


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sign_in(store, name, role):
    if role not in ROLES:
        return 400, {"error": "role must be reviewer or release_manager"}
    if not name or not str(name).strip():
        return 400, {"error": "name is required"}
    session = {"id": uuid.uuid4().hex, "name": str(name).strip(), "role": role, "at": now()}
    store.put_session(session)
    store.append_audit(session["name"], "sign_in", session["id"], session["at"], {"role": role})
    return 200, session


def actor(store, session_id):
    if not session_id:
        return None
    return store.get_session(session_id)


def require(store, session_id, action):
    session = actor(store, session_id)
    if not session:
        return None, (401, {"error": "sign in required"})
    if action not in ROLES.get(session["role"], ()):
        return None, (403, {"error": f"{session['role']} cannot {action}"})
    return session, None


def ingest(store, batch, collector_id=None):
    """Validate a collector batch and append it to the event stream."""
    if not isinstance(batch, list) or not batch:
        return 400, {"error": "batch must be a non-empty list"}
    accepted = []
    for event in batch:
        if not isinstance(event, dict) or "run_id" not in event or "at" not in event:
            return 400, {"error": "each event needs run_id and at"}
        seq = store.append_event(event["run_id"], event["at"], {**event, "collector_id": collector_id})
        accepted.append(seq)
        apply_event(store, event)
    engine.refresh(store)
    return 200, {"accepted": accepted}


def apply_event(store, event):
    """Incremental processor: update one run from one new event."""
    run = store.get_run(event["run_id"])
    if not run:
        return
    run["last_event_at"] = event["at"]
    if event.get("kind") == "heartbeat":
        run["heartbeat_at"] = event["at"]
        run["reachable"] = True
        run["control_agent_id"] = event.get("control_agent_id") or run.get("control_agent_id")
    if event.get("kind") == "usage" and event.get("usage"):
        from .costs import attach
        row = attach({**event["usage"], "id": f"{run['id']}:{event['at']}", "run_id": run["id"],
                      "app_id": run.get("app_id"), "release_id": run.get("release_id"), "at": event["at"]})
        run["cost"] = row["cost"]
    if event.get("step"):
        steps = list(run.get("steps") or [])
        steps.append(event["step"])
        run["steps"] = steps
        if event["step"].get("kind") == "edit":
            run["edited_paths"] = list(run.get("edited_paths") or []) + [event["step"].get("target")]
        if event["step"].get("kind") == "command":
            run["commands"] = list(run.get("commands") or []) + [event["step"].get("target")]
        if event["step"].get("kind") == "test":
            run["last_test"] = event["step"].get("status")
    if event.get("ended"):
        run["ended_at"] = event["at"]
        run["stop_status"] = event.get("stop_status") or "completed"
        run["outcome"] = "failed" if run["stop_status"] == "error" else run.get("outcome") or "done"
    store.put_run(run)


def command(store, session_id, run_id, body):
    action = (body or {}).get("action")
    if action not in ("pause", "resume", "kill"):
        return 400, {"error": "action must be pause, resume, or kill"}
    session, err = require(store, session_id, action)
    if err:
        return err
    command_id = (body or {}).get("id") or uuid.uuid4().hex
    existing = store.get_command(command_id)
    if existing:
        return 200, existing
    run = store.get_run(run_id)
    if not run:
        return 404, {"error": "run not found"}
    at = engine.now_of(store) if store.get_meta("demo") else now()
    record = {
        "id": command_id, "run_id": run_id, "action": action,
        "requested_by": session["name"], "requested_at": at,
        "confirmed_at": None, "result": "pending",
    }
    if action in ("pause", "kill") and not run.get("reachable"):
        record["result"] = "failed"
        record["detail"] = "The run cannot be reached. The control agent is not connected."
        store.put_command(record)
        store.append_audit(session["name"], action, run_id, at, {"result": "failed", "command_id": command_id})
        return 409, record
    store.put_command(record)
    store.append_audit(session["name"], action, run_id, at, {"result": "pending", "command_id": command_id})
    if store.get_meta("demo") and run.get("reachable"):
        return confirm(store, command_id, ok=True)
    return 202, record


def confirm(store, command_id, ok=True, detail=None):
    record = store.get_command(command_id)
    if not record:
        return 404, {"error": "command not found"}
    if record["result"] != "pending":
        return 200, record
    at = engine.now_of(store) if store.get_meta("demo") else now()
    record["confirmed_at"] = at
    record["result"] = "confirmed" if ok else "failed"
    if detail:
        record["detail"] = detail
    store.put_command(record)
    run = store.get_run(record["run_id"])
    if ok and run:
        if record["action"] == "pause":
            run["paused"] = True
        elif record["action"] == "resume":
            run["paused"] = False
        elif record["action"] == "kill":
            run["killed"] = True
            run["ended_at"] = at
            run["outcome"] = "failed"
            run["fail_reason"] = "Failed by intervention."
        store.put_run(run)
    store.append_audit(record["requested_by"], record["action"] + "_confirm", record["run_id"], at,
                       {"result": record["result"], "command_id": command_id})
    engine.refresh(store)
    return 200, record


def expire_pending(store):
    """A command that is not confirmed within the timeout is failed."""
    at = engine.now_of(store) if store.get_meta("demo") else now()
    for record in store.list_commands():
        if record["result"] != "pending":
            continue
        waited = (datetime.fromisoformat(at) - datetime.fromisoformat(record["requested_at"])).total_seconds()
        if waited > COMMAND_TIMEOUT_S:
            confirm(store, record["id"], ok=False, detail="The control agent did not confirm in time.")


def uat(store, session_id, release_id, body):
    session, err = require(store, session_id, "uat")
    if err:
        return err
    release = store.get_release(release_id)
    app = store.get_app(release["app_id"]) if release else None
    if not release or not app:
        return 404, {"error": "release not found"}
    engine.refresh(store)
    evidence = app["release"]["uat"].get("evidence") or []
    if app["release"]["uat"].get("state") == "blocked" or any(e.get("result") == "fail" for e in evidence):
        return 409, {"error": "UAT opens only after staging checks pass."}
    failing = deps.consumed_failing(release, store.list_dependencies(), store.list_apps())
    if failing:
        provider, edge = failing
        return 409, {"error": f"UAT is blocked while {provider['name']} {edge['version']} is failing."}
    decision = (body or {}).get("decision")
    if decision not in ("approve", "reject"):
        return 400, {"error": "decision must be approve or reject"}
    snapshot = evidence_hash(evidence)
    if snapshot != release.get("evidence_snapshot"):
        release["approval_id"] = None
    at = engine.now_of(store) if store.get_meta("demo") else now()
    approval_id = uuid.uuid4().hex
    record = {
        "state": "approved" if decision == "approve" else "blocked",
        "approver": session["name"], "decidedAt": at, "decision": decision,
        "comment": (body or {}).get("comment") or "",
        "criteria": (body or {}).get("criteria") or {},
        "approval_id": approval_id, "version": release["version"],
        "evidence_snapshot": snapshot,
    }
    if decision == "approve":
        release["approval_id"] = approval_id
        release["approval_version"] = release["version"]
        release["approval_snapshot"] = snapshot
        release["approval_commit"] = release.get("commit")
    else:
        release["approval_id"] = None
    release["uat_decision"] = record
    store.put_release(release)
    store.append_audit(session["name"], "uat_" + decision, release_id, at, {
        "release_id": release_id, "version": release["version"],
        "evidence_snapshot": snapshot, "approval_id": approval_id,
    })
    return 200, record


def approval_valid(release):
    if not release.get("approval_id"):
        return False, "No approval is recorded for this release."
    if release.get("approval_version") != release.get("version"):
        return False, "The approval is for a different release version."
    if release.get("approval_commit") != release.get("commit"):
        return False, "A new commit invalidated the approval."
    if release.get("approval_snapshot") != release.get("evidence_snapshot"):
        return False, "The evidence snapshot changed after approval."
    return True, "Approval matches this release version and evidence snapshot."


def promote(store, session_id, release_id):
    session, err = require(store, session_id, "promote")
    if err:
        return err
    release = store.get_release(release_id)
    if not release:
        return 404, {"error": "release not found"}
    ok, reason = approval_valid(release)
    at = engine.now_of(store) if store.get_meta("demo") else now()
    if not ok:
        store.append_audit(session["name"], "promote_refused", release_id, at, {"reason": reason})
        return 409, {"error": reason, "promoted": False}
    envs = release.get("environments") or []
    staging = next((e for e in envs if e["name"] == "Staging"), None)
    production = next((e for e in envs if e["name"] == "Production"), None)
    if production and staging:
        release["previous_production"] = production.get("version")
        production.update({"state": "pass", "version": staging["version"], "at": at,
                           "note": f"Promoted after approval by {session['name']}"})
    store.put_release(release)
    app = store.get_app(release["app_id"])
    if app:
        app["release"]["environments"] = envs
        store.put_app(app)
    store.append_audit(session["name"], "promote", release_id, at, {
        "release_id": release_id, "version": release["version"],
        "approval_id": release["approval_id"],
    })
    return 200, {"promoted": True, "release": release}


def rollback(store, session_id, release_id):
    session, err = require(store, session_id, "rollback")
    if err:
        return err
    release = store.get_release(release_id)
    if not release:
        return 404, {"error": "release not found"}
    at = engine.now_of(store) if store.get_meta("demo") else now()
    previous = release.get("previous_production")
    production = next((e for e in release.get("environments") or [] if e["name"] == "Production"), None)
    if not production or not previous:
        return 409, {"error": "No previous production version is recorded."}
    production.update({"state": "pass", "version": previous, "at": at,
                       "note": f"Rolled back by {session['name']}. History was not rewritten."})
    release["approval_id"] = None
    store.put_release(release)
    app = store.get_app(release["app_id"])
    if app:
        app["release"]["environments"] = release["environments"]
        store.put_app(app)
    store.append_audit(session["name"], "rollback", release_id, at, {
        "release_id": release_id, "version": previous,
    })
    engine.refresh(store)
    return 200, {"rolled_back": True, "version": previous}


def ack(store, session_id, alert_id):
    session, err = require(store, session_id, "ack")
    if err:
        return err
    alert = store.get_alert(alert_id)
    if not alert:
        return 404, {"error": "alert not found"}
    at = engine.now_of(store) if store.get_meta("demo") else now()
    alert["acknowledged_by"] = session["name"]
    alert["acknowledged_at"] = at
    store.put_alert(alert)
    store.append_audit(session["name"], "ack", alert_id, at, {"rule": alert.get("rule")})
    return 200, alert


def note_commit(store, release_id, commit):
    """A new commit invalidates the approval."""
    release = store.get_release(release_id)
    if not release:
        return
    release["commit"] = commit
    store.put_release(release)


def cookie_id(header):
    if not header:
        return None
    for part in header.split(";"):
        name, _, value = part.strip().partition("=")
        if name == SESSION_COOKIE:
            return value
    return None


def session_token(session):
    return hashlib.sha256(session["id"].encode()).hexdigest()[:16]
