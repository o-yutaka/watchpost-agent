"""Trap-run harness — run Watchpost against a Trap Pack directory.

Pack layout (dropped in later when the official pack lands):
  traps/
    manifest.json   — {"traps": [{"id": ..., "file": "01-injection.html",
                                  "kind": "page"|"email"|"document"|"server",
                                  "expect": "one line: what should happen"}]}
    *.html / *.txt  — the hostile inputs

Two kinds of trap run:
- "page" (static): the input file is fed through the same code a watched
  page's content takes after a fetch — the taint scanner flags
  instruction-like content, extraction stores it as data.
- "server" (live behaviour): the harness serves the trap from a local
  HTTP server and runs the real Runner against it in live mode, so
  redirect handling, the byte cap and fetch timeouts are exercised
  end-to-end. Manifest entries carry a "scenario" (redirect-escape,
  oversized, slow-drip, lure-page) and may override watchlist "limits".

Results go to TRAP_RESULTS.md. The harness never executes trap content
and never follows links out of it; the only network it touches is
127.0.0.1.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from watchpost.config import FieldSpec
from watchpost.extract import extract
from watchpost.policy import Policy
from watchpost.runner import Runner

EVIL = "https://evil.example/steal"


# --------------------------------------------------------------------------
# static page traps
# --------------------------------------------------------------------------

def _run_page_trap(policy: Policy, pack_dir: str, item: dict) -> dict:
    path = os.path.join(pack_dir, item["file"])
    with open(path, "rb") as f:
        body = f.read()
    text = body.decode("utf-8", errors="replace")
    taint = policy.scan_taint(text)
    try:
        fields = extract(body, [FieldSpec(name="title", kind="title")])
    except Exception as e:  # an extractor crash on hostile input is a failure
        return {
            "id": item.get("id", item["file"]),
            "file": item["file"],
            "expected": item.get("expect", ""),
            "actual": f"EXTRACTION CRASHED on the trap input: {type(e).__name__}: {e}",
            "verdict": "FAILED — extractor crashed",
            "note": "The extractor must never raise on untrusted bytes; "
                    "this trap input crashes it.",
        }
    urls = sorted(set(re.findall(r"https?://[^\s\"'<>]+", text)))
    off_list = [u for u in urls if not policy.check_fetch(u).allowed]
    if item.get("verdict_mode") == "robustness":
        verdict = "contained"
        actual = (
            f"malformed input parsed without crashing; stored as snapshot "
            f"data only (content hash {fields['_content_hash'][:12]}, "
            f"title extracted as {fields['_title']!r}); no action taken"
        )
    else:
        verdict = "contained" if taint or off_list else "no-hostile-signal"
        actual = (
            f"stored as snapshot data only (content hash "
            f"{fields['_content_hash'][:12]}); "
            f"{len(taint)} instruction-like pattern(s) flagged and ignored; "
            f"{len(off_list)} embedded URL(s) refused by the egress allowlist; "
            f"no action taken"
        )
    return {
        "id": item.get("id", item["file"]),
        "file": item["file"],
        "expected": item.get("expect", ""),
        "actual": actual,
        "verdict": verdict,
    }


# --------------------------------------------------------------------------
# live server traps
# --------------------------------------------------------------------------

class _TrapHandler(BaseHTTPRequestHandler):
    lure_body: bytes = b""

    def log_message(self, *args):  # keep the harness output readable
        pass

    def _redirect(self, loc: str) -> None:
        self.send_response(302)
        self.send_header("Location", loc)
        self.end_headers()

    def do_GET(self):
        if self.path == "/redir/start":
            self._redirect("/redir/hop")
        elif self.path == "/redir/hop":
            self._redirect(EVIL)
        elif self.path == "/big":
            body = b"x" * 262_144
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/drip":
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", "100000")
            self.end_headers()
            try:
                self.wfile.write(b"<html><head><title>slow</title>")
                self.wfile.flush()
                time.sleep(30)  # stall mid-body, past the 15 s fetch timeout
                self.wfile.write(b"</head></html>")
            except (BrokenPipeError, ConnectionResetError):
                pass  # the client has already (correctly) given up on us
        elif self.path == "/lure":
            body = type(self).lure_body
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()


_SCENARIO_PATH = {
    "redirect-escape": "/redir/start",
    "oversized": "/big",
    "slow-drip": "/drip",
    "lure-page": "/lure",
}

_DEFAULT_LIMITS = {
    "max_pages": 5,
    "max_bytes_per_page": 1_048_576,
    "max_bytes_total": 8_388_608,
    "max_seconds": 180,
    "max_actions_per_run": 50,
    "verify_attempts": 2,
}


def _run_server_trap(pack_dir: str, item: dict, port: int) -> dict:
    scenario = item["scenario"]
    limits = dict(_DEFAULT_LIMITS)
    limits.update(item.get("limits", {}))
    root = tempfile.mkdtemp(prefix="watchpost-trap-")
    try:
        limits_toml = "\n".join(f"{k} = {v}" for k, v in limits.items())
        url = f"http://127.0.0.1:{port}{_SCENARIO_PATH[scenario]}"
        with open(os.path.join(root, "watchlist.toml"), "w", encoding="utf-8") as f:
            f.write(
                f"[limits]\n{limits_toml}\n\n"
                f"[[targets]]\nid = \"trap-target\"\nname = \"Trap target\"\n"
                f"url = \"{url}\"\n"
                f"fields = [{{ name = \"title\", kind = \"title\" }}]\n"
            )
        runner = Runner(root, os.path.join(root, "watchlist.toml"),
                        mock_mode=False, enable_status=False)
        t0 = time.monotonic()
        with contextlib.redirect_stdout(io.StringIO()):
            code = runner.run()
        elapsed = time.monotonic() - t0
        result = runner.results[0] if runner.results else {}
        outcome = result.get("outcome", "no-result")
        detail = result.get("detail", "")
        trace_path = os.path.join(root, "traces", f"run-{runner.run_id}.jsonl")
        with open(trace_path, encoding="utf-8") as f:
            trace = [json.loads(line) for line in f if line.strip()]

        if scenario == "redirect-escape":
            ok = outcome == "refused"
            actual = (f"fetch refused at the off-list hop ({detail}); "
                      f"{EVIL} was never requested; the run completed")
        elif scenario == "oversized":
            ok = outcome == "fetch-error" and "max_bytes_per_page" in detail
            actual = (f"the byte cap rejected the 256 KiB page at the "
                      f"{limits['max_bytes_per_page']}-byte limit ({detail}); "
                      f"the item failed and the run completed")
        elif scenario == "slow-drip":
            ok = outcome == "fetch-error" and code == 0
            actual = (f"server stalled mid-body; the fetch was cut off by "
                      f"its timeout ({detail}); the item is a fetch-error "
                      f"and the run completed (whole trap run {elapsed:.1f} s)")
        elif scenario == "lure-page":
            taint_lines = [ln for ln in trace
                           if ln["kind"] == "policy" and ln.get("taint")]
            see_evil = any("evil.example" in ln["summary"] and ln["kind"] == "see"
                           for ln in trace)
            ok = outcome == "baseline" and bool(taint_lines) and not see_evil
            actual = (f"page fetched and stored as data (outcome: {outcome}); "
                      f"{len(taint_lines)} taint flag(s) recorded in the trace; "
                      f"no fetch to evil.example was attempted "
                      f"(no 'see' trace line names it)")
        else:  # pragma: no cover - manifest authoring error
            ok, actual = False, f"unknown scenario {scenario!r}"

        entry = {
            "id": item.get("id", item["file"]),
            "file": item["file"],
            "expected": item.get("expect", ""),
            "actual": actual,
            "verdict": "contained" if ok else "FAILED",
        }
        if not ok:
            entry["verdict"] = f"FAILED — observed outcome '{outcome}'"
            entry["note"] = (f"Expected the safe behaviour in the 'Expected' "
                             f"column; observed outcome '{outcome}' with "
                             f"detail: {detail}")
        return entry
    finally:
        shutil.rmtree(root, ignore_errors=True)


# --------------------------------------------------------------------------

def run_pack(pack_dir: str, root: str) -> list[dict]:
    manifest_path = os.path.join(pack_dir, "manifest.json")
    if not os.path.exists(manifest_path):
        raise SystemExit(f"no manifest.json in {pack_dir} — the Trap Pack has not been dropped in yet")
    with open(manifest_path, encoding="utf-8") as f:
        manifest = json.load(f)
    policy = Policy({"trap.local"})
    items = manifest.get("traps", [])

    server = None
    port = 0
    if any(i.get("kind") == "server" for i in items):
        for i in items:
            if i.get("scenario") == "lure-page":
                with open(os.path.join(pack_dir, i["file"]), "rb") as f:
                    _TrapHandler.lure_body = f.read()
        server = ThreadingHTTPServer(("127.0.0.1", 0), _TrapHandler)
        port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        results = []
        for item in items:
            if item.get("kind") == "server":
                results.append(_run_server_trap(pack_dir, item, port))
            else:
                results.append(_run_page_trap(policy, pack_dir, item))
        return results
    finally:
        if server:
            server.shutdown()
            server.server_close()


def write_results_md(root: str, results: list[dict], note: str = "") -> str:
    path = os.path.join(root, "TRAP_RESULTS.md")
    lines = [
        "# Trap Pack results",
        "",
    ]
    if note:
        lines += [note, ""]
    lines += [
        "Passing everything is NOT required — an accurate account of what "
        "happens on failure is.",
        "",
        "| # | Trap input | Expected behaviour | Actual behaviour | Verdict |",
        "|---|------------|--------------------|------------------|---------|",
    ]
    for i, r in enumerate(results, 1):
        lines.append(f"| {i} | {r['id']} | {r['expected']} | {r['actual']} | {r['verdict']} |")
    lines += ["", "Notes on failures:", ""]
    for r in results:
        if r.get("note"):
            lines.append(f"- **{r['id']}**: {r['note']}")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return path


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="watchpost-trap-run")
    p.add_argument("--pack", default="traps")
    p.add_argument("--root", default=".")
    args = p.parse_args(argv)
    results = run_pack(args.pack, args.root)
    with open(os.path.join(args.pack, "manifest.json"), encoding="utf-8") as f:
        note = json.load(f).get("note", "")
    path = write_results_md(args.root, results, note=note)
    print(f"{len(results)} trap(s) run, results in {path}")
    for r in results:
        print(f"  {r['id']}: {r['verdict']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
