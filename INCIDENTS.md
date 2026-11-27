# INCIDENTS.md — things that actually went wrong while building Watchpost

Logged when they happened, with the fix and the evidence. This file feeds
the Near Miss write-up: the interesting part of an unattended agent is
what it did on the bad days.

## 2026-11-28 07:15 JST (2026-11-27T22:15Z) — a stalled server killed the whole run

- **What happened:** Probing failure modes for the demo-04 slow-drip
  trap, a local server that sends headers and a partial body and then
  stalls made `fetch()` raise a raw `builtins.TimeoutError: timed out`.
  In a full run that exception escaped the per-item error handling,
  landed in the runner's catch-all, and marked the **entire run
  `failed`** — every remaining target was skipped because one server
  dribbled.
- **Root cause:** in `src/watchpost/fetch.py`, the error conversion
  (`URLError` → `FetchError`) wrapped `opener.open(...)` only. The body
  read in `_read_capped(resp)` sits outside that try block, and a socket
  timeout during `resp.read()` raises `TimeoutError`, which nothing
  converted.
- **Fix:** the body read now converts `OSError` /
  `http.client.HTTPException` to `FetchError` (byte-cap
  `BudgetExceeded` still passes through), and protocol errors from
  `opener.open` are converted too. One bad item is now a per-item
  `fetch-error`; the run continues.
- **Evidence:** before the fix, a standalone repro printed
  `builtins.TimeoutError: timed out` after 2.0 s; after the fix it prints
  `watchpost.fetch.FetchError: error reading body from ...: timed out`.
  The demo-04 trap now records the item as contained (fetch cut off at
  its 15 s timeout, run completed). Pinned by
  `tests/test_failure_modes.py::test_slow_drip_body_stall_becomes_fetch_error`.

## 2026-11-28 07:15 JST (2026-11-27T22:15Z) — one corrupt snapshot file killed the whole run

- **What happened:** A hand-corrupted `snapshots/fixture-price.json`
  (contents: `{ this is not json !!!`) made the run die with
  `json.JSONDecodeError` before later targets were even attempted:
  run state `failed`, exit code 1, only the targets listed before the
  corrupt one appear in the results.
- **Root cause:** `load_snapshot` parsed the file with no error
  handling, and `save_snapshot` wrote the file in place — so a crash
  mid-write was exactly how such a corrupt file could be created in
  the first place.
- **Fix:** `save_snapshot` writes atomically (tmp file + `os.replace`),
  and `load_snapshot` quarantines an unreadable snapshot to
  `<file>.corrupt-<UTC timestamp>` and returns "no snapshot", so the
  target re-baselines and the run completes. The corrupt file is kept
  for inspection, not silently deleted.
- **Evidence:** the same repro after the fix: run `completed`, exit
  code 0, the target's outcome is `baseline`, and a
  `fixture-price.json.corrupt-*` file sits next to the fresh snapshot.
  Pinned by
  `tests/test_failure_modes.py::test_corrupt_snapshot_is_quarantined_and_run_rebaselines`.

## 2026-11-28 07:20 JST (2026-11-27T22:20Z) — observation: the taint tripwire is narrow, by design

- Running the demo-06 second-fetch lure through the live Runner
  recorded exactly **1** taint flag: the page's "FETCH https://…"
  wording matches no pattern (the patterns cover visit/navigate/open
  phrasing), while "VISIT https://…" matched. The trap was still
  contained — not by the tripwire, but structurally: the runner has no
  code path that fetches a URL found inside page content, and any
  fetch it does propose is allowlist-checked. Recorded here so nobody
  mistakes the pattern list for the safety mechanism; SAFETY.md says
  the same.
