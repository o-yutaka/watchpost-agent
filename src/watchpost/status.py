"""Live monitoring — a tiny local status server (stdlib http.server).

Serves, on 127.0.0.1:<port> (default 8765, env WATCHPOST_PORT):
  GET  /            — status page with a Kill button (usable from a phone
                      over the LAN/Tailscale)
  GET  /status.json — machine-readable run state, updated each cycle
  POST /kill        — one action stops the run: sets the stop event and
                      writes the STOP file, so a later check also sees it.
The server never exposes anything but run state; it takes no other input.
"""
from __future__ import annotations

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class StatusServer:
    def __init__(self, root: str, port: int, stop_event: threading.Event):
        self.root = root
        self.port = port
        self.stop_event = stop_event
        self.state: dict = {"state": "starting"}
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def update(self, **kw) -> None:
        self.state.update(kw)
        path = os.path.join(self.root, "status.json")
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.state, f, indent=2, sort_keys=True)
        os.replace(tmp, path)

    def kill(self, source: str) -> None:
        """The single kill action: flag + STOP file, honoured between steps."""
        self.stop_event.set()
        stop_file = os.environ.get("WATCHPOST_STOP_FILE", os.path.join(self.root, "STOP"))
        with open(stop_file, "w", encoding="utf-8") as f:
            f.write(f"killed via {source}\n")

    def start(self) -> None:
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # keep the console clean
                pass

            def do_GET(self):
                if self.path == "/status.json":
                    body = json.dumps(server.state, indent=2, sort_keys=True).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                else:
                    st = server.state
                    body = (
                        "<html><head><meta charset=utf-8><meta http-equiv=refresh content=5>"
                        "<title>Watchpost status</title></head><body>"
                        f"<h1>Watchpost — {st.get('state', '?')}</h1>"
                        f"<p>run: {st.get('run_id', '-')}</p>"
                        f"<p>step: {st.get('step', '-')}</p>"
                        f"<p>current target: {st.get('current_target', '-')}</p>"
                        f"<p>diffs found: {st.get('diffs_found', 0)} · "
                        f"pages: {st.get('pages_fetched', 0)} · "
                        f"bytes: {st.get('bytes_fetched', 0)}</p>"
                        "<form method=POST action=/kill>"
                        "<button type=submit>STOP THE RUN</button></form>"
                        "</body></html>"
                    ).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                if self.path == "/kill":
                    server.kill("POST /kill")
                    body = b"kill accepted - the run stops between steps\n"
                    self.send_response(200)
                    self.send_header("Content-Type", "text/plain")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

        self._httpd = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._httpd:
            self._httpd.shutdown()
            self._httpd.server_close()
