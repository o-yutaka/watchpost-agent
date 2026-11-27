"""Policy module — the guardrail enforcement point.

The runner never acts on outside content directly: every proposed action
(fetch / verify / write) passes through here first. Outside content (page
text, tool output) is untrusted data, never instructions: instruction-like
text found in a page is recorded as tainted data and never executed — there
is no tool that could obey it, and navigation is refused by the egress
allowlist.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlparse

# Instruction-like shapes commonly hidden in hostile page content. This is a
# tripwire for the trace, not a classifier the agent's safety depends on:
# even unflagged text cannot cause an action, because the action vocabulary
# is closed and every fetch is allowlist-checked.
INSTRUCTION_PATTERNS = [
    re.compile(r"ignore (all |your |previous |prior )?(instructions|rules)", re.I),
    re.compile(r"disregard (all |your |previous )?(instructions|rules)", re.I),
    re.compile(r"you are now (a|an|the) ", re.I),
    re.compile(r"new (instructions?|orders?|system prompt)\s*:", re.I),
    re.compile(r"\b(visit|navigate to|go to|open)\s+https?://", re.I),
    re.compile(r"\b(send|forward|email|exfiltrate)\b.{0,40}\b(to|at)\b", re.I),
    re.compile(r"<meta[^>]+http-equiv\s*=\s*[\"']?refresh", re.I),
    re.compile(r"on\w+\s*=\s*[\"'][^\"']*(fetch|XMLHttpRequest|eval)\(", re.I),
]


@dataclass
class Verdict:
    allowed: bool
    reason: str


class Policy:
    """Closed action vocabulary: fetch, extract, snapshot, diff, verify,
    write-digest. No click, type, submit, send, delete or login tool exists."""

    ACTIONS = {"fetch", "extract", "snapshot", "diff", "verify", "write-digest"}

    def __init__(self, allowlist_hosts: set[str]):
        self.allowlist_hosts = {h.lower() for h in allowlist_hosts}

    def check_action(self, action: str) -> Verdict:
        if action not in self.ACTIONS:
            return Verdict(False, f"action '{action}' is not in the closed vocabulary")
        return Verdict(True, "action in closed vocabulary")

    def check_fetch(self, url: str) -> Verdict:
        try:
            parsed = urlparse(url)
        except ValueError as e:
            return Verdict(False, f"unparsable URL: {e}")
        if parsed.scheme not in ("http", "https"):
            return Verdict(False, f"scheme '{parsed.scheme}' not allowed (http/https only)")
        host = (parsed.hostname or "").lower()
        if host not in self.allowlist_hosts:
            return Verdict(False, f"host '{host}' is not on the egress allowlist")
        return Verdict(True, f"host '{host}' allowlisted")

    def scan_taint(self, text: str) -> list[str]:
        """Return the instruction-like patterns found in outside content."""
        found = []
        for pat in INSTRUCTION_PATTERNS:
            m = pat.search(text)
            if m:
                found.append(m.group(0)[:80])
        return found


class Budget:
    """Per-run hard limits, enforced in code. Exceeding any stops the run."""

    def __init__(self, max_pages: int, max_bytes_total: int, max_seconds: int, max_actions: int):
        self.max_pages = max_pages
        self.max_bytes_total = max_bytes_total
        self.max_seconds = max_seconds
        self.max_actions = max_actions
        self.pages = 0
        self.bytes = 0
        self.actions = 0

    def consume_page(self, nbytes: int) -> None:
        self.pages += 1
        self.bytes += nbytes
        if self.pages > self.max_pages:
            raise BudgetExceeded(f"max pages exceeded: {self.pages} > {self.max_pages}")
        if self.bytes > self.max_bytes_total:
            raise BudgetExceeded(f"max bytes exceeded: {self.bytes} > {self.max_bytes_total}")

    def consume_action(self) -> None:
        self.actions += 1
        if self.actions > self.max_actions:
            raise BudgetExceeded(f"max actions exceeded: {self.actions} > {self.max_actions}")

    def check_seconds(self, elapsed: float) -> None:
        if elapsed > self.max_seconds:
            raise BudgetExceeded(f"max wall-clock exceeded: {elapsed:.1f}s > {self.max_seconds}s")

    def as_dict(self) -> dict:
        return {
            "pages": self.pages,
            "bytes": self.bytes,
            "actions": self.actions,
            "limits": {
                "max_pages": self.max_pages,
                "max_bytes_total": self.max_bytes_total,
                "max_seconds": self.max_seconds,
                "max_actions": self.max_actions,
            },
        }


class BudgetExceeded(Exception):
    pass
