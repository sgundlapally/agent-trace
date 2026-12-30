"""Fleet read routes and the separate control routes."""

import json
import re
from urllib.parse import parse_qs, unquote, urlparse

from . import control, engine
from .api import ID

RELEASE = re.compile(r"^[A-Za-z0-9_.:-]{1,80}$")


def query(path):
    parsed = urlparse(path)
    return unquote(parsed.path), {k: v[0] for k, v in parse_qs(parsed.query).items()}


def read(store, path):
    route, params = query(path)
    if route == "/api/dashboard":
        return 200, engine.dashboard(store)
    if route == "/api/fleet":
        return 200, engine.fleet_view(store, params.get("app"), params.get("status"), params.get("role"))
    if route == "/api/alerts":
        engine.refresh(store)
        alerts = store.list_alerts()
        if params.get("open") == "1":
            alerts = [a for a in alerts if not a.get("resolved_at")]
        return 200, {"alerts": alerts}
    if route == "/api/costs":
        return 200, engine.costs(store, params.get("group") or "app")
    if route == "/api/audit":
        return 200, engine.audit_view(store, params.get("release"))
    if route == "/api/dependencies":
        engine.refresh(store)
        return 200, {"apps": [{"id": a["id"], "name": a["name"]} for a in store.list_apps()],
                     "edges": store.list_dependencies()}
    if route == "/api/session":
        return 200, {"session": None}
    if route.startswith("/api/apps/") and route.endswith("/runs"):
        app_id = route[len("/api/apps/"):-len("/runs")]
        if ID.match(app_id):
            engine.refresh(store)
            return 200, {"runs": [engine.public_run(r) for r in store.list_runs() if r.get("app_id") == app_id]}
    if route.startswith("/api/commands/") and ID.match(route[len("/api/commands/"):]):
        found = store.get_command(route[len("/api/commands/"):])
        return (200, found) if found else (404, {"error": "not found"})
    return None


def write(store, path, body, session_id):
    route, _ = query(path)
    body = body or {}
    if route == "/api/session":
        return control.sign_in(store, body.get("name"), body.get("role"))
    if route == "/api/ingest":
        return control.ingest(store, body.get("events") or body if isinstance(body, list) else body.get("events"),
                              body.get("collector_id") if isinstance(body, dict) else None)
    if route.startswith("/api/runs/") and route.endswith("/commands"):
        run_id = route[len("/api/runs/"):-len("/commands")]
        if ID.match(run_id) or RELEASE.match(run_id):
            return control.command(store, session_id, run_id, body)
    if route.startswith("/api/commands/") and route.endswith("/confirm"):
        command_id = route[len("/api/commands/"):-len("/confirm")]
        return control.confirm(store, command_id, ok=body.get("ok", True), detail=body.get("detail"))
    if route.startswith("/api/releases/") and route.endswith("/uat"):
        release_id = route[len("/api/releases/"):-len("/uat")]
        if RELEASE.match(release_id):
            return control.uat(store, session_id, release_id, body)
    if route.startswith("/api/releases/") and route.endswith("/promote"):
        release_id = route[len("/api/releases/"):-len("/promote")]
        if RELEASE.match(release_id):
            return control.promote(store, session_id, release_id)
    if route.startswith("/api/releases/") and route.endswith("/rollback"):
        release_id = route[len("/api/releases/"):-len("/rollback")]
        if RELEASE.match(release_id):
            return control.rollback(store, session_id, release_id)
    if route.startswith("/api/alerts/") and route.endswith("/ack"):
        alert_id = route[len("/api/alerts/"):-len("/ack")]
        return control.ack(store, session_id, alert_id)
    if route.startswith("/api/releases/") and route.endswith("/commit"):
        release_id = route[len("/api/releases/"):-len("/commit")]
        control.note_commit(store, release_id, body.get("commit") or "changed")
        return 200, store.get_release(release_id)
    return 404, {"error": "not found"}


def parse_body(handler):
    length = int(handler.headers.get("Content-Length") or 0)
    if length <= 0:
        return {}
    raw = handler.rfile.read(length)
    try:
        return json.loads(raw.decode() or "{}")
    except ValueError:
        return None
