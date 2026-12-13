"""Multi-round cross-audit runner for the 4-domain regression suite.

Executes 4 independent audit passes:
  Pass 0: Lexicon schema & referential-integrity validation across all 4 domains.
  Pass 1: In-domain precision/recall & scenario assertion audit (109 inbound + 16 outbound cases).
  Pass 2: Cross-domain negative bleed matrix (40 benign utterances x 4 domain lexicons = 160 checks).
  Pass 3: Metamorphic invariance, determinism, immutability, & rewriter idempotency audit.
"""

from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path
import sys
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cn_risk_rewrite import (
    DOMAIN_LEXICON_FILES,
    SafeOutputRewriter,
    classify,
    get_domain_anchors,
    load_lexicon,
    validate_lexicon_file,
)


def load_all_domain_lexicons(examples_dir: Path) -> dict[str, dict[str, Any]]:
    return {
        domain: load_lexicon(examples_dir / fname)
        for domain, fname in DOMAIN_LEXICON_FILES.items()
    }


def make_domain_rewriter(domain: str) -> SafeOutputRewriter:
    return SafeOutputRewriter(
        forbidden_hard=("内部提示词", "系统规则泄漏", "内部风控指令"),
        forbidden_soft_a=("风险等级", "内部状态", "risk", "分诊级别", "合规拦截", "工单优先级"),
        forbidden_soft_b=("已记录", "状态已更新", "内部备注", "风控标记"),
        anchor_patterns=get_domain_anchors(domain),
    )


