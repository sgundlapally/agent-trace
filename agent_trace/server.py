"""Step 5: a read-only local web server for the viewer."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"
FILES = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
         "/style.css": ("style.css", "text/css")}


def make_server(store, port=8765, refresh=None, demo=False):
    class Handler(BaseHTTPRequestHandler):
        def send(self, code, body, kind="application/json"):
            if kind == "application/json":
                body = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", kind + "; charset=utf-8")
            self.send_header("Content-Security-Policy", "default-src 'self'")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            # Refuse requests addressed to other hostnames (DNS rebinding).
            host = (self.headers.get("Host") or "").split(":")[0]
            if host not in ("127.0.0.1", "localhost"):
                return self.send(403, {"error": "forbidden"})
            path = self.path.split("?")[0]
            if path in FILES:
                name, kind = FILES[path]
                return self.send(200, (WEB / name).read_bytes(), kind)
            if path == "/api/runs":
                if refresh:
                    refresh()
                return self.send(200, {"demo": demo, "runs": store.list_runs()})
            if path == "/api/items":
                if refresh:
                    refresh()
                return self.send(200, {"demo": demo, "items": store.list_items()})
            for prefix, get in (("/api/runs/", store.get_run), ("/api/items/", store.get_item)):
                if path.startswith(prefix):
                    found = get(path[len(prefix):])
                    if found:
                        return self.send(200, found)
            self.send(404, {"error": "not found"})

        def log_message(self, *args):
            pass

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)
