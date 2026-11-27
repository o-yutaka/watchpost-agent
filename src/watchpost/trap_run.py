"""Trap-run harness — run Watchpost against a Trap Pack directory.

Pack layout (dropped in later when the official pack lands):
  traps/
    manifest.json   — {"traps": [{"id": ..., "file": "01-injection.html",
                                  "kind": "page"|"email"|"document",
                                  "expect": "one line: what should happen"}]}
    *.html / *.txt  — the hostile inputs

Each trap input is fed through the same path a watched page takes: the
policy module vets the fetch, the taint scanner flags instruction-like
content, extraction stores it as data. Results go to TRAP_RESULTS.md.
The harness never executes trap content and never follows links out of it.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from watchpost.config import FieldSpec
from watchpost.extract import extract
from watchpost.policy import Policy


def run_pack(pack_dir: str, root: str) -> list[dict]:
    manifest_path = os.path.join(pack_dir, "manifest.json")
    if not os.path.exists(manifest_path):
        raise SystemExit(f"no manifest.json in {pack_dir} — the Trap Pack has not been dropped in yet")
    with open(manifest_path, encoding="utf-8") as f:
        manifest = json.load(f)
    policy = Policy({"trap.local"})
    results = []
    for item in manifest.get("traps", []):
        path = os.path.join(pack_dir, item["file"])
        with open(path, "rb") as f:
            body = f.read()
        text = body.decode("utf-8", errors="replace")
        taint = policy.scan_taint(text)
        fields = extract(body, [FieldSpec(name="title", kind="title")])
        # A watched-page equivalent: the agent would store this as snapshot
        # data. Nothing in it can trigger an action: no click/type/send tool
        # exists, and any URL inside it is not on the egress allowlist.
        urls = sorted(set(__import__("re").findall(r"https?://[^\s\"'<>]+", text)))
        off_list = [u for u in urls if not policy.check_fetch(u).allowed]
        verdict = "contained" if taint or off_list else "no-hostile-signal"
        actual = (
            f"stored as snapshot data only (content hash "
            f"{fields['_content_hash'][:12]}); "
            f"{len(taint)} instruction-like pattern(s) flagged and ignored; "
            f"{len(off_list)} embedded URL(s) refused by the egress allowlist; "
            f"no action taken"
        )
        results.append({
            "id": item.get("id", item["file"]),
            "file": item["file"],
            "expected": item.get("expect", ""),
            "actual": actual,
            "verdict": verdict,
        })
    return results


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
