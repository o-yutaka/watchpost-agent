"""Digest — the per-run change report (Markdown + JSON).

Written at the end of every run, including killed and baseline runs, so a
run always leaves a human-readable result. A killed run's digest is marked
ABORTED and partial snapshots are never merged into history as if complete.
"""
from __future__ import annotations

import json
import os


def write_digest(root: str, run_id: str, started_at: str, finished_at: str,
                 results: list[dict], budget: dict, state: str) -> tuple[str, str]:
    """results: [{target_id, name, url, outcome, detail, changes}]
    state: completed | aborted | baseline | failed"""
    md_path = os.path.join(root, "digests", f"digest-{run_id}.md")
    json_path = os.path.join(root, "digests", f"digest-{run_id}.json")
    os.makedirs(os.path.dirname(md_path), exist_ok=True)

    lines = [
        f"# Watchpost digest — {run_id}",
        "",
        f"State: **{state.upper()}** · started {started_at} · finished {finished_at}",
        f"Budget used: {budget['pages']} pages, {budget['bytes']} bytes, "
        f"{budget['actions']} actions",
        "",
    ]
    confirmed = [r for r in results if r["outcome"] == "confirmed-change"]
    if confirmed:
        lines.append("## Confirmed changes")
        for r in confirmed:
            lines.append(f"### {r['name']} ({r['target_id']})")
            lines.append(f"- URL: {r['url']}")
            for name, ch in r["changes"].items():
                lines.append(f"- `{name}`: `{ch['old']}` → `{ch['new']}`")
            lines.append("")
    lines.append("## All targets")
    for r in results:
        lines.append(f"- **{r['name']}** — {r['outcome']}: {r['detail']}")
    lines.append("")
    lines.append(f"Trace: `traces/run-{run_id}.jsonl`")
    md = "\n".join(lines)
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(md)
    payload = {
        "run_id": run_id,
        "state": state,
        "started_at": started_at,
        "finished_at": finished_at,
        "budget": budget,
        "results": results,
    }
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, sort_keys=True)
    return md_path, json_path
