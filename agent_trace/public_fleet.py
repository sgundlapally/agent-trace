"""Build the read-only fleet answers the public site can serve.

The hosted API never accepts writes. These snapshots are rebuilt from the
published trace file, the same way the local live dashboard is.
"""

import tempfile
from pathlib import Path

from . import engine
from .fleet_store import FleetStore
from .catalog_live import merge_catalog
from .live import load_live


def snapshot_from_log(path):
    with tempfile.TemporaryDirectory() as folder:
        store = FleetStore(Path(folder) / "fleet.db")
        load_live(store, [path])
        merge_catalog(store, path)
        dashboard = engine.dashboard(store)
        dashboard["readOnly"] = True
        dashboard["demo"] = False
        return {
            "dashboard": dashboard,
            "fleet": engine.fleet_view(store),
            "alerts": {"alerts": store.list_alerts()},
            "costs": {group: engine.costs(store, group) for group in ("app", "agent", "run", "release")},
            "audit": engine.audit_view(store),
            "dependencies": {"apps": [{"id": a["id"], "name": a["name"]} for a in store.list_apps()],
                             "edges": store.list_dependencies()},
            "runs": {app["id"]: {"runs": [engine.public_run(r) for r in store.list_runs()
                                          if r.get("app_id") == app["id"]]}
                     for app in store.list_apps()},
        }


def read(snapshot, path):
    from .fleet_api import query
    if not snapshot:
        return 404, {"error": "not found"}
    route, params = query(path)
    if route == "/api/dashboard":
        return 200, snapshot["dashboard"]
    if route == "/api/fleet":
        view = dict(snapshot["fleet"])
        runs = view.get("runs") or []
        if params.get("app"):
            runs = [r for r in runs if r.get("app_id") == params["app"]]
        if params.get("status"):
            runs = [r for r in runs if r.get("status") == params["status"]]
        if params.get("role"):
            runs = [r for r in runs if r.get("role") == params["role"]]
        view["runs"] = runs
        return 200, view
    if route == "/api/alerts":
        alerts = snapshot["alerts"]["alerts"]
        if params.get("open") == "1":
            alerts = [a for a in alerts if not a.get("resolved_at")]
        return 200, {"alerts": alerts}
    if route == "/api/costs":
        group = params.get("group") or "app"
        return 200, snapshot["costs"].get(group) or snapshot["costs"]["app"]
    if route == "/api/audit":
        return 200, snapshot["audit"]
    if route == "/api/dependencies":
        return 200, snapshot["dependencies"]
    if route == "/api/session":
        return 200, {"session": None, "readOnly": True}
    if route.startswith("/api/apps/") and route.endswith("/runs"):
        app_id = route[len("/api/apps/"):-len("/runs")]
        found = snapshot["runs"].get(app_id)
        return (200, found) if found else (404, {"error": "not found"})
    return None
