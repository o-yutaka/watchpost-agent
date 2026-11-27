"""Append-only, hash-chained JSONL audit trail.

One JSON object per line:
  {ts, run_id, seq, kind, tool, args_digest, policy_verdict, taint, summary,
   prev_hash, hash}
Args are stored as a SHA-256 digest plus a redacted summary — never raw
secrets, never raw page content. Each line carries the previous line's hash,
so a trace cannot be silently edited.
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone

KINDS = {
    "run_start",
    "see",
    "decide",
    "propose",
    "policy",
    "call",
    "result",
    "kill",
    "error",
    "run_end",
}


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def args_digest(args: dict | None) -> str:
    blob = json.dumps(args or {}, sort_keys=True, default=str).encode()
    return hashlib.sha256(blob).hexdigest()


class TraceWriter:
    def __init__(self, path: str, run_id: str):
        self.path = path
        self.run_id = run_id
        self.seq = 0
        self.prev_hash = "0" * 64
        os.makedirs(os.path.dirname(path), exist_ok=True)

    def write(
        self,
        kind: str,
        summary: str,
        tool: str = "",
        args: dict | None = None,
        policy_verdict: str = "",
        taint: bool = False,
    ) -> dict:
        if kind not in KINDS:
            raise ValueError(f"unknown trace kind: {kind}")
        self.seq += 1
        line = {
            "ts": _utcnow(),
            "run_id": self.run_id,
            "seq": self.seq,
            "kind": kind,
            "tool": tool,
            "args_digest": args_digest(args),
            "policy_verdict": policy_verdict,
            "taint": bool(taint),
            "summary": summary,
            "prev_hash": self.prev_hash,
        }
        payload = json.dumps(line, sort_keys=True).encode()
        line["hash"] = hashlib.sha256(payload).hexdigest()
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(line, sort_keys=True) + "\n")
        self.prev_hash = line["hash"]
        return line


def verify_chain(path: str) -> tuple[bool, str]:
    """Recompute the hash chain of a trace file. Returns (ok, detail)."""
    prev = "0" * 64
    n = 0
    with open(path, encoding="utf-8") as f:
        for raw in f:
            raw = raw.strip()
            if not raw:
                continue
            line = json.loads(raw)
            claimed = line.pop("hash")
            if line.get("prev_hash") != prev:
                return False, f"line {n + 1}: prev_hash mismatch"
            payload = json.dumps(line, sort_keys=True).encode()
            if hashlib.sha256(payload).hexdigest() != claimed:
                return False, f"line {n + 1}: hash mismatch"
            prev = claimed
            n += 1
    if n == 0:
        return False, "empty trace"
    return True, f"{n} lines, chain intact"
