---
name: deterministic-cn-risk-and-safe-rewrite
description: Pure-function deterministic Chinese risk classifier and invariant-preserving minimal-unit output rewriter with native bidirectional openJiuwen AgentRail. Use when adding zero-LLM Chinese safety/compliance guardrails that handle clause-scoped negation, imperative/double negation, compound-word exclusions, reported speech, quoted external text, declarative context rules, and safe output scrubbing that refuses to delete protected hotline/disclaimer anchors.
---

# Deterministic Chinese Risk Classifier & Safe Output Rewriter

A zero-dependency (Python >=3.11 stdlib, optional PyYAML) deterministic Chinese guardrail engine and native openJiuwen `AgentRail` (`DeterministicCnRiskAndRewriteRail`) delivering **inbound risk classification** and **outbound invariant-protected safe rewriting**.

## Key Engineering Guarantees

### 1. Pure-Function Deterministic Chinese Risk Classifier (`cn_risk_rewrite/classifier.py`)
- **Zero LLM / Zero IO in `classify(text, lexicon)`**: Deterministic, auditable, sub-millisecond evaluation.
- **Clause-Scoped Negation Engine**: Longest-first non-overlapping negation matching with single-character false-positive guards (`特别`/`区别`/`告别`/`未来`), single-negation suppression (`"我不想死，我只是很累"` -> suppressed from `high`), double-negation safety retention + `ambiguous=True`, and imperative-negation retention (`"别想死"` -> kept `high` + `ambiguous=True`).
- **Compound-Word & Boundary Protection**: ASCII lookaround and Chinese `boundary_exclude` prevent substring false positives (`"割"` never hits `"割舍不下"` or `"分割"`).
- **Context-Aware Downgrade (Level 1 -> Level 2 Clarify, Never Level 0)**: Distinguishes third-person reported speech, quoted lyrics/lines, media reports, and irony/hypotheticals while preserving direct first-person intent.
- **Declarative Context Rules (`keep_if -> suppress_if -> default`)**: Supports 6 domain-agnostic window predicates (`prev_window_any`, `prev_last_any`, `next_prefix_any`, `next_window_any`, `clause_any`, `prev_window_all`) loaded from JSON/YAML lexicons.

### 2. Invariant-Preserving Minimal-Unit Safe Rewriter (`cn_risk_rewrite/rewriter.py`)
- **Single Choke Point (`apply_step`)**: Every rewrite step runs through exception isolation + invariant verification (`safe_rewrite`), stripping newly inserted template text before verifying anchors.
- **Protect Safety Anchors First**: If any rewrite step would delete a protected anchor class (hotlines/channels, grounding actions, or compliance/stop declarations), the step is **rejected and rolled back to the original text** with a structured `rewrite_rejected` event.
- **3 Independent Stages**: `step_hard` (clause-level forbidden jargon removal), `step_soft_a` (structured field/enum leak removal), and `step_soft_b` (bracketed broadcast notice removal).

## Quickstart

```bash
python scripts/run_risk_rewrite_demo.py
pytest -v
```
