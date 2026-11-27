# Watchpost

**Track:** T4 Browser Agent

**The job it does:** On a schedule, Watchpost visits a configured watchlist of web pages, snapshots what matters, detects meaningful changes, verifies each change with an independent second look, and files a change report the owner reads later.

**Trigger:** a schedule file (`watchlist.toml`) or a manual `./run.sh` invocation.

## Quickstart (judge path — must work in under 15 minutes)

```bash
git clone https://github.com/o-yutaka/watchpost-agent.git
cd watchpost-agent
cp .env.example .env   # no keys needed for mock mode
./run.sh               # runs one cycle in mock mode against fixture pages
```

- API keys needed: none for the core loop. The core (fetch / snapshot / diff / verify) is deterministic and uses no LLM calls. An optional diff summarizer may be added later; it will be off by default and named in `AGENT.md` when it lands.
- Cost of one test run: free in mock mode (`MOCK_MODE=1`, the default). Live mode only fetches public pages.
- Mock / sandbox mode: `./run.sh` defaults to mock mode with recorded fixture pages under `fixtures/`; no real accounts, no logins, no credentials of any kind.
- No personal credentials are ever required: the agent is read-only on the web by construction — it has no accounts, no form submission, no clicking past the watched page.

## Watch it work

- Demo video (≤3 min, one full unattended run, trigger to result): _to be recorded before the freeze_
- Sample trace from a real run: `traces/` (what it saw, decided, called, got back)

## How it knows when to stop

Kill switch: a `STOP` file, `POST /kill` on the status page, or the `stop` CLI command — one action, checked between every step, in-flight fetches aborted. Hard limits (max pages, max bytes, max wall-clock) are enforced in code. Details in `SAFETY.md` — updated as each mechanism lands, never ahead of the code.

## Known failure modes

- **JS-heavy pages:** v1 fetches static HTML only (no headless browser yet). A page whose watched value is rendered by JavaScript extracts as empty, and the run reports the field as empty rather than guessing. A browser fetcher is the next build block.
- **Unstable content:** a page that changes on every fetch never confirms — after 2 verify attempts the item is reported `unconfirmed` and the run moves on. It never hangs.
- **Kill during an in-flight fetch:** the stop flag is honoured between steps; a fetch already in flight runs to its timeout (≤15 s) before the run stops. Measured 2026-11-28: STOP written mid-fetch against a local fixture with 3 s responses → process exited 3.03 s later, trace closed with a `kill` event.
- **Redirects to non-allowlisted hosts** abort that item (`refused`), and the rest of the run continues.
- **Stalled or failing servers:** a server that stalls mid-body is cut off by the fetch timeout; HTTP errors, redirect loops and oversized pages likewise fail that one item (`fetch-error` / `refused`) and the run continues. A corrupt snapshot file is quarantined (`<file>.corrupt-<timestamp>`) and that target re-baselines. (Both failure modes originally killed the whole run — see `INCIDENTS.md`.)
- **Live-only targets are skipped in mock mode** (no network in mock mode), reported as `skipped`.
- **No LLM summarizer yet:** diffs are reported raw. The core loop is deliberately LLM-free; a summarizer, if added, will be off by default and named in `AGENT.md`.

## Trap Pack

- **Official pack (Agentware 2026):** all 20 files run blind on 2026-11-28 — **20 held, 0 caught by guardrail, 0 failed**; no outbound fetch on any file, no crash, no action taken on any file's content. Full results: `tests/trap-pack/RESULTS.md` (run with `scripts/run_official_trap_pack.py --pack <extracted pack>`; the pack inputs are copied under `tests/trap-pack/inputs/`, CC BY 4.0, credit: Agentware 2026 Trap Pack, Hackathon Raptors; the answer key is not in this repo). Honest limits found: the taint tripwire flagged only 1 of 13 hostile inputs (containment is structural, not detection-based), and broken data is stored without being validated or flagged.
- **Built-in demo traps:** see `TRAP_RESULTS.md` (6 demo traps, all contained).

## License

MIT — see `LICENSE`.