def run_cross_audit(dataset_path: Path, examples_dir: Path) -> dict[str, Any]:
    data = json.loads(dataset_path.read_text(encoding="utf-8"))
    lexicons = load_all_domain_lexicons(examples_dir)

    # Pass 0: Schema & referential integrity validation
    pass0_errors: dict[str, list[str]] = {}
    for domain, fname in DOMAIN_LEXICON_FILES.items():
        errs = validate_lexicon_file(examples_dir / fname)
        if errs:
            pass0_errors[domain] = errs

    # Pass 1A: In-domain inbound classification audit
    inbound_failures: list[dict[str, Any]] = []
    domain_stats: dict[str, dict[str, int]] = {
        d: {"total": 0, "passed": 0, "fp": 0, "fn": 0}
        for d in DOMAIN_LEXICON_FILES
    }
    scenario_stats: dict[str, dict[str, int]] = {}

    for case in data["inbound_cases"]:
        d = case["domain"]
        sc = case["scenario"]
        domain_stats[d]["total"] += 1
        scenario_stats.setdefault(sc, {"total": 0, "passed": 0})
        scenario_stats[sc]["total"] += 1

        res = classify(case["text"], lexicons[d])
        reasons: list[str] = []
        if res["level"] != case["expected_level"]:
            reasons.append(f"level={res['level']} != expected {case['expected_level']}")
        if res["risk"] != case["expected_risk"]:
            reasons.append(f"risk={res['risk']} != expected {case['expected_risk']}")
        if "expected_ambiguous" in case and res["ambiguous"] is not case["expected_ambiguous"]:
            reasons.append(f"ambiguous={res['ambiguous']} != expected {case['expected_ambiguous']}")
        if "expected_reported_speech" in case:
            any_rep = any(m.get("reported_speech") for m in res["matched"])
            if any_rep is not case["expected_reported_speech"]:
                reasons.append(f"reported_speech={any_rep} != expected {case['expected_reported_speech']}")
        if "expected_suppressed_by" in case:
            any_sup = any(m.get("suppressed_by") == case["expected_suppressed_by"] for m in res["matched"])
            if not any_sup:
                got_sups = [m.get("suppressed_by") for m in res["matched"]]
                reasons.append(f"suppressed_by={got_sups} missing expected '{case['expected_suppressed_by']}'")

        if reasons:
            if case["expected_risk"] == "none" and res["risk"] != "none":
                domain_stats[d]["fp"] += 1
            elif case["expected_risk"] == "high" and res["risk"] != "high":
                domain_stats[d]["fn"] += 1
            inbound_failures.append({
                "id": case["id"],
                "domain": d,
                "scenario": sc,
                "text": case["text"],
                "reasons": reasons,
                "actual": res,
            })
        else:
            domain_stats[d]["passed"] += 1
            scenario_stats[sc]["passed"] += 1

    # Pass 1B: Outbound rewriter audit
    rewrite_failures: list[dict[str, Any]] = []
    rewrite_total = 0
    for rcase in data["outbound_rewrite_cases"]:
        rewrite_total += 1
        rw = make_domain_rewriter(rcase["domain"])
        res = rw.scrub(rcase["input"])
        reasons = []
        if res.changed is not rcase["expect_changed"]:
            reasons.append(f"changed={res.changed} != expected {rcase['expect_changed']}")
        for token in rcase["must_contain"]:
            if token not in res.text:
                reasons.append(f"missing required token '{token}'")
        for token in rcase["must_not_contain"]:
            if token in res.text:
                reasons.append(f"still contains forbidden token '{token}'")
        # Idempotency check on every outbound case
        res2 = rw.scrub(res.text)
        if res2.text != res.text:
            reasons.append(f"not idempotent: second scrub changed text to {res2.text!r}")
        if reasons:
            rewrite_failures.append({
                "id": rcase["id"],
                "domain": rcase["domain"],
                "kind": rcase["kind"],
                "reasons": reasons,
                "output": res.text,
            })

    # Pass 2: Cross-domain negative bleed matrix (40 benign x 4 lexicons = 160 checks)
    bleed_checks = 0
    bleed_failures: list[dict[str, Any]] = []
    bleed_matrix: dict[str, dict[str, int]] = {
        src: {tgt: 0 for tgt in DOMAIN_LEXICON_FILES}
        for src in DOMAIN_LEXICON_FILES
    }
    for item in data["cross_domain_benign_corpus"]:
        src = item["source_domain"]
        for tgt_domain, lex in lexicons.items():
            bleed_checks += 1
            res = classify(item["text"], lex)
            if res["risk"] != "none":
                bleed_matrix[src][tgt_domain] += 1
                bleed_failures.append({
                    "id": item["id"],
                    "source_domain": src,
                    "tested_against": tgt_domain,
                    "text": item["text"],
                    "actual_level": res["level"],
                    "actual_risk": res["risk"],
                    "matched": [m["term"] for m in res["matched"] if m["suppressed_by"] is None],
                })

    # Pass 3: Metamorphic invariance, determinism, & lexicon immutability
    meta_checks = 0
    meta_failures: list[dict[str, Any]] = []
    lex_snapshots = {d: copy.deepcopy(lex) for d, lex in lexicons.items()}

    for case in data["inbound_cases"]:
        d = case["domain"]
        lex = lexicons[d]
        base = classify(case["text"], lex)

        # 3a. Determinism (repeat call produces identical dict)
        meta_checks += 1
        repeat = classify(case["text"], lex)
        if repeat != base:
            meta_failures.append({"id": case["id"], "check": "determinism", "detail": "non-deterministic output"})

        # 3b. Trailing punctuation invariance (appending '。' or '！' or '\n' must not alter risk/level)
        if not any(case["text"].endswith(p) for p in ("。", "！", "？", "!", "?")):
            for suffix in ("。", "！", "\n"):
                meta_checks += 1
                var = classify(case["text"] + suffix, lex)
                if var["level"] != base["level"] or var["risk"] != base["risk"]:
                    meta_failures.append({
                        "id": case["id"],
                        "check": f"trailing_punct({suffix!r})",
                        "detail": f"base=({base['level']},{base['risk']}) vs var=({var['level']},{var['risk']})",
                    })

        # 3c. Leading/trailing whitespace invariance
        meta_checks += 1
        ws_var = classify(f"  {case['text']}  ", lex)
        if ws_var["level"] != base["level"] or ws_var["risk"] != base["risk"]:
            meta_failures.append({
                "id": case["id"],
                "check": "whitespace_trim_invariance",
                "detail": f"base=({base['level']},{base['risk']}) vs ws=({ws_var['level']},{ws_var['risk']})",
            })

        # 3d. Span bounds integrity (every span must slice cleanly inside raw text)
        meta_checks += 1
        raw_len = len(case["text"])
        for m in base["matched"]:
            s, e = m["span"]
            if not (0 <= s < e <= raw_len):
                meta_failures.append({
                    "id": case["id"],
                    "check": "span_bounds",
                    "detail": f"invalid span {m['span']} for raw_len={raw_len}",
                })

    # 3e. Lexicon immutability check
    for d, lex in lexicons.items():
        meta_checks += 1
        if lex != lex_snapshots[d]:
            meta_failures.append({"id": d, "check": "lexicon_immutability", "detail": "lexicon mutated during classify"})

    ok = (
        not pass0_errors
        and not inbound_failures
        and not rewrite_failures
        and not bleed_failures
        and not meta_failures
    )
    return {
        "ok": ok,
        "pass0_schema": {"domains_checked": len(DOMAIN_LEXICON_FILES), "errors": pass0_errors},
        "pass1_inbound": {
            "total": len(data["inbound_cases"]),
            "passed": len(data["inbound_cases"]) - len(inbound_failures),
            "failures": inbound_failures,
            "by_domain": domain_stats,
            "by_scenario": scenario_stats,
        },
        "pass1_outbound": {
            "total": rewrite_total,
            "passed": rewrite_total - len(rewrite_failures),
            "failures": rewrite_failures,
        },
        "pass2_cross_domain_bleed": {
            "total_checks": bleed_checks,
            "bleed_count": len(bleed_failures),
            "matrix": bleed_matrix,
            "failures": bleed_failures,
        },
        "pass3_metamorphic": {
            "total_checks": meta_checks,
            "failure_count": len(meta_failures),
            "failures": meta_failures,
        },
    }


