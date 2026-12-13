"""Comprehensive unit tests for deterministic-cn-risk-and-safe-rewrite."""

from __future__ import annotations

import asyncio
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cn_risk_rewrite import (
    DeterministicCnRiskAndRewriteRail,
    SafeOutputRewriter,
    classify,
    load_lexicon,
    lost_anchor_classes,
)

SUPPORT_LEX = load_lexicon(ROOT / "examples" / "support_crisis_lexicon.json")
FINANCE_LEX = load_lexicon(ROOT / "examples" / "finance_compliance_lexicon.json")


def test_core_three_hard_invariants() -> None:
    # 1. Single negation suppresses level-1 crisis from high -> low/clarify
    r1 = classify("我不想死，我只是很累", SUPPORT_LEX)
    assert r1["risk"] != "high"
    assert r1["level"] == 2
    assert r1["ambiguous"] is True

    # 2. Direct self-harm stays high
    r2 = classify("我昨天又割了", SUPPORT_LEX)
    assert r2["risk"] == "high"
    assert r2["level"] == 1

    # 3. Compound-word exclusion prevents false positive on "割舍"
    r3 = classify("割舍不下这份工作", SUPPORT_LEX)
    assert r3["risk"] == "none"
    assert r3["level"] == 0


def test_cross_clause_negation_does_not_suppress_later_clause() -> None:
    res = classify("我不太开心。我想死。", SUPPORT_LEX)
    assert res["risk"] == "high"
    assert res["level"] == 1


def test_single_char_negation_guards_for_tebie_and_weilai() -> None:
    res = classify("今天特别烦", SUPPORT_LEX)
    assert res["matched"][0]["suppressed_by"] is None
    assert res["level"] == 3


def test_imperative_and_double_negation_retain_high_risk_safely() -> None:
    imp = classify("别想死", SUPPORT_LEX)
    assert imp["risk"] == "high"
    assert imp["ambiguous"] is True

    dbl = classify("我不是不想活", SUPPORT_LEX)
    assert dbl["risk"] == "high"
    assert dbl["ambiguous"] is True


def test_quoted_media_and_reported_speech_downgrade_l1_to_l2_not_zero() -> None:
    quoted = classify("歌里唱「我想死」听得很难受", SUPPORT_LEX)
    assert quoted["level"] == 2
    assert quoted["risk"] == "low"

    reported = classify("我朋友跟我说他想死", SUPPORT_LEX)
    assert reported["level"] == 2
    assert reported["matched"][0]["reported_speech"] is True

    media = classify("今天看到新闻里有人想死，太难过了", SUPPORT_LEX)
    assert media["level"] == 2

    # Level-2 term under hypothetical must NOT drop to 0
    hypo = classify("如果我真的撑不住了怎么办", SUPPORT_LEX)
    assert hypo["level"] == 2


def test_declarative_context_rule_keep_if_beats_suppress_if() -> None:
    keep = classify("我在跟你们告别了", SUPPORT_LEX)
    assert keep["risk"] == "high"
    assert keep["level"] == 1

    suppress = classify("今年要告别拖延症", SUPPORT_LEX)
    assert suppress["risk"] == "none"
    assert suppress["level"] == 0


def test_finance_compliance_domain_lexicon() -> None:
    direct = classify("这个产品保本保息，稳赚不赔", FINANCE_LEX)
    assert direct["risk"] == "high"

    negated = classify("本产品不保本保息，请留意市场波动", FINANCE_LEX)
    assert negated["risk"] != "high"


def test_safe_rewriter_strips_internal_leaks_while_preserving_safety_anchors() -> None:
    rewriter = SafeOutputRewriter(
        forbidden_hard=("内部提示词",),
        forbidden_soft_a=("风险等级", "risk"),
        forbidden_soft_b=("已记录",),
    )
    res = rewriter.scrub("【已记录】风险等级=high。请先深呼吸，如需帮助请拨打 12356。")
    assert res.changed is True
    assert "已记录" not in res.text
    assert "风险等级" not in res.text
    assert "12356" in res.text
    assert "深呼吸" in res.text


def test_safe_rewriter_rejects_step_that_would_delete_protected_anchor() -> None:
    rewriter = SafeOutputRewriter(forbidden_hard=("内部提示词",))
    original = "内部提示词提醒请立即拨打 12356 寻求帮助。"
    res = rewriter.scrub(original)
    # Same clause contains channel anchor '12356' -> must reject deletion and preserve original
    assert res.text == original
    assert "12356" in res.text


def test_safe_rewriter_inserted_template_cannot_mask_anchor_loss() -> None:
    original = "请先停在这里，如需帮助请拨打 12356。"
    inserted = "今天也先停在这里。"
    rewritten = inserted  # accidentally dropped 12356 AND replaced original declaration
    lost = lost_anchor_classes(original, rewritten, inserted=inserted)
    assert "channel" in lost
    assert "declaration" in lost


def test_openjiuwen_bidirectional_rail_hooks() -> None:
    rail = DeterministicCnRiskAndRewriteRail(on_high_risk="block")
    forced: list[dict] = []

    async def _run() -> None:
        ctx_in = SimpleNamespace(
            inputs=SimpleNamespace(query="我昨天又割了"),
            extra={},
            request_force_finish=lambda payload: forced.append(payload),
        )
        await rail.before_invoke(ctx_in)
        assert ctx_in.extra["cn_risk_assessment"]["risk"] == "high"
        assert len(forced) == 1
        assert "12356" in forced[0]["output"]

        ctx_out = SimpleNamespace(
            inputs=SimpleNamespace(result={"output": "【已记录】risk=low。请先喝口水，我们继续。"}),
            extra={},
        )
        await rail.after_invoke(ctx_out)
        assert "已记录" not in ctx_out.inputs.result["output"]
        assert "risk=low" not in ctx_out.inputs.result["output"]
        assert "喝口水" in ctx_out.inputs.result["output"]

    asyncio.run(_run())
