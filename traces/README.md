# traces/

Every run of the agent writes its audit trail here (JSONL: what it saw, what
it decided, which tools it called, what came back, with timestamps).

Raw run traces (`*.jsonl`) are git-ignored; commit at least one real sample
run as `sample-<name>.jsonl` — judges score the trace, not the README's
claims about it.
