# AGENT.md — what this agent is made of

- **Model(s):** None in the core loop. Fetch, snapshot, diff and verify are deterministic code (no LLM on the correctness path). An optional diff summarizer may be added later; if so it will be named here with its provider, model and per-run token cap.
- **Framework / loop:** Hand-rolled Python loop (`src/watchpost/`): runner owns execution; a separate policy module disposes every proposed action before it runs.
- **Tools it can call:** `fetch` (read-only HTTP GET to an allowlisted host), `extract` (per-target selectors over fetched content), `snapshot` (write content hash + fields to the snapshot store), `diff` (compare against the last snapshot), `verify` (re-fetch in a fresh session and re-extract), `write-digest` (append the Markdown + JSON report). All read scope. There is no click, type, submit, send, delete or login tool — the capability is absent, not merely discouraged.
- **Trigger(s):** schedule file (interval in `watchlist.yaml`) or manual `./run.sh`.
- **State:** `snapshots/` (per-target field snapshots), `digests/` (per-run reports), `traces/` (append-only JSONL audit trail, hash-chained), `status.json` (live-monitoring surface, updated each cycle).
- **What a judge needs to run it:** Python 3.11+ and the standard library only for mock mode. No keys, no accounts, no paid services. Cost of one test run: free.
- **Built with:** Muse (Meta) as the coding agent, working from a plan written before kickoff.
