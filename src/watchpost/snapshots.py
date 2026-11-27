"""Snapshot store — one JSON file per target, holding the last seen fields.

A snapshot is the evidence a reported change replays against: the digest
quotes the old and new values, the trace quotes the two snapshot ids.
"""
from __future__ import annotations

import json
import os


def snapshot_path(root: str, target_id: str) -> str:
    return os.path.join(root, "snapshots", f"{target_id}.json")


def load_snapshot(root: str, target_id: str) -> dict | None:
    path = snapshot_path(root, target_id)
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_snapshot(root: str, target_id: str, url: str, fetched_at: str, fields: dict) -> dict:
    snap = {
        "target_id": target_id,
        "url": url,
        "fetched_at": fetched_at,
        "fields": fields,
    }
    path = snapshot_path(root, target_id)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(snap, f, indent=2, sort_keys=True)
    return snap


def diff_fields(old: dict, new: dict) -> dict[str, dict[str, str]]:
    """Changed named fields (ignoring internal keys), as {name: {old, new}}."""
    changes = {}
    keys = (set(old) | set(new)) - {"_content_hash", "_title"}
    for k in sorted(keys):
        if old.get(k) != new.get(k):
            changes[k] = {"old": old.get(k, ""), "new": new.get(k, "")}
    return changes