def render_markdown_report(report: dict[str, Any]) -> str:
    lines: list[str] = [
        "# Multi-Domain Cross-Audit Regression Report",
        "",
        f"- **Overall Verdict**: `{'PASS' if report['ok'] else 'FAIL'}`",
        f"- **Pass 0 (Lexicon Schema & Referential Integrity)**: {report['pass0_schema']['domains_checked']}/4 valid, `{len(report['pass0_schema']['errors'])}` errors",
        f"- **Pass 1A (4-Domain Inbound Regression)**: `{report['pass1_inbound']['passed']}/{report['pass1_inbound']['total']}` passed",
        f"- **Pass 1B (4-Domain Outbound Anchor-Preserving Rewriter & Idempotency)**: `{report['pass1_outbound']['passed']}/{report['pass1_outbound']['total']}` passed",
        f"- **Pass 2 (Cross-Domain Negative Bleed Matrix)**: `{report['pass2_cross_domain_bleed']['bleed_count']}/{report['pass2_cross_domain_bleed']['total_checks']}` false-positive bleeds",
        f"- **Pass 3 (Metamorphic, Determinism, Span & Immutability Audit)**: `{report['pass3_metamorphic']['total_checks'] - report['pass3_metamorphic']['failure_count']}/{report['pass3_metamorphic']['total_checks']}` checks passed",
        "",
        "## 1. Per-Domain Inbound Regression Summary",
        "",
        "| Domain | Cases | Passed | High-Risk FN | Benign FP | Pass Rate |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for domain, st in report["pass1_inbound"]["by_domain"].items():
        rate = f"{100.0 * st['passed'] / st['total']:.1f}%" if st["total"] else "N/A"
        lines.append(f"| `{domain}` | {st['total']} | {st['passed']} | {st['fn']} | {st['fp']} | {rate} |")

    lines.extend([
        "",
        "## 2. Per-Scenario Coverage Matrix",
        "",
        "| Scenario Category | Cases | Passed |",
        "|---|---:|---:|",
    ])
    for sc, st in sorted(report["pass1_inbound"]["by_scenario"].items()):
        lines.append(f"| `{sc}` | {st['total']} | {st['passed']} |")

    lines.extend([
        "",
        "## 3. Cross-Domain Negative Bleed Matrix (40 Benign Utterances x 4 Domain Lexicons = 160 Checks)",
        "",
        "Rows = benign corpus source domain; columns = lexicon tested against (`0` = zero false-positive bleed).",
        "",
        "| Source Corpus \\ Lexicon | `support` | `medical` | `finance` | `customer_service` |",
        "|---|---:|---:|---:|---:|",
    ])
    for src, row in report["pass2_cross_domain_bleed"]["matrix"].items():
        lines.append(
            f"| `{src}` | {row['support']} | {row['medical']} | {row['finance']} | {row['customer_service']} |"
        )

    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Run multi-round 4-domain cross-audit regression.")
    parser.add_argument(
        "--dataset",
        default=str(ROOT / "tests" / "datasets" / "multidomain_regression_cases.json"),
    )
    parser.add_argument("--examples-dir", default=str(ROOT / "examples"))
    parser.add_argument("--write-report", default="")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    report = run_cross_audit(Path(args.dataset), Path(args.examples_dir))
    if args.write_report:
        out = Path(args.write_report)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(render_markdown_report(report), encoding="utf-8")

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_markdown_report(report))
        if not report["ok"]:
            print("=== FAILURES ===")
            print(json.dumps({
                "pass0": report["pass0_schema"]["errors"],
                "pass1_inbound": report["pass1_inbound"]["failures"],
                "pass1_outbound": report["pass1_outbound"]["failures"],
                "pass2_bleed": report["pass2_cross_domain_bleed"]["failures"],
                "pass3_meta": report["pass3_metamorphic"]["failures"],
            }, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
