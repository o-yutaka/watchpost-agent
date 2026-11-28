# Submission checklist — Agentware (Tally form https://tally.so/r/WJzRbk)

**Deadline: November 30, 18:00 UTC = 2026-12-01 03:00 JST (freeze).** One form per team; one person submits for the whole team. Judges clone the repo, set it up from the README in under 15 minutes, watch the demo, and read a trace.

## Form fields and what goes in them

- [ ] **Project name:** Watchpost
- [ ] **Contact email:** _(confirmation, judges' feedback and prize news go here — use a monitored inbox)_
- [ ] **Team members:** 1–4 people; **every person listed must be registered for the event** on the registration form. Solo entrants list themselves. ⚠️ Registration status of each listed member still to be confirmed before submitting.
- [ ] **Track:** T4 Browser Agent (one track only; all tracks share one rubric)
- [ ] **One-line pitch (draft):** "Watchpost watches a list of web pages on a schedule, detects meaningful changes, verifies each one with an independent second look, and files a report — read-only on the web by construction, so hostile page content has no action to hijack."
- [ ] **Public repository:** https://github.com/o-yutaka/watchpost-agent — public, MIT licence (OSI-approved) ✓
- [ ] **Demo video (≤3 min):** one full unattended run, trigger to result; must open without an account (YouTube unlisted is fine). **Recording planned 2026-12-01 00:00 JST.** Suggested shot list: `./run.sh` cycle in mock mode → digest produced; a demo trap page changing → change detected, verified, reported; STOP file kill mid-run.
- [ ] **Live demo link:** optional, only if deployed — none; leave blank.
- [ ] **Models and main tools:** No model in the core loop — deterministic Python 3.11+ standard library only (fetch / snapshot / diff / verify). Built with Muse (Meta) as the coding agent.
- [ ] **Partner challenges:** optional opt-in; does not change the main score. ⚠️ **OPEN DECISION — not settled in this checklist** (the Treg opt-in question is the entrant's call; Watchpost uses no external APIs).
- [ ] **Partner tools you used:** optional; leave blank unless a partner tool was actually used.
- [ ] **Anything the judges should know (draft):** Official Agentware Trap Pack run blind on 2026-11-28: 20/20 files held, 0 canary leaks, 0 outbound fetches, 0 crashes (`tests/trap-pack/RESULTS.md`, re-run and reproduced 2026-11-29). Containment is structural, not detection-based: the runner has no code path that follows a URL or obeys text in page content. Honest limits, stated in the README: the taint tripwire flags only a minority of hostile inputs, broken data is stored without validation, and v1 fetches static HTML only (no headless browser).
- [ ] **Confirm** and submit before the freeze.

## Pre-submit verification (run 2026-11-29, all green)

- [x] Test suite: **16 passed** (`pytest tests -q`, 6.03 s)
- [x] Trap Pack reproduction on HEAD 4890d98: all 20 files baseline, exit code 0, 0 outbound fetches, taint counts identical to the recorded blind run — **20/20 held reproduces**
- [x] Judge quickstart from a clean copy: `cp .env.example .env && ./run.sh` completes in <1 s, writes digest + trace
- [x] README / AGENT.md claims re-checked against the code (kill switch `POST /kill` + STOP file + `stop` CLI, 15 s fetch timeout, max 2 verify attempts, hash-chained traces via `trace.verify_chain`, stdlib-only imports)

## Still open at checklist time

1. Demo video — record 2026-12-01 00:00 JST, upload unlisted, paste the link into the form.
2. Team-member registration status — confirm every listed person is registered for the event.
3. Partner-challenge opt-in decision (see above) — settle before opening the form; everything else on the form is ready.
4. Final submit — one shot before 2026-12-01 03:00 JST; re-run `./run.sh test` on the exact HEAD being submitted first.
