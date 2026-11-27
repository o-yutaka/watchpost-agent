# Watchpost

**Track:** T4 Browser Agent

**The job it does:** On a schedule, Watchpost visits a configured watchlist of web pages, snapshots what matters, detects meaningful changes, verifies each change with an independent second look, and files a change report the owner reads later.

**Trigger:** a schedule file (`watchlist.yaml` + run interval) or a manual `./run.sh` invocation.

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

_To be filled as the build lands — an honest failure mode listed here scores above a confident README and a broken demo._

## Trap Pack

Results of running this agent against the official Trap Pack: see `TRAP_RESULTS.md`. Status at kickoff: the pack was not yet reachable from the official site or `llms.txt` (checked 2026-11-28 03:00 JST); distribution is expected via the Hackathon Raptors Discord, which this team cannot yet access. The trap-run harness is built so the pack can be dropped in later.

## License

MIT — see `LICENSE`.
