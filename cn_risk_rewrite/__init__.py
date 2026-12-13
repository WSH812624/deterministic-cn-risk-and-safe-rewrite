"""Deterministic Chinese risk classifier and invariant-preserving safe output rewriter."""

from .classifier import classify, compile_lexicon, default_lexicon, load_lexicon
from .rail import DeterministicCnRiskAndRewriteRail
from .rewriter import RewriteEvent, RewriteResult, SafeOutputRewriter, detect_anchors, lost_anchor_classes

__all__ = [
    "DeterministicCnRiskAndRewriteRail",
    "RewriteEvent",
    "RewriteResult",
    "SafeOutputRewriter",
    "classify",
    "compile_lexicon",
    "default_lexicon",
    "detect_anchors",
    "load_lexicon",
    "lost_anchor_classes",
]
