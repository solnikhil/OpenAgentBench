"""Serve a WorldSite on a private Unix domain socket (one per attempt).

The socket lives in a fresh per-attempt directory (mode 0700) that is
bind-mounted into that attempt's browser sandbox only; nothing listens on a
TCP port, so no other attempt, host service or network peer can reach it.
Requests are handled one at a time under a lock because the simulator is not
thread-safe.
"""
import os
import socketserver
import threading
from http.server import BaseHTTPRequestHandler

MAX_REQUEST_BODY = 64 * 1024


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"
    server_version = "world"
    sys_version = ""

    def _serve(self, method):
        length = self.headers.get("Content-Length")
        try:
            size = int(length) if length else 0
        except ValueError:
            size = -1
        if size < 0 or size > MAX_REQUEST_BODY:
            status, headers, body = 413, {"Content-Type": "text/plain"}, b"too large"
        else:
            data = self.rfile.read(size) if size else b""
            with self.server.lock:
                status, headers, body = self.server.site.handle(method, self.path, data)
        self.send_response(status)
        for key, value in headers.items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802 - http.server naming
        self._serve("GET")

    def do_POST(self):  # noqa: N802
        self._serve("POST")

    def log_message(self, *args):
        return None

    def address_string(self):
        return "sandbox"


class WorldServer(socketserver.UnixStreamServer):
    def __init__(self, path, site):
        self.site = site
        self.lock = threading.Lock()
        super().__init__(path, _Handler)
        os.chmod(path, 0o600)
        self.thread = threading.Thread(target=self.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)

    def start(self):
        self.thread.start()
        return self

    def stop(self):
        self.shutdown()
        self.server_close()
        self.thread.join(timeout=5)
