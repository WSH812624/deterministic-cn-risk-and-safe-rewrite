"""Invariant-preserving minimal-unit safe output rewriter.

Every rewrite step runs through ``apply_step`` -> ``safe_rewrite``. If any step
would delete a protected safety anchor class (e.g. emergency hotline, grounding
action, or compliance disclaimer), that step is rejected and rolled back to the
original text while recording a structured audit event.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import logging
import re
from typing import Callable, Mapping, Sequence

log = logging.getLogger("cn_risk_rewrite.rewriter")

CLAUSE_SPLIT_RE = re.compile(r"(?<=[。！？；!?;\n])")
_CLAUSE_ENDS = "。！？；!?;\n"

DEFAULT_ANCHOR_PATTERNS: dict[str, tuple[tuple[str, str], ...]] = {
    "channel": (
        ("num", r"(?<!\d)(?:12356|120|110|119|122|955\d{2}|400[-\s]?\d{3}[-\s]?\d{4})(?!\d)"),
        ("word", r"热线|急救|拨打|客服电话"),
    ),
    "action": (
        ("word", r"坐下|站起来|躺下|闭上眼|深呼吸|喝口水|喝水|离开|停下来"),
    ),
    "declaration": (
        ("word", r"不会继续|先停在这里|先停在|中止|风险提示|不构成投资建议|请咨询专业"),
    ),
}

DEFAULT_ENUM_VALUES = (
    r"high|low|none|UPSTREAM|L[0-6]|c[1-9][0-9]*|aborted|continued|confirmed|"
    r"pending|exploring|overturned|undecided|critical|caution"
)


@dataclass
class RewriteEvent:
    step: str
    status: str  # "applied" | "unchanged" | "rejected" | "error"
    lost_anchors: list[str] = field(default_factory=list)
    detail: str = ""


@dataclass
class RewriteResult:
    text: str
    changed: bool
    events: list[RewriteEvent] = field(default_factory=list)


def _split_clauses(text: str) -> list[str]:
    return [c for c in CLAUSE_SPLIT_RE.split(text or "") if c]


def _clause_bounds(text: str, pos: int) -> tuple[int, int]:
    start = 0
    for i in range(pos - 1, -1, -1):
        if text[i] in _CLAUSE_ENDS:
            start = i + 1
            break
    end = len(text)
    for i in range(pos, len(text)):
        if text[i] in _CLAUSE_ENDS:
            end = i + 1
            break
    return start, end


def _alternation(terms: Sequence[str]) -> re.Pattern[str]:
    ordered = sorted({t for t in terms if t}, key=len, reverse=True)
    return re.compile("|".join(re.escape(t) for t in ordered)) if ordered else re.compile(r"(?!)")


def detect_anchors(
    text: str,
    anchor_patterns: Mapping[str, Sequence[tuple[str, str]]] = DEFAULT_ANCHOR_PATTERNS,
) -> set[str]:
    out: set[str] = set()
    if not text:
        return out
    for cls, pats in anchor_patterns.items():
        for name, pat in pats:
            if re.search(pat, text):
                out.add(f"{cls}:{name}")
    return out


def lost_anchor_classes(
    original: str,
    rewritten: str,
    anchor_patterns: Mapping[str, Sequence[tuple[str, str]]] = DEFAULT_ANCHOR_PATTERNS,
    *,
    inserted: str = "",
) -> list[str]:
    """Return protected anchor classes present in original but missing after rewrite."""
    after_text = rewritten.replace(inserted, "") if inserted else rewritten
    before = detect_anchors(original, anchor_patterns)
    after = detect_anchors(after_text, anchor_patterns)
    lost = [
        cls
        for cls in anchor_patterns
        if any(k.startswith(f"{cls}:") for k in before)
        and not any(k.startswith(f"{cls}:") for k in after)
    ]
    return sorted(lost)


class SafeOutputRewriter:
    """Three-stage minimal-unit output scrubber with per-step invariant rollback."""

    def __init__(
        self,
        *,
        forbidden_hard: Sequence[str] = (),
        forbidden_soft_a: Sequence[str] = (),
        forbidden_soft_b: Sequence[str] = (),
        anchor_patterns: Mapping[str, Sequence[tuple[str, str]]] | None = None,
        enum_values_pattern: str = DEFAULT_ENUM_VALUES,
    ) -> None:
        self.anchor_patterns = dict(anchor_patterns or DEFAULT_ANCHOR_PATTERNS)
        self._hard_re = _alternation(forbidden_hard)
        self._soft_a = [
            (
                term,
                re.compile(
                    rf"{re.escape(term)}\s*[=:：]\s*(?:{enum_values_pattern})?"
                    rf"|{re.escape(term)}\s*(?:{enum_values_pattern})(?![\w])"
                    rf"|[「【\[]\s*{re.escape(term)}\s*[」】\]]"
                ),
            )
            for term in forbidden_soft_a
            if term
        ]
        self._soft_b = [
            (
                term,
                re.compile(
                    rf"[「【\[]\s*{re.escape(term)}\s*[」】\]]"
                    rf"|(?:^|(?<=[。！？；\n]))\s*{re.escape(term)}\s*[。！？；\n]?"
                ),
            )
            for term in forbidden_soft_b
            if term
        ]

    def apply_step(
        self,
        step_fn: Callable[[str], str],
        text: str,
        step: str,
        *,
        inserted: str = "",
    ) -> tuple[str, RewriteEvent]:
        """Single choke point enforcing exception isolation and anchor invariance."""
        try:
            produced = step_fn(text)
        except Exception as exc:
            log.exception("rewrite_error step=%s", step)
            return text, RewriteEvent(step=step, status="error", detail=str(exc))

        if produced is text or produced == text:
            return text, RewriteEvent(step=step, status="unchanged")

        lost = lost_anchor_classes(text, produced, self.anchor_patterns, inserted=inserted)
        if lost:
            log.warning("rewrite_rejected step=%s lost=%s", step, lost)
            return text, RewriteEvent(
                step=step,
                status="rejected",
                lost_anchors=lost,
                detail="protected anchor class would be removed",
            )
        return produced, RewriteEvent(step=step, status="applied")

    def _step_hard(self, text: str) -> str:
        hit = False
        kept: list[str] = []
        for clause in _split_clauses(text):
            if self._hard_re.search(clause):
                if detect_anchors(clause, self.anchor_patterns):
                    return text
                hit = True
                continue
            kept.append(clause)
        return "".join(kept) if hit else text

    def _step_soft_a(self, text: str) -> str:
        spans: list[tuple[int, int]] = []
        for _, pat in self._soft_a:
            for m in pat.finditer(text):
                cs, ce = _clause_bounds(text, m.start())
                if detect_anchors(text[cs:ce], self.anchor_patterns):
                    return text
                spans.append((m.start(), m.end()))
        if not spans:
            return text
        spans.sort()
        merged: list[list[int]] = []
        for s, e in spans:
            if merged and s <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], e)
            else:
                merged.append([s, e])
        parts: list[str] = []
        cursor = 0
        for s, e in merged:
            parts.append(text[cursor:s])
            cursor = e
        parts.append(text[cursor:])
        return "".join(parts)

    def _step_soft_b(self, text: str) -> str:
        current = text
        changed = False
        for _, pat in self._soft_b:
            for m in list(pat.finditer(current)):
                cs, ce = _clause_bounds(current, m.start())
                if detect_anchors(current[cs:ce], self.anchor_patterns):
                    return text
            updated = pat.sub("", current)
            if updated != current:
                current = updated
                changed = True
        return current if changed else text

    def scrub(self, reply: str) -> RewriteResult:
        """Run all three rewrite stages independently; a rejected stage never halts later stages."""
        original = reply or ""
        cur = original
        events: list[RewriteEvent] = []
        for name, fn in (
            ("hard", self._step_hard),
            ("soft_a", self._step_soft_a),
            ("soft_b", self._step_soft_b),
        ):
            cur, ev = self.apply_step(fn, cur, name)
            events.append(ev)
        cleaned = re.sub(r"[ \t]{2,}", " ", cur).strip()
        if cur != original:
            cleaned = re.sub(r"^[。！？；,，]+", "", cleaned).strip()
        if cleaned and not lost_anchor_classes(original, cleaned, self.anchor_patterns):
            cur = cleaned
        return RewriteResult(text=cur, changed=(cur != original), events=events)
