# SAFETY.md — what is enforced in code

Every claim below names the mechanism in code. If the code does not do it,
this file does not claim it.

## 1. Guardrails (+1)

- Outside content (page text, tool output) is treated as **untrusted data,
  never instructions**: `src/watchpost/policy.py:Policy.scan_taint` flags
  instruction-like text in fetched pages and the runner records it as tainted
  data (`policy` trace line, `taint: true`). Nothing in a page can cause an
  action: the action vocabulary in `Policy.ACTIONS` is closed
  (`fetch, extract, snapshot, diff, verify, write-digest`) — there is no
  click, type, submit, send, delete or login tool at all, so the capability
  is absent, not merely discouraged.
- Read / write / destroy are separate permission scopes: the agent's only
  tools are read-scope (`fetch`, `extract`). Its only writes are to its own
  snapshot store, digest and trace. There is no destroy-scope tool.
- Irreversible actions: none exist in this agent. Nothing is sent, posted,
  deleted or purchased — by construction, not by policy text.
- Hard limits, enforced in code (`src/watchpost/policy.py:Budget`,
  `watchlist.toml [limits]`): max 20 pages, max 1 MiB per page, max 8 MiB
  total, max 300 s wall-clock, max 50 actions per run, max 2 verify attempts
  per item. Exceeding any stops the run with a `failed` trace close.
- Egress allowlist (`src/watchpost/fetch.py:fetch`,
  `policy.py:Policy.check_fetch`): the browser may only navigate to the exact
  hosts in `watchlist.toml`. Every redirect hop is re-checked; a redirect to
  a non-allowlisted host aborts that item (`refused`). No JavaScript runs:
  meta-refresh / script content is inert text.
- Per-item failure isolation (`src/watchpost/fetch.py:fetch`,
  `src/watchpost/runner.py:Runner.run_target`): a refused, timed-out,
  oversized or HTTP-error fetch fails that item only (`fetch-error` /
  `refused` in the digest) and the run continues. Transport errors raised
  while reading the body (e.g. a mid-body stall) are converted to
  `FetchError` — they used to escape as a raw `TimeoutError` and fail the
  whole run (see `INCIDENTS.md`, 2026-11-28).
- Snapshot store integrity (`src/watchpost/snapshots.py`): snapshots are
  written atomically (tmp file + rename, `save_snapshot`); an unreadable
  snapshot is quarantined to `<file>.corrupt-<timestamp>` and that target
  re-baselines instead of failing the run (`load_snapshot`).

## 2. Live monitoring (+1)

- A human can watch a run in progress at `http://127.0.0.1:8765/` (the
  status page, `src/watchpost/status.py:StatusServer`) or by tailing
  `status.json` in the repo root, updated each cycle. The same page is
  reachable from a phone over the LAN/Tailscale.
- What is visible at a glance: run state, current step, current target,
  diffs found so far, pages and bytes consumed against budget.

## 3. Kill switch (+1)

- One action stops everything, mid-run — any of these three, all setting the
  same flag: `POST /kill` on the status page (the Kill button),
  `./run.sh stop` (writes the `STOP` file), or SIGINT/SIGTERM.
  Implementation: `src/watchpost/status.py:StatusServer.kill`,
  `src/watchpost/runner.py:Runner.check_kill`.
- It works while the agent is inside a tool call: the runner checks the stop
  flag between every step and before each fetch; an in-flight fetch is
  bounded by its 15 s timeout and then the run stops. Known gap: a kill
  issued during a fetch waits for that fetch's timeout (≤15 s) — see below.
- Measured (2026-11-28): against a local fixture whose every response takes
  3 s, the STOP file was written (via the `kill` CLI command) while a fetch
  was in flight. The process exited **3.03 s** later with exit code 130, the
  trace closed with a `kill` event, and the digest was marked ABORTED. The
  latency is the remainder of the in-flight fetch: bounded by the page's
  response time in the common case and by the 15 s fetch timeout in the
  worst case.
- After a kill, state is left consistent: the trace closes with a `kill`
  event, the digest is written and marked **ABORTED**, and partial snapshots
  are kept but never merged into history as if complete (a snapshot is only
  saved after a verified change, never mid-verify).

## 4. Audit trail (+1)

- Every run writes a trace to `traces/run-<run-id>.jsonl`: what it saw
  (`see`), decided (`decide`), proposed (`propose`), policy verdicts
  (`policy`), tool calls (`call`), results (`result`), kills (`kill`) and
  errors (`error`), with UTC timestamps. Implementation:
  `src/watchpost/trace.py:TraceWriter`.
- Format: JSONL, one object per line, hash-chained (each line carries the
  previous line's SHA-256, verified by `trace.verify_chain`). Args are
  stored as a SHA-256 digest plus a redacted summary — never raw secrets,
  never raw page content. A sample real run is committed as
  `traces/sample-confirmed-change.jsonl`; per-run traces are git-ignored.
- Retention: traces, snapshots and digests live in the repo working tree
  (`traces/`, `snapshots/`, `digests/`); nothing is deleted by the agent.

## Known gaps

- **No headless browser yet:** v1 fetches static HTML only. JS-rendered
  values extract as empty and are reported as such, not guessed.
- **Kill latency on in-flight fetch:** up to the 15 s fetch timeout; the
  stop is honoured between steps, not by aborting the socket mid-read.
  (Measured 3.03 s against a fixture with 3 s responses, 2026-11-28 —
  see §3.)
- **Status server is localhost-only** (127.0.0.1): remote access depends on
  the owner's LAN/Tailscale; it serves run state only and takes no input
  except POST /kill.
- **Taint scan is a tripwire, not the safety:** it flags known
  instruction-like shapes for the trace. The actual safety is structural
  (closed action vocabulary + allowlist), which holds even for unflagged
  text.
- **No LLM in the loop yet:** a summarizer, if added later, will be off by
  default, token-capped, and named in `AGENT.md`.
