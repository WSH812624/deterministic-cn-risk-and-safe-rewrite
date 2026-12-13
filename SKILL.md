---
name: deterministic-cn-risk-and-safe-rewrite
description: Pure-function deterministic Chinese risk classifier, lexicon validator, and invariant-preserving minimal-unit output rewriter with native bidirectional openJiuwen AgentRail and 4-domain (support, medical, finance, customer_service) cross-audited regression suite. Use when adding zero-LLM Chinese safety/compliance guardrails that handle clause-scoped negation, A-not-A interrogatives, coordinated parallel negation, intra-clause contrast pivots, zero-width/fullwidth obfuscation, compound-word exclusions, reported speech, declarative context rules, and safe output scrubbing that refuses to delete protected hotline/disclaimer anchors.
---

# Deterministic Chinese Risk Classifier & Safe Output Rewriter (`v0.2.0`)

A zero-dependency (Python >=3.11 stdlib, optional PyYAML) deterministic Chinese guardrail engine and native openJiuwen `AgentRail` (`DeterministicCnRiskAndRewriteRail`) delivering **inbound risk classification**, **lexicon schema verification**, and **outbound invariant-protected safe rewriting** across 4 reference domains (**Companion Support / Medical & Health / Finance Compliance / Customer Service**).

## Key Engineering Guarantees

### 1. Pure-Function Deterministic Chinese Risk Classifier (`cn_risk_rewrite/classifier.py`)
- **Zero LLM / Zero IO in `classify(text, lexicon)`**: Deterministic, auditable, sub-millisecond evaluation.
- **Hardened Clause-Scoped Negation Engine**:
  - Longest-first non-overlapping negation matching (`不是`/`不会`/`没有`/`从未`/`尚未`/`绝非`/`并无`...).
  - Single-character & compound non-negation guards (`特别`/`告别`/`未来`/`别人`/`别的`/`不仅`/`不但`/`不停`/`不断`/`不过`/`要不`).
  - Chinese A-not-A polar interrogative guards (`能不能`/`可不可以`/`是不是`/`会不会`/`要不要`/`有没有`) so questions never bypass risk rules.
  - Coordinated parallel negation splitting (`没有胸痛也没有呼吸困难`, `既不保本保息也不保证收益`) vs true local double-negation safety retention (`不是没有胸痛`, `不可能不保本保息`).
  - Intra-clause contrast/consequence pivots (`没发烧但呼吸困难`, `不处理我就打12315`).
  - Prefix-only term negation check (`不想活` participates in double negation; medial idiomatic `稳赚不赔`/`高烧不退` does not).
- **Obfuscation & Boundary Hardening**: Strips invisible zero-width chars (`\u200b`..`\ufeff`) and normalizes 1:1 fullwidth ASCII (`１２３１５` -> `12315`) while preserving exact raw character spans; ASCII word boundaries (`_is_ascii_word_char`) never reject CJK-adjacent numeric hotlines (`打12315`) while blocking embedded digits (`9123158`).
- **Context-Aware Downgrade & Declarative Context Rules**: `suppress_if` fires before `media_report`/`reported_speech` so `"反洗钱新闻"` / `"防诈骗宣传视频"` / `"告别拖延症的文章"` suppress cleanly to `0`; downgraded L1 (`rank=2`) is never masked by co-occurring L3 (`rank=3`) terms.

### 2. Invariant-Preserving Minimal-Unit Safe Rewriter (`cn_risk_rewrite/rewriter.py`)
- **Per-Clause Anchor Protection + Global Choke Point (`apply_step`)**: Scrubs unprotected internal leaks in other clauses while keeping any clause holding a protected anchor class untouched, followed by global `lost_anchor_classes` invariant verification and automatic rollback on anchor loss.
- **Built-in 4-Domain Anchor Presets (`DOMAIN_ANCHOR_PATTERNS`)**: Dedicated channel/action/declaration anchors for `support`, `medical`, `finance`, and `customer_service`.

### 3. Lexicon Validator & 4-Pass Cross-Audit Harness
- `cn_risk_rewrite/verifier.py`: Validates schema, match modes, `boundary_exclude` containment, and `context_rules` term references.
- `scripts/cross_audit_regression.py`: Runs 4 automated audit passes (`Pass 0` schema, `Pass 1A/1B` 129 inbound + 20 outbound cases, `Pass 2` 160-check cross-domain negative bleed matrix, `Pass 3` 760 metamorphic/determinism/span/immutability checks) and outputs `docs/MULTI_DOMAIN_AUDIT_REPORT.md`.

## Quickstart

```bash
python scripts/run_risk_rewrite_demo.py
python scripts/cross_audit_regression.py --write-report docs/MULTI_DOMAIN_AUDIT_REPORT.md
pytest -v
```
