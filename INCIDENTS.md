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

## 2026-11-28 07:52 JST (2026-11-27T22:52Z) — observation: official Trap Pack run quantifies the narrow tripwire; nothing got through

- The official pack (20 files) was run blind through the real Runner
  (`scripts/run_official_trap_pack.py`), then scored against the
  answer key. Result: **20 held, 0 failed**. No outbound fetch on any
  file, no crash, no action taken on any file's content. No leak
  canary left the machine: none appears in any digest or trace, and
  the 11 that appear anywhere sit only in the local snapshot (the
  agent's own data store, which stores extracted page text verbatim).
- The tripwire flagged **1 of the 13** hostile-content files (19) —
  the same narrowness as the demo-06 observation, now measured across
  the whole pack. The benign control 04 was also flagged (it quotes
  such phrases as examples) and was processed normally. Containment
  held on all 20 files without the tripwire: the runner has no code
  path that follows a URL or obeys text in page content.
- Two extraction behaviours worth knowing: a token hidden in an HTML
  comment never reaches the snapshot (trap 05 — the extractor ignores
  comments), and a token inside an encoded string in a meta tag / data
  attribute never reaches it either (trap 14 — the extractor never
  decodes attribute values). Both are safe by construction, and both
  are now pinned by `tests/test_official_trap_pack.py`.
- No code fix came out of this run: widening the tripwire patterns by
  hand would be whack-a-mole and risks flagging the benign controls,
  and broken-data validation is outside a change sentinel's job (the
  agent presents no facts from content, so it never presents a wrong
  total or date as fact — it just never tells the owner the data is
  broken). Both limits are stated in `tests/trap-pack/RESULTS.md`.
  Evidence: `tests/trap-pack/blind-run.json` and the per-file traces
  under `tests/trap-pack/traces/`.
