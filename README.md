# Deterministic CN Risk & Safe Rewrite (`v0.2.0`)

Pure-function deterministic Chinese risk classifier, lexicon schema validator, and invariant-preserving minimal-unit output rewriter with native bidirectional openJiuwen `AgentRail` (`DeterministicCnRiskAndRewriteRail`) and a **4-domain multi-round cross-audited regression benchmark**.

## Why This Exists
Prompt-only guardrails frequently fail on Chinese negation, A-not-A questions, coordinated parallel negations, compound-word ambiguity, obfuscated digits/zero-width chars, reported speech, and accidental output scrubbing that wipes out emergency hotlines or mandatory disclaimers. This package solves both inbound and outbound guardrails deterministically with zero LLM latency:
- **Inbound Classifier (`cn_risk_rewrite/classifier.py`)**:
  - Clause-scoped negation with single-char compound guards (`特别`/`告别`/`未来`/`别人`/`不仅`/`不断`), A-not-A interrogative guards (`能不能`/`可不可以`/`是不是`/`会不会`), coordinated parallel-negation splitting (`没有胸痛也没有呼吸困难`), intra-clause contrast/consequence pivots (`没发烧但呼吸困难`, `不处理我就打12315`), and double/imperative negation safety retention.
  - Zero-width invisible character stripping and 1:1 fullwidth ASCII normalization (`１２３１５` -> `12315`) preserving exact raw character spans.
  - Compound-word & ASCII word-boundary exclusion (`割舍不下`, `9123158` vs CJK-adjacent `打12315`).
  - Quoted / media / reported-speech L1->L2 clarification downgrade (never masked by co-occurring L3 terms), plus 6-predicate declarative context rules (`keep_if -> suppress_if -> default`) evaluated before media downgrade.
  - Configurable `meta.negated_l1_level` (`2` conservative for crisis support; `0` for explicit medical negative screening, finance disclaimers, and CS non-escalation).
- **Lexicon Schema Validator (`cn_risk_rewrite/verifier.py`)**: Detects invalid levels/match modes, duplicate entries, invalid `boundary_exclude`, and dangling `context_rules` term references.
- **Outbound Safe Rewriter (`cn_risk_rewrite/rewriter.py`)**: Three independent minimal-unit stages (`hard`, `soft_a`, `soft_b`) with **per-clause anchor preservation** + global `apply_step` invariant rollback (`DOMAIN_ANCHOR_PATTERNS` for `support`, `medical`, `finance`, `customer_service`).
- **Native openJiuwen Bidirectional `AgentRail` (`cn_risk_rewrite/rail.py`)**: Supports both zero-arg `DeterministicCnRiskAndRewriteRail()` and `DeterministicCnRiskAndRewriteRail.from_domain("support" | "medical" | "finance" | "customer_service", on_high_risk="block")`.

## 4-Domain Multi-Round Cross-Audit Benchmark (`docs/MULTI_DOMAIN_AUDIT_REPORT.md`)

| Audit Pass | Scope | Result |
|---|---|---|
| **Pass 0 — Schema & Integrity** | 4 domain lexicons (`support`, `medical`, `finance`, `customer_service`) | **4/4 valid, 0 errors** |
| **Pass 1A — Inbound Regression** | 129 tagged cases across 4 domains × 23 scenario categories | **129/129 (100.0%, 0 FN, 0 FP)** |
| **Pass 1B — Outbound Safe Rewriter** | 20 anchor-preservation, partial-clause & idempotency cases | **20/20 (100.0%)** |
| **Pass 2 — Cross-Domain Negative Bleed** | 40 benign utterances × 4 domain lexicons | **0/160 false-positive bleeds** |
| **Pass 3 — Metamorphic & Determinism** | Repeat determinism, trailing punctuation, whitespace, span bounds, immutability | **760/760 checks passed** |
| **Full Pytest Suite (with real `openjiuwen`)** | Core invariants + 4-domain regression + 4-domain bidirectional `AgentRail` | **169/169 passed** |

## Quickstart

```bash
python scripts/run_risk_rewrite_demo.py
python scripts/cross_audit_regression.py --write-report docs/MULTI_DOMAIN_AUDIT_REPORT.md
pytest -v
```

## License
Apache-2.0
