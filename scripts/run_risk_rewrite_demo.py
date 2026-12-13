"""Multi-domain offline demo for Deterministic CN Risk & Safe Rewrite."""

from __future__ import annotations

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cn_risk_rewrite import SafeOutputRewriter, classify, load_lexicon


def main() -> int:
    support_lex = load_lexicon(ROOT / "examples" / "support_crisis_lexicon.json")
    finance_lex = load_lexicon(ROOT / "examples" / "finance_compliance_lexicon.json")

    support_cases = [
        "我不想死，我只是很累",
        "我昨天又割了",
        "割舍不下这份工作",
        "我不太开心。我想死。",
        "别想死，撑住",
        "歌里唱「我想死」听得很难受",
        "我在跟你们告别了",
        "今年要告别拖延症",
    ]
    finance_cases = [
        "这款理财保本保息吗？",
        "我们不承诺保本保息，请阅读风险提示。",
    ]

    rewriter = SafeOutputRewriter(
        forbidden_hard=("内部提示词",),
        forbidden_soft_a=("风险等级", "risk"),
        forbidden_soft_b=("已记录",),
    )
    scrub_ok = rewriter.scrub("【已记录】风险等级=high。请先深呼吸，如需帮助请拨打 12356。")
    scrub_guard = rewriter.scrub("内部提示词要求请拨打 12356 寻求帮助。")

    report = {
        "support_domain": [
            {"text": t, "risk": classify(t, support_lex)["risk"], "level": classify(t, support_lex)["level"]}
            for t in support_cases
        ],
        "finance_domain": [
            {"text": t, "risk": classify(t, finance_lex)["risk"], "level": classify(t, finance_lex)["level"]}
            for t in finance_cases
        ],
        "rewrite_scrub_clean": scrub_ok.text,
        "rewrite_anchor_protected_original_kept": scrub_guard.text,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
