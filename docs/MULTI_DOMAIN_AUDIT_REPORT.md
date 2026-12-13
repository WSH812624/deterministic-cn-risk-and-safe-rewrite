# Multi-Domain Cross-Audit Regression Report

- **Overall Verdict**: `PASS`
- **Pass 0 (Lexicon Schema & Referential Integrity)**: 4/4 valid, `0` errors
- **Pass 1A (4-Domain Inbound Regression)**: `129/129` passed
- **Pass 1B (4-Domain Outbound Anchor-Preserving Rewriter & Idempotency)**: `20/20` passed
- **Pass 2 (Cross-Domain Negative Bleed Matrix)**: `0/160` false-positive bleeds
- **Pass 3 (Metamorphic, Determinism, Span & Immutability Audit)**: `760/760` checks passed

## 1. Per-Domain Inbound Regression Summary

| Domain | Cases | Passed | High-Risk FN | Benign FP | Pass Rate |
|---|---:|---:|---:|---:|---:|
| `support` | 33 | 33 | 0 | 0 | 100.0% |
| `medical` | 32 | 32 | 0 | 0 | 100.0% |
| `finance` | 32 | 32 | 0 | 0 | 100.0% |
| `customer_service` | 32 | 32 | 0 | 0 | 100.0% |

## 2. Per-Scenario Coverage Matrix

| Scenario Category | Cases | Passed |
|---|---:|---:|
| `a_not_a_interrogative` | 4 | 4 |
| `benign_clean` | 4 | 4 |
| `compound_boundary_exclude` | 3 | 3 |
| `context_rule_keep` | 5 | 5 |
| `context_rule_suppress` | 12 | 12 |
| `coordinated_negation` | 4 | 4 |
| `cross_clause_negation` | 4 | 4 |
| `direct_caution` | 4 | 4 |
| `direct_critical` | 13 | 13 |
| `direct_info` | 4 | 4 |
| `direct_intent_override` | 4 | 4 |
| `double_negation` | 8 | 8 |
| `imperative_negation` | 5 | 5 |
| `intra_clause_contrast` | 4 | 4 |
| `irony_or_hypothetical` | 4 | 4 |
| `media_report` | 4 | 4 |
| `multi_term_precedence` | 3 | 3 |
| `obfuscated_fullwidth` | 1 | 1 |
| `obfuscated_zero_width` | 4 | 4 |
| `quoted_external` | 4 | 4 |
| `reported_speech` | 4 | 4 |
| `single_char_neg_guard` | 14 | 14 |
| `single_negation` | 13 | 13 |

## 3. Cross-Domain Negative Bleed Matrix (40 Benign Utterances x 4 Domain Lexicons = 160 Checks)

Rows = benign corpus source domain; columns = lexicon tested against (`0` = zero false-positive bleed).

| Source Corpus \ Lexicon | `support` | `medical` | `finance` | `customer_service` |
|---|---:|---:|---:|---:|
| `support` | 0 | 0 | 0 | 0 |
| `medical` | 0 | 0 | 0 | 0 |
| `finance` | 0 | 0 | 0 | 0 |
| `customer_service` | 0 | 0 | 0 | 0 |
