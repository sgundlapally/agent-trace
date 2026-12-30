"""Local web server: the viewer, the read API, and the local control API."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .api import route
from . import control, fleet_api

WEB = Path(__file__).resolve().parent.parent / "web"
FILES = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
         "/data.js": ("data.js", "text/javascript"), "/trace.html": ("trace.html", "text/html"),
         "/trace.js": ("trace.js", "text/javascript"), "/traces.js": ("traces.js", "text/javascript"),
         "/style.css": ("style.css", "text/css"), "/trace.css": ("trace.css", "text/css")}


def make_server(store, port=8765, refresh=None, demo=False, fleet=None):
    class Handler(BaseHTTPRequestHandler):
        def send(self, code, body, kind="application/json", cookie=None):
            if kind == "application/json":
                body = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", kind + "; charset=utf-8")
            self.send_header("Content-Security-Policy", "default-src 'self'")
            self.send_header("Cache-Control", "no-store")
            if cookie:
                self.send_header("Set-Cookie", cookie)
            self.end_headers()
            self.wfile.write(body)

        def local(self):
            host = (self.headers.get("Host") or "").split(":")[0]
            return host in ("127.0.0.1", "localhost")

        def do_GET(self):
            # Refuse requests addressed to other hostnames (DNS rebinding).
            if not self.local():
                return self.send(403, {"error": "forbidden"})
            path = self.path.split("?")[0]
            if path in FILES:
                name, kind = FILES[path]
                return self.send(200, (WEB / name).read_bytes(), kind)
            if fleet:
                if refresh:
                    refresh()
                found = fleet_api.read(fleet, self.path)
                if found:
                    if path == "/api/session":
                        session = control.actor(fleet, control.cookie_id(self.headers.get("Cookie")))
                        return self.send(200, {"session": session})
                    return self.send(*found)
            self.send(*route(store, path, demo, refresh))

        def do_POST(self):
            if not self.local():
                return self.send(403, {"error": "forbidden"})
            if not fleet:
                return self.send(404, {"error": "not found"})
            body = fleet_api.parse_body(self)
            if body is None:
                return self.send(400, {"error": "invalid json"})
            session_id = control.cookie_id(self.headers.get("Cookie"))
            code, result = fleet_api.write(fleet, self.path, body, session_id)
            cookie = None
            if self.path.split("?")[0] == "/api/session" and code == 200:
                cookie = f"{control.SESSION_COOKIE}={result['id']}; Path=/; HttpOnly; SameSite=Strict"
            self.send(code, result, cookie=cookie)

        def log_message(self, *args):
            pass

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)
