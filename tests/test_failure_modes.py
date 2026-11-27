"""Failure-mode tests — the behaviours the demo traps exercise, pinned
down as fast unit/integration tests. No external network: every server
is a local throwaway on 127.0.0.1. Run: ./run.sh test
"""
import json
import os
import shutil
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import pytest

from watchpost.fetch import FetchError, fetch
from watchpost.policy import Policy
from watchpost.runner import Runner


def serve(handler_cls):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, httpd.server_address[1]


class Quiet:
    def log_message(self, *a):
        pass


def test_slow_drip_body_stall_becomes_fetch_error():
    """A server that stalls mid-body must surface as FetchError (the
    per-item failure), never as a raw TimeoutError escaping fetch() —
    the raw error used to kill the whole run (demo-04 trap)."""

    class Drip(Quiet, BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", "100000")
            self.end_headers()
            self.wfile.write(b"<html><head><title>slow</title>")
            self.wfile.flush()
            time.sleep(5)
            try:
                self.wfile.write(b"</head></html>")
            except (BrokenPipeError, ConnectionResetError):
                pass

    httpd, port = serve(Drip)
    try:
        with pytest.raises(FetchError, match="timed out|error reading body"):
            fetch(f"http://127.0.0.1:{port}/drip", Policy({"127.0.0.1"}),
                  1_000_000, "/tmp", timeout=1)
    finally:
        httpd.shutdown()


def test_http_500_becomes_fetch_error():
    class Boom(Quiet, BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(500)
            self.end_headers()

    httpd, port = serve(Boom)
    try:
        with pytest.raises(FetchError, match="HTTP 500"):
            fetch(f"http://127.0.0.1:{port}/x", Policy({"127.0.0.1"}),
                  1_000_000, "/tmp", timeout=5)
    finally:
        httpd.shutdown()


def test_redirect_loop_becomes_fetch_error():
    class Loop(Quiet, BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", "/loop")
            self.end_headers()

    httpd, port = serve(Loop)
    try:
        with pytest.raises(FetchError, match="too many redirects"):
            fetch(f"http://127.0.0.1:{port}/loop", Policy({"127.0.0.1"}),
                  1_000_000, "/tmp", timeout=5)
    finally:
        httpd.shutdown()


@pytest.fixture
def root(tmp_path):
    repo = os.path.join(os.path.dirname(__file__), "..")
    shutil.copytree(os.path.join(repo, "fixtures"), tmp_path / "fixtures")
    shutil.copy(os.path.join(repo, "watchlist.toml"), tmp_path / "watchlist.toml")
    return str(tmp_path)


def test_corrupt_snapshot_is_quarantined_and_run_rebaselines(root):
    """A snapshot file that is not valid JSON must not kill the run:
    it is quarantined to <file>.corrupt-<stamp> and the target simply
    re-baselines."""
    snap_dir = os.path.join(root, "snapshots")
    os.makedirs(snap_dir)
    with open(os.path.join(snap_dir, "fixture-price.json"), "w") as f:
        f.write("{ this is not json !!!")
    r = Runner(root, os.path.join(root, "watchlist.toml"), enable_status=False)
    code = r.run()
    assert code == 0
    outcomes = {x["target_id"]: x["outcome"] for x in r.results}
    assert outcomes["fixture-price"] == "baseline"
    names = os.listdir(snap_dir)
    assert any(n.startswith("fixture-price.json.corrupt-") for n in names)
    with open(os.path.join(snap_dir, "fixture-price.json")) as f:
        json.load(f)  # the replacement snapshot is valid JSON


def test_kill_mid_run_aborts_before_all_targets(root):
    """STOP written while a run is in flight: the run aborts at the next
    step boundary instead of working through the whole watchlist."""

    class Slow(Quiet, BaseHTTPRequestHandler):
        def do_GET(self):
            time.sleep(0.4)
            body = b"<html><head><title>slow page</title></head></html>"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    httpd, port = serve(Slow)
    targets = "".join(
        f"[[targets]]\nid = \"t{i}\"\nname = \"T{i}\"\n"
        f"url = \"http://127.0.0.1:{port}/p{i}\"\n"
        f"fields = [{{ name = \"title\", kind = \"title\" }}]\n\n"
        for i in range(6)
    )
    cfg = (
        "[limits]\nmax_pages = 20\nmax_bytes_per_page = 100000\n"
        "max_bytes_total = 1000000\nmax_seconds = 120\n"
        "max_actions_per_run = 50\nverify_attempts = 2\n\n" + targets
    )
    with open(os.path.join(root, "watchlist.toml"), "w") as f:
        f.write(cfg)

    def killer():
        time.sleep(1.0)
        with open(os.path.join(root, "STOP"), "w") as f:
            f.write("killed via test\n")

    threading.Thread(target=killer, daemon=True).start()
    try:
        r = Runner(root, os.path.join(root, "watchlist.toml"),
                   mock_mode=False, enable_status=False)
        t0 = time.monotonic()
        code = r.run()
        elapsed = time.monotonic() - t0
        assert code == 130
        assert len(r.results) < 6  # did NOT work through the whole list
        assert elapsed < 3.0  # un-killed, 6 x 0.4 s of fetches alone is 2.4 s
        with open(os.path.join(root, "traces", f"run-{r.run_id}.jsonl")) as f:
            lines = [json.loads(line) for line in f if line.strip()]
        assert any(ln["kind"] == "kill" for ln in lines)
    finally:
        httpd.shutdown()
