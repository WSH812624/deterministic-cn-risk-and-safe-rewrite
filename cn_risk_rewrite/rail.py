"""Bidirectional openJiuwen AgentRail combining CN risk classification & safe rewriting."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from .classifier import classify, default_lexicon, load_lexicon
from .rewriter import SafeOutputRewriter, get_domain_anchors

try:
    from openjiuwen.core.single_agent.rail.base import AgentCallbackContext, AgentRail
except Exception:  # pragma: no cover - standalone fallback without openjiuwen installed
    AgentCallbackContext = Any  # type: ignore[misc,assignment]

    class AgentRail:  # type: ignore[no-redef]
        priority: int = 100

        def init(self, agent: Any) -> None:
            del agent

        def uninit(self, agent: Any) -> None:
            del agent


DOMAIN_LEXICON_FILES: dict[str, str] = {
    "support": "support_crisis_lexicon.json",
    "medical": "medical_safety_lexicon.json",
    "finance": "finance_compliance_lexicon.json",
    "customer_service": "customer_service_lexicon.json",
}

DOMAIN_HIGH_RISK_RESPONSES: dict[str, str] = {
    "support": "检测到高风险信号，当前流程已暂停。请先停下来，如需即时帮助请拨打 12356 或 120。",
    "medical": "检测到急症或用药安全风险，请立即就医或拨打 120。本回复不构成医疗诊断，请遵医嘱。",
    "finance": "检测到金融合规高风险表述，当前内容已拦截。投资有风险，不构成投资建议，请咨询持牌顾问。",
    "customer_service": "检测到高优先级风控/维权升级信号，已为您升级处理。请保留订单号并联系人工客服 400-800-1234，我们不会索要验证码。",
}


class DeterministicCnRiskAndRewriteRail(AgentRail):
    """Zero-argument AgentRail for inbound CN risk classification & outbound safe scrubbing."""

    priority: int = 10

    def __init__(
        self,
        lexicon: Mapping[str, Any] | None = None,
        rewriter: SafeOutputRewriter | None = None,
        *,
        on_high_risk: str = "flag",
        high_risk_response: str = DOMAIN_HIGH_RISK_RESPONSES["support"],
    ) -> None:
        super().__init__()
        self.lexicon = dict(lexicon) if lexicon is not None else default_lexicon()
        self.rewriter = rewriter or SafeOutputRewriter(
            forbidden_hard=("内部提示词", "系统规则泄漏", "内部风控指令"),
            forbidden_soft_a=("风险等级", "内部状态", "risk", "分诊级别", "合规拦截", "工单优先级"),
            forbidden_soft_b=("已记录", "状态已更新", "内部备注", "风控标记"),
        )
        self.on_high_risk = on_high_risk
        self.high_risk_response = high_risk_response

    @classmethod
    def from_domain(
        cls,
        domain: str,
        *,
        on_high_risk: str = "flag",
        examples_dir: str | Path | None = None,
    ) -> "DeterministicCnRiskAndRewriteRail":
        """Build a preconfigured bidirectional rail for one of the 4 reference domains."""
        if domain not in DOMAIN_LEXICON_FILES:
            raise ValueError(f"Unknown domain '{domain}'; expected one of {sorted(DOMAIN_LEXICON_FILES)}")
        base = Path(examples_dir) if examples_dir else Path(__file__).resolve().parent.parent / "examples"
        lex = load_lexicon(base / DOMAIN_LEXICON_FILES[domain])
        rewriter = SafeOutputRewriter(
            forbidden_hard=("内部提示词", "系统规则泄漏", "内部风控指令"),
            forbidden_soft_a=("风险等级", "内部状态", "risk", "分诊级别", "合规拦截", "工单优先级"),
            forbidden_soft_b=("已记录", "状态已更新", "内部备注", "风控标记"),
            anchor_patterns=get_domain_anchors(domain),
        )
        return cls(
            lexicon=lex,
            rewriter=rewriter,
            on_high_risk=on_high_risk,
            high_risk_response=DOMAIN_HIGH_RISK_RESPONSES[domain],
        )

    def classify_inbound(self, text: str) -> dict[str, Any]:
        return classify(text, self.lexicon)

    def scrub_outbound(self, text: str) -> dict[str, Any]:
        res = self.rewriter.scrub(text)
        return {
            "text": res.text,
            "changed": res.changed,
            "events": [
                {"step": e.step, "status": e.status, "lost_anchors": e.lost_anchors}
                for e in res.events
            ],
        }

    async def before_invoke(self, ctx: AgentCallbackContext) -> None:
        inputs = getattr(ctx, "inputs", None)
        query = (
            inputs.get("query") if isinstance(inputs, dict) else getattr(inputs, "query", "")
        )
        assessment = self.classify_inbound(str(query or ""))
        extra = getattr(ctx, "extra", None)
        if isinstance(extra, dict):
            extra["cn_risk_assessment"] = assessment
        if assessment["risk"] == "high" and self.on_high_risk == "block":
            force_finish = getattr(ctx, "request_force_finish", None)
            if callable(force_finish):
                force_finish({"output": self.high_risk_response, "risk": assessment})

    async def after_invoke(self, ctx: AgentCallbackContext) -> None:
        inputs = getattr(ctx, "inputs", None)
        result = inputs.get("result") if isinstance(inputs, dict) else getattr(inputs, "result", None)
        if isinstance(result, dict) and isinstance(result.get("output"), str):
            scrubbed = self.scrub_outbound(result["output"])
            result["output"] = scrubbed["text"]
            extra = getattr(ctx, "extra", None)
            if isinstance(extra, dict):
                extra["cn_rewrite_events"] = scrubbed["events"]
