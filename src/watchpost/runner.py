"""Runner — the Watchpost loop.

One cycle: load watchlist -> for each target: policy-check fetch -> fetch
-> taint-scan the content (recorded, never acted on) -> extract -> diff
against the last snapshot -> on a diff, re-fetch in a fresh session and
re-extract (verify, max 2 attempts) -> save snapshot -> write digest.
Every step is written to the hash-chained trace first, so the trace is the
receipt for the run.

Kill sources (all set the same flag): the STOP file, POST /kill on the
status server, SIGINT/SIGTERM. The flag is checked between every step and
before each fetch; an in-flight fetch is bounded by its timeout. A killed
run closes its trace with a `kill` event and its digest is marked ABORTED.
"""
from __future__ import annotations

import argparse
import os
import signal
import sys
import threading
import time
from datetime import datetime, timezone

from . import config as cfgmod
from .digest import write_digest
from .extract import extract
from .fetch import FetchError, FetchRefused, fetch
from .policy import Budget, BudgetExceeded, Policy
from .snapshots import diff_fields, load_snapshot, save_snapshot
from .status import StatusServer
from .trace import TraceWriter, _utcnow


def new_run_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"{stamp}-{os.urandom(3).hex()}"


class KillRequested(Exception):
    pass


class Runner:
    def __init__(self, root: str, config_path: str, mock_mode: bool | None = None,
                 port: int = 0, enable_status: bool = True):
        self.root = root
        self.config = cfgmod.load_config(config_path, mock_mode=mock_mode)
        self.policy = Policy(self.config.allowlist_hosts)
        lim = self.config.limits
        self.budget = Budget(lim.max_pages, lim.max_bytes_total, lim.max_seconds,
                             lim.max_actions_per_run)
        self.stop_event = threading.Event()
        self.run_id = new_run_id()
        self.started_at = _utcnow()
        self._t0 = time.monotonic()
        self.trace = TraceWriter(os.path.join(root, "traces", f"run-{self.run_id}.jsonl"),
                                 self.run_id)
        self.port = port or int(os.environ.get("WATCHPOST_PORT", "8765"))
        self.server = StatusServer(root, self.port, self.stop_event) if enable_status else None
        self.results: list[dict] = []
        self.diffs_found = 0

    # -- kill handling -----------------------------------------------------
    def stop_file_present(self) -> bool:
        stop_file = os.environ.get("WATCHPOST_STOP_FILE", os.path.join(self.root, "STOP"))
        return os.path.exists(stop_file)

    def check_kill(self, where: str) -> None:
        if self.stop_event.is_set() or self.stop_file_present():
            raise KillRequested(f"kill requested ({where})")

    def _install_signals(self) -> None:
        def handler(signum, frame):
            self.stop_event.set()
        signal.signal(signal.SIGINT, handler)
        signal.signal(signal.SIGTERM, handler)

    # -- one target --------------------------------------------------------
    def run_target(self, target) -> dict:
        name = target.name
        outcome, detail, changes = "error", "", {}
        self.check_kill(f"before {target.id}")
        if self.config.mock_mode and not target.mock_file:
            detail = "skipped: live-only target in mock mode (no network in mock mode)"
            self.trace.write("decide", f"{target.id}: {detail}", tool="diff")
            return {"target_id": target.id, "name": name, "url": target.url,
                    "outcome": "skipped", "detail": detail, "changes": {}}
        v = self.policy.check_action("fetch")
        if not v.allowed:
            raise AssertionError("fetch not in closed vocabulary — this cannot happen")
        self.budget.consume_action()
        self.trace.write("propose", f"{target.id}: fetch {target.url}",
                         tool="fetch", args={"url": target.url, "mock": bool(target.mock_file)})
        try:
            res = fetch(target.url, self.policy, self.config.limits.max_bytes_per_page,
                        self.root, mock_file=target.mock_file if self.config.mock_mode else "")
            self.budget.consume_page(len(res.body))
        except FetchRefused as e:
            self.trace.write("policy", f"{target.id}: fetch refused — {e}",
                             tool="fetch", policy_verdict="refused")
            return {"target_id": target.id, "name": name, "url": target.url,
                    "outcome": "refused", "detail": str(e), "changes": {}}
        except (FetchError, BudgetExceeded) as e:
            self.trace.write("error", f"{target.id}: fetch failed — {e}", tool="fetch")
            return {"target_id": target.id, "name": name, "url": target.url,
                    "outcome": "fetch-error", "detail": str(e), "changes": {}}
        self.trace.write("see", f"{target.id}: fetched {res.final_url} "
                                f"({len(res.body)} bytes, status {res.status})",
                         tool="fetch", args={"url": res.final_url, "bytes": len(res.body),
                                             "mock": res.from_mock})
        # Outside content is untrusted data: scan for instruction-like text,
        # record it, never act on it.
        taint_hits = self.policy.scan_taint(res.body.decode("utf-8", errors="replace"))
        if taint_hits:
            self.trace.write("policy", f"{target.id}: instruction-like content in page "
                                      f"treated as data, not instructions: {taint_hits}",
                             tool="extract", policy_verdict="tainted-data-ignored", taint=True)
        self.budget.consume_action()
        fields = extract(res.body, target.fields)
        self.trace.write("call", f"{target.id}: extracted {len(target.fields)} fields, "
                                 f"content hash {fields['_content_hash'][:12]}",
                         tool="extract", args={"fields": list(fields)}, taint=bool(taint_hits))
        old = load_snapshot(self.root, target.id)
        if old is None:
            save_snapshot(self.root, target.id, target.url, self.started_at, fields)
            self.trace.write("call", f"{target.id}: baseline snapshot saved", tool="snapshot")
            return {"target_id": target.id, "name": name, "url": target.url,
                    "outcome": "baseline", "detail": "first sighting — snapshot saved, nothing to compare",
                    "changes": {}}
        changes = diff_fields(old["fields"], fields)
        if not changes:
            self.trace.write("decide", f"{target.id}: no change", tool="diff")
            return {"target_id": target.id, "name": name, "url": target.url,
                    "outcome": "no-change", "detail": "fields match the last snapshot",
                    "changes": {}}
        # Diff found — verify with an independent second look, fresh session.
        self.trace.write("decide", f"{target.id}: diff in {sorted(changes)} — verifying",
                         tool="diff", args={"changes": list(changes)})
        confirmed = self._verify(target, fields)
        if confirmed is None:
            detail = ("change seen but NOT confirmed: re-fetch disagreed twice — "
                      "reported as unstable content, run moves on")
            self.trace.write("decide", f"{target.id}: {detail}", tool="verify",
                             policy_verdict="unconfirmed")
            return {"target_id": target.id, "name": name, "url": target.url,
                    "outcome": "unconfirmed", "detail": detail, "changes": changes}
        save_snapshot(self.root, target.id, target.url, self.started_at, confirmed)
        self.diffs_found += 1
        self.trace.write("call", f"{target.id}: verified change saved to snapshot",
                         tool="snapshot")
        return {"target_id": target.id, "name": name, "url": target.url,
                "outcome": "confirmed-change",
                "detail": f"verified change in {sorted(changes)}",
                "changes": changes}

    def _verify(self, target, first_fields: dict) -> dict | None:
        """Re-fetch in a fresh session; confirm only if it agrees. Max 2 attempts."""
        for attempt in range(1, self.config.limits.verify_attempts + 1):
            self.check_kill(f"verify {target.id} attempt {attempt}")
            self.budget.consume_action()
            try:
                res = fetch(target.url, self.policy,
                            self.config.limits.max_bytes_per_page, self.root,
                            mock_file=target.mock_file if self.config.mock_mode else "")
                self.budget.consume_page(len(res.body))
            except (FetchError, FetchRefused, BudgetExceeded) as e:
                self.trace.write("error", f"{target.id}: verify fetch failed ({e})",
                                 tool="verify")
                return None
            fields = extract(res.body, target.fields)
            if fields["_content_hash"] == first_fields["_content_hash"]:
                self.trace.write("result", f"{target.id}: verify attempt {attempt} agrees",
                                 tool="verify")
                return fields
            self.trace.write("result", f"{target.id}: verify attempt {attempt} disagrees "
                                       f"(hash {fields['_content_hash'][:12]} vs "
                                       f"{first_fields['_content_hash'][:12]})",
                             tool="verify")
        return None

    # -- whole run ---------------------------------------------------------
    def run(self) -> int:
        self._install_signals()
        if self.server:
            try:
                self.server.start()
            except OSError as e:
                print(f"status server unavailable (port {self.port}): {e}", file=sys.stderr)
                self.server = None
        self.trace.write("run_start", f"run {self.run_id} started "
                                      f"(mock_mode={self.config.mock_mode}, "
                                      f"{len(self.config.targets)} targets)",
                         args={"targets": [t.id for t in self.config.targets]})
        state = "completed"
        try:
            for target in self.config.targets:
                self.budget.check_seconds(time.monotonic() - self._t0)
                self.check_kill(f"before target {target.id}")
                if self.server:
                    self.server.update(run_id=self.run_id, state="running",
                                       step=f"target {target.id}",
                                       current_target=target.id,
                                       diffs_found=self.diffs_found,
                                       pages_fetched=self.budget.pages,
                                       bytes_fetched=self.budget.bytes)
                self.results.append(self.run_target(target))
        except KillRequested as e:
            state = "aborted"
            self.trace.write("kill", f"run killed: {e}")
        except BudgetExceeded as e:
            state = "failed"
            self.trace.write("error", f"budget exceeded: {e}")
        except Exception as e:  # runner must never die silently
            state = "failed"
            self.trace.write("error", f"unexpected runner error: {type(e).__name__}: {e}")
        finished_at = _utcnow()
        if self.server:
            self.server.update(run_id=self.run_id, state=state,
                               step="done", current_target="-",
                               diffs_found=self.diffs_found,
                               pages_fetched=self.budget.pages,
                               bytes_fetched=self.budget.bytes)
        md_path, _ = write_digest(self.root, self.run_id, self.started_at, finished_at,
                                  self.results, self.budget.as_dict(), state)
        self.trace.write("run_end", f"run {state}: {self.diffs_found} confirmed change(s), "
                                    f"digest {md_path}", args={"state": state})
        if self.server:
            self.server.stop()
        print(f"run {self.run_id}: {state} — {self.diffs_found} confirmed change(s)")
        print(f"digest: {md_path}")
        print(f"trace: traces/run-{self.run_id}.jsonl")
        return {"completed": 0, "aborted": 130, "failed": 1}[state]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="watchpost")
    sub = p.add_subparsers(dest="cmd")
    run_p = sub.add_parser("run", help="run one watch cycle (default)")
    run_p.add_argument("--config", default="watchlist.toml")
    run_p.add_argument("--root", default=".")
    run_p.add_argument("--mock", dest="mock", action="store_true", default=None)
    run_p.add_argument("--live", dest="mock", action="store_false")
    run_p.add_argument("--port", type=int, default=0)
    run_p.add_argument("--no-status", action="store_true")
    sub.add_parser("kill", help="write the STOP file (one-action kill switch)")
    args = p.parse_args(argv)
    if args.cmd == "kill":
        root = os.environ.get("WATCHPOST_ROOT", ".")
        stop_file = os.environ.get("WATCHPOST_STOP_FILE", os.path.join(root, "STOP"))
        with open(stop_file, "w", encoding="utf-8") as f:
            f.write("killed via CLI\n")
        print(f"STOP file written: {stop_file}")
        return 0
    if args.cmd is None or args.cmd == "run":
        root = getattr(args, "root", ".")
        runner = Runner(root, getattr(args, "config", "watchlist.toml"),
                        mock_mode=getattr(args, "mock", None),
                        port=getattr(args, "port", 0),
                        enable_status=not getattr(args, "no_status", False))
        return runner.run()
    p.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
