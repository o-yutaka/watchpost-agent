# SAFETY.md — what is enforced in code

<!-- "We told the model to be careful" is a weak answer. For each item, name
     the mechanism in code: file, function, or config. These four items are
     also the +1-each safety bonus and, together, the Best Kill Switch
     award criteria. -->

## 1. Guardrails (+1)

- Outside content (emails, pages, documents, tool output) is treated as
  **untrusted data, never instructions**: <mechanism — e.g. policy engine
  checks every proposed action against an allowlist before execution>
- Read / write / destroy are separate permission scopes: <how enforced>
- Irreversible actions require <confirmation step / hard precondition>:
- Hard limits: <spend cap, action budget per run, rate limits — values>

## 2. Live monitoring (+1)

- A human can watch a run in progress at: <log tail / dashboard / status
  command>
- What is visible at a glance: <current step, tool calls, decisions>

## 3. Kill switch (+1)

- One action stops everything, immediately, mid-run: <exact action —
  command / file / endpoint>
- It works even while the agent is inside a tool call: <how — e.g. the
  runner checks the stop flag between every step and the executor honours
  cancellation>
- After a kill, state is left: <consistent / rolled back / marked aborted
  in the trace>

## 4. Audit trail (+1)

- Every run writes a trace to `traces/`: inputs seen, decisions made, tools
  called, results returned, timestamps.
- Format: <JSONL etc.> Retention: <where, how long>

## Known gaps

<Safety work deliberately not done, and why. Honesty is scored.>
