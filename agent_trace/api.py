"""The read-only API routes, shared by the local server and AWS Lambda."""

import re

ID = re.compile(r"^[A-Za-z0-9_.:-]{1,80}$")


def route(store, path, demo=False, refresh=None):
    """Return (status code, body) for a GET request."""
    for name, listing in (("runs", store.list_runs), ("items", store.list_items)):
        if path == f"/api/{name}":
            if refresh:
                refresh()
            return 200, {"demo": demo, name: listing()}
    for prefix, get in (("/api/runs/", store.get_run), ("/api/items/", store.get_item)):
        if path.startswith(prefix) and ID.match(path[len(prefix):]):
            found = get(path[len(prefix):])
            if found:
                return 200, found
    return 404, {"error": "not found"}
