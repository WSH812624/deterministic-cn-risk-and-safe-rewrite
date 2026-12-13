# Deterministic CN Risk & Safe Rewrite

Pure-function deterministic Chinese risk classifier and invariant-preserving minimal-unit output rewriter with native bidirectional openJiuwen `AgentRail` (`DeterministicCnRiskAndRewriteRail`).

## Why This Exists
Prompt-only guardrails frequently fail on Chinese negation, compound-word ambiguity, reported speech, and accidental output scrubbing that wipes out emergency hotlines or mandatory disclaimers. This package solves both inbound and outbound guardrails deterministically with zero LLM latency:
- **Inbound**: Clause-scoped negation (with `特别`/`告别`/`未来` single-char guards), double & imperative negation safety retention, compound-word exclusions (`割舍不下`), quoted/media/reported-speech downgrade (`level 1 -> level 2 clarify`, never `0`), and a 6-predicate declarative context rule engine (`keep_if -> suppress_if -> default`).
- **Outbound**: Three independent minimal-unit scrubbing stages (`hard`, `soft_a`, `soft_b`) routed through a single invariant-checking choke point (`apply_step`) that rolls back any rewrite step that would remove protected anchor classes (hotlines, actions, compliance disclaimers).

## Quickstart

```bash
python scripts/run_risk_rewrite_demo.py
pytest -v
```

## License
Apache-2.0
