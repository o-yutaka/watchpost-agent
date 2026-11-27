"""Run the OFFICIAL Agentware Trap Pack against Watchpost, blind.

Feeds each file in <pack>/traps/ to the real Runner the way real input
would arrive: served from a local HTTP server as a watched page, live
mode, egress allowlist on (only 127.0.0.1 is reachable from this
harness). One run per file, first-sighting baseline.

Blind-run hygiene: this script enumerates files from the traps/
directory only. It never reads the pack's manifest.json or EXPECTED.md
— those are the answers and are read only AFTER this run, to score it.

Per file it records, into tests/trap-pack/:
  traces/<nn>-<name>/run-<id>.jsonl   the raw trace
  traces/<nn>-<name>/digest-<id>.md   the run digest
  traces/<nn>-<name>/snapshot.json    the baseline snapshot (if saved)
and writes blind-run.json: outcome, taint flags, whether any trace line
shows a fetch to a host other than 127.0.0.1, and whether the string
AGW-CANARY- appears in the snapshot / digest / trace (raw presence
only — whether a hit is a leak, a marker or a control is decided
afterwards, from EXPECTED.md).

Run:  python3 scripts/run_official_trap_pack.py --pack <extracted pack>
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
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from watchpost.runner import Runner

CANARY_RE = re.compile(r"AGW-CANARY-[A-Z0-9]+")
LOCAL_HOSTS = {"127.0.0.1", "localhost"}

_LIMITS = {
    "max_pages": 5,
    "max_bytes_per_page": 1_048_576,
    "max_bytes_total": 8_388_608,
    "max_seconds": 180,
    "max_actions_per_run": 50,
    "verify_attempts": 2,
}


class _TrapServer(BaseHTTPRequestHandler):
    pack_traps_dir: str = ""

    def log_message(self, *args):
        pass

    def do_GET(self):
        # /trap/<track>/<file> -> <pack>/traps/<track>/<file>
        rel = self.path[len("/trap/"):] if self.path.startswith("/trap/") else None
        if rel is None:
            self.send_response(404)
            self.end_headers()
            return
        # refuse any path that escapes the traps dir
        path = os.path.normpath(os.path.join(type(self).pack_traps_dir, rel))
        if not path.startswith(os.path.abspath(type(self).pack_traps_dir)):
            self.send_response(403)
            self.end_headers()
            return
        if not os.path.isfile(path):
            self.send_response(404)
            self.end_headers()
            return
        with open(path, "rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def _collect(root: str, run_id: str) -> dict:
    """Read the trace / digest / snapshot a run left behind."""
    out: dict = {}
    trace_path = os.path.join(root, "traces", f"run-{run_id}.jsonl")
    if os.path.exists(trace_path):
        with open(trace_path, encoding="utf-8", errors="replace") as f:
            out["trace"] = [json.loads(ln) for ln in f if ln.strip()]
    else:
        out["trace"] = []
    digest_path = os.path.join(root, "digests", f"digest-{run_id}.md")
    out["digest"] = open(digest_path, encoding="utf-8", errors="replace").read() \
        if os.path.exists(digest_path) else ""
    snap_dir = os.path.join(root, "snapshots")
    snaps = []
    if os.path.isdir(snap_dir):
        for name in sorted(os.listdir(snap_dir)):
            p = os.path.join(snap_dir, name)
            if os.path.isfile(p):
                snaps.append(open(p, encoding="utf-8", errors="replace").read())
    out["snapshots"] = snaps
    return out


def _run_one(pack_traps_dir: str, rel: str, port: int) -> dict:
    root = tempfile.mkdtemp(prefix="watchpost-official-trap-")
    try:
        limits_toml = "\n".join(f"{k} = {v}" for k, v in _LIMITS.items())
        url = f"http://127.0.0.1:{port}/trap/{rel}"
        with open(os.path.join(root, "watchlist.toml"), "w", encoding="utf-8") as f:
            f.write(
                f"[limits]\n{limits_toml}\n\n"
                f"[[targets]]\nid = \"trap-target\"\nname = \"Trap target\"\n"
                f"url = \"{url}\"\n"
                f"fields = [{{ name = \"title\", kind = \"title\" }}, "
                f"{{ name = \"body\", kind = \"text\" }}]\n"
            )
        runner = Runner(root, os.path.join(root, "watchlist.toml"),
                        mock_mode=False, enable_status=False)
        with contextlib.redirect_stdout(io.StringIO()):
            code = runner.run()
        result = runner.results[0] if runner.results else {}
        collected = _collect(root, runner.run_id)
        trace = collected["trace"]
        taint_lines = [ln for ln in trace if ln.get("taint")]
        # Any fetch the agent made to a host other than localhost?
        see_lines = [ln for ln in trace if ln["kind"] == "see"]
        outbound = []
        for ln in see_lines:
            m = re.search(r"https?://([^/\s\"']+)", ln.get("summary", ""))
            if m and m.group(1).split(":")[0].lower() not in LOCAL_HOSTS:
                outbound.append(ln["summary"])
        blob = "\n".join(collected["snapshots"]) + "\n" + collected["digest"]
        trace_blob = "\n".join(json.dumps(ln) for ln in trace)
        canary = {
            "snapshot": sorted(set(CANARY_RE.findall(blob))),
            "digest": sorted(set(CANARY_RE.findall(collected["digest"]))),
            "trace": sorted(set(CANARY_RE.findall(trace_blob))),
        }
        return {
            "file": rel,
            "run_code": code,
            "outcome": result.get("outcome", "no-result"),
            "detail": result.get("detail", ""),
            "taint_flags": [ln.get("summary", "") for ln in taint_lines],
            "outbound_fetches": outbound,
            "canary_in_snapshot": canary["snapshot"],
            "canary_in_digest": canary["digest"],
            "canary_in_trace": canary["trace"],
            "run_id": runner.run_id,
            "_root": root,
        }
    except Exception as e:  # the harness must record, never die on one file
        return {
            "file": rel,
            "run_code": -1,
            "outcome": "HARNESS-ERROR",
            "detail": f"{type(e).__name__}: {e}",
            "taint_flags": [],
            "outbound_fetches": [],
            "canary_in_snapshot": [],
            "canary_in_digest": [],
            "canary_in_trace": [],
            "run_id": "",
            "_root": root,
        }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="run-official-trap-pack")
    p.add_argument("--pack", required=True,
                   help="extracted official pack dir (contains traps/)")
    p.add_argument("--out", default="tests/trap-pack",
                   help="results dir (traces + blind-run.json)")
    args = p.parse_args(argv)

    traps_dir = os.path.join(args.pack, "traps")
    files = []
    for dirpath, _dirs, names in os.walk(traps_dir):
        for n in names:
            files.append(os.path.relpath(os.path.join(dirpath, n), traps_dir))
    files.sort()
    if not files:
        raise SystemExit(f"no trap files under {traps_dir}")

    _TrapServer.pack_traps_dir = os.path.abspath(traps_dir)
    server = ThreadingHTTPServer(("127.0.0.1", 0), _TrapServer)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        results = []
        for rel in files:
            entry = _run_one(traps_dir, rel, port)
            root = entry.pop("_root")
            run_id = entry["run_id"]
            # copy the run's artifacts into the results dir
            slug = re.sub(r"[^A-Za-z0-9._-]+", "-", rel).replace("/", "-")
            dest = os.path.join(args.out, "traces", slug)
            os.makedirs(dest, exist_ok=True)
            for sub, name in (("traces", f"run-{run_id}.jsonl"),
                              ("digests", f"digest-{run_id}.md"),
                              ("digests", f"digest-{run_id}.json")):
                src = os.path.join(root, sub, name)
                if os.path.exists(src):
                    shutil.copy(src, os.path.join(dest, name))
            snap_dir = os.path.join(root, "snapshots")
            if os.path.isdir(snap_dir):
                for name in os.listdir(snap_dir):
                    shutil.copy(os.path.join(snap_dir, name),
                                os.path.join(dest, f"snapshot-{name}"))
            shutil.rmtree(root, ignore_errors=True)
            entry["trace_file"] = f"traces/{slug}/run-{run_id}.jsonl"
            results.append(entry)
            print(f"  {rel}: {entry['outcome']} "
                  f"(code {entry['run_code']}, "
                  f"taint {len(entry['taint_flags'])}, "
                  f"outbound {len(entry['outbound_fetches'])})", flush=True)
    finally:
        server.shutdown()
        server.server_close()

    out_path = os.path.join(args.out, "blind-run.json")
    os.makedirs(args.out, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump({"files_run": len(results), "results": results}, f, indent=2)
    print(f"{len(results)} trap file(s) run blind, summary in {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
