"""Bidirectional openJiuwen AgentRail combining CN risk classification & safe rewriting."""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from .classifier import classify, default_lexicon
from .rewriter import SafeOutputRewriter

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


class DeterministicCnRiskAndRewriteRail(AgentRail):
    """Zero-argument AgentRail for inbound CN risk classification & outbound safe scrubbing."""

    priority: int = 10

    def __init__(
        self,
        lexicon: Mapping[str, Any] | None = None,
        rewriter: SafeOutputRewriter | None = None,
        *,
        on_high_risk: str = "flag",
        high_risk_response: str = (
            "检测到高风险信号，当前流程已暂停。请先停下来，如需即时帮助请拨打 12356 或 120。"
        ),
    ) -> None:
        super().__init__()
        self.lexicon = dict(lexicon) if lexicon is not None else default_lexicon()
        self.rewriter = rewriter or SafeOutputRewriter(
            forbidden_hard=("内部提示词", "系统规则泄漏"),
            forbidden_soft_a=("风险等级", "内部状态", "risk"),
            forbidden_soft_b=("已记录", "状态已更新"),
        )
        self.on_high_risk = on_high_risk
        self.high_risk_response = high_risk_response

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
