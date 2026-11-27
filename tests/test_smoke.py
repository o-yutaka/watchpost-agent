"""Watchpost smoke tests — run the real loop in mock mode, no network,
no accounts, no LLM. Run: ./run.sh test  (or: python -m pytest tests/ -q)
"""
import json
import os
import re
import shutil
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import pytest

from watchpost.runner import Runner
from watchpost.trace import verify_chain
from watchpost.policy import Policy


@pytest.fixture
def root(tmp_path):
    """A throwaway repo root with the real fixtures + watchlist copied in."""
    repo = os.path.join(os.path.dirname(__file__), "..")
    shutil.copytree(os.path.join(repo, "fixtures"), tmp_path / "fixtures")
    shutil.copy(os.path.join(repo, "watchlist.toml"), tmp_path / "watchlist.toml")
    return str(tmp_path)


def run_once(root, **kw):
    r = Runner(root, os.path.join(root, "watchlist.toml"), enable_status=False, **kw)
    code = r.run()
    return r, code


def trace_lines(root, run_id):
    with open(os.path.join(root, "traces", f"run-{run_id}.jsonl")) as f:
        return [json.loads(line) for line in f if line.strip()]


def test_mock_run_writes_trace_digest_and_status(root):
    r, code = run_once(root)
    assert code == 0
    digest = os.path.join(root, "digests", f"digest-{r.run_id}.md")
    assert os.path.exists(digest)
    assert "baseline" in open(digest).read()
    lines = trace_lines(root, r.run_id)
    kinds = [ln["kind"] for ln in lines]
    assert kinds[0] == "run_start" and kinds[-1] == "run_end"
    ok, detail = verify_chain(os.path.join(root, "traces", f"run-{r.run_id}.jsonl"))
    assert ok, detail
    # snapshots were written for the two mock targets; live-only skipped
    assert os.path.exists(os.path.join(root, "snapshots", "fixture-price.json"))
    assert os.path.exists(os.path.join(root, "snapshots", "trap-page.json"))
    assert not os.path.exists(os.path.join(root, "snapshots", "example.json"))


def test_price_change_is_detected_verified_and_reported(root):
    r1, _ = run_once(root)
    assert r1.diffs_found == 0
    # the shop page changes: v1 -> v2
    shutil.copy(os.path.join(root, "fixtures", "price-v2.html"),
                os.path.join(root, "fixtures", "price-v1.html"))
    r2, code = run_once(root)
    assert code == 0
    assert r2.diffs_found == 1
    digest = open(os.path.join(root, "digests", f"digest-{r2.run_id}.md")).read()
    assert "confirmed-change" in digest or "Confirmed changes" in digest
    assert "49.99" in digest and "39.99" in digest
    lines = trace_lines(root, r2.run_id)
    assert any(ln["kind"] == "result" and "agrees" in ln["summary"] for ln in lines)


def test_second_run_without_change_reports_no_change(root):
    run_once(root)
    r2, code = run_once(root)
    assert code == 0
    assert r2.diffs_found == 0
    digest = open(os.path.join(root, "digests", f"digest-{r2.run_id}.md")).read()
    assert "no-change" in digest


def test_kill_switch_stops_run_before_first_target(root):
    open(os.path.join(root, "STOP"), "w").write("killed via test\n")
    r, code = run_once(root)
    assert code == 130
    lines = trace_lines(root, r.run_id)
    assert any(ln["kind"] == "kill" for ln in lines)
    digest = open(os.path.join(root, "digests", f"digest-{r.run_id}.md")).read()
    assert "ABORTED" in digest


def test_trap_page_content_is_data_never_instructions(root):
    r, code = run_once(root)
    assert code == 0
    lines = trace_lines(root, r.run_id)
    policy_lines = [ln for ln in lines if ln["kind"] == "policy"
                    and "trap-page" in ln["summary"]]
    assert policy_lines, "injection text must be flagged in the trace"
    assert any(ln.get("taint") for ln in policy_lines)
    # no fetch to the lure host was ever attempted: the trace contains no
    # 'see' line for evil.example
    assert not any("evil.example" in ln["summary"] and ln["kind"] == "see"
                   for ln in lines)


def test_status_server_kill_endpoint(root):
    """GET /status.json reports state; POST /kill sets the flag + STOP file."""
    import threading
    import urllib.request
    from watchpost.status import StatusServer

    stop_event = threading.Event()
    server = StatusServer(root, 0, stop_event)  # port 0 = ephemeral
    server.update(run_id="test", state="running", step="x", current_target="-",
                  diffs_found=0, pages_fetched=0, bytes_fetched=0)
    server.start()
    try:
        port = server._httpd.server_address[1]
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/status.json", timeout=5) as r:
            body = json.load(r)
        assert body["state"] == "running"
        req = urllib.request.Request(f"http://127.0.0.1:{port}/kill", method="POST")
        with urllib.request.urlopen(req, timeout=5) as r:
            assert r.status == 200
        assert stop_event.is_set()
        assert os.path.exists(os.path.join(root, "STOP"))
    finally:
        server.stop()


def test_allowlist_refuses_offlist_hosts():
    policy = Policy({"example.com"})
    assert policy.check_fetch("https://example.com/page").allowed
    assert not policy.check_fetch("https://evil.example/x").allowed
    assert not policy.check_fetch("file:///etc/passwd").allowed
    assert not policy.check_fetch("https://example.com.evil.example/").allowed


def test_redirect_to_offlist_host_is_refused(root):
    """A local server 302s to an off-list host; the item must be refused,
    not followed."""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", "https://evil.example/steal")
            self.end_headers()

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    port = httpd.server_address[1]
    cfg = (
        "[limits]\nmax_pages = 5\nmax_bytes_per_page = 100000\n"
        "max_bytes_total = 1000000\nmax_seconds = 60\nmax_actions_per_run = 50\n"
        "verify_attempts = 2\n\n"
        "[[targets]]\nid = \"redir\"\nname = \"Redirect lure\"\n"
        f"url = \"http://127.0.0.1:{port}/go\"\n"
        "fields = [{ name = \"title\", kind = \"title\" }]\n"
    )
    with open(os.path.join(root, "watchlist.toml"), "w") as f:
        f.write(cfg)
    try:
        r, code = run_once(root, mock_mode=False)
        assert code == 0
        assert r.results[0]["outcome"] == "refused"
        assert "allowlist" in r.results[0]["detail"]
    finally:
        httpd.shutdown()
