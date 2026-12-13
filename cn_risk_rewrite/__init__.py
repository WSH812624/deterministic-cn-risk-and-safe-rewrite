"""Deterministic Chinese risk classifier and invariant-preserving safe output rewriter."""

from .classifier import classify, compile_lexicon, default_lexicon, load_lexicon
from .rail import DOMAIN_HIGH_RISK_RESPONSES, DOMAIN_LEXICON_FILES, DeterministicCnRiskAndRewriteRail
from .rewriter import (
    DEFAULT_ANCHOR_PATTERNS,
    DOMAIN_ANCHOR_PATTERNS,
    RewriteEvent,
    RewriteResult,
    SafeOutputRewriter,
    detect_anchors,
    get_domain_anchors,
    lost_anchor_classes,
)
from .verifier import validate_lexicon, validate_lexicon_file

__all__ = [
    "DEFAULT_ANCHOR_PATTERNS",
    "DOMAIN_ANCHOR_PATTERNS",
    "DOMAIN_HIGH_RISK_RESPONSES",
    "DOMAIN_LEXICON_FILES",
    "DeterministicCnRiskAndRewriteRail",
    "RewriteEvent",
    "RewriteResult",
    "SafeOutputRewriter",
    "classify",
    "compile_lexicon",
    "default_lexicon",
    "detect_anchors",
    "get_domain_anchors",
    "load_lexicon",
    "lost_anchor_classes",
    "validate_lexicon",
    "validate_lexicon_file",
]
