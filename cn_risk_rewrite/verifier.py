"""Lexicon schema and referential-integrity validator."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

from .classifier import LEVEL_RANK, PREDICATE_KEYS

VALID_MATCH_MODES = frozenset({"substring", "boundary", "exact"})


def validate_lexicon(doc: Mapping[str, Any]) -> list[str]:
    """Return a list of schema/integrity error messages (empty list == valid)."""
    errors: list[str] = []
    if not isinstance(doc, Mapping):
        return ["root must be a mapping/object"]

    meta = doc.get("meta")
    if not isinstance(meta, Mapping):
        errors.append("missing or invalid 'meta' object")
    else:
        if not str(meta.get("version") or "").strip():
            errors.append("meta.version must be a non-empty string")
        if not str(meta.get("domain") or "").strip():
            errors.append("meta.domain must be a non-empty string")
        if "negated_l1_level" in meta and meta["negated_l1_level"] not in (0, 2):
            errors.append("meta.negated_l1_level must be 0 or 2")

    raw_terms = doc.get("terms")
    if not isinstance(raw_terms, list) or not raw_terms:
        errors.append("'terms' must be a non-empty list")
        return errors

    seen_terms: set[tuple[str, str]] = set()
    declared_terms: set[str] = set()
    for idx, entry in enumerate(raw_terms):
        if not isinstance(entry, Mapping):
            errors.append(f"terms[{idx}] must be an object")
            continue
        term = str(entry.get("term") or "")
        level = str(entry.get("level") or "")
        match = str(entry.get("match") or "substring")
        if not term:
            errors.append(f"terms[{idx}].term must be non-empty")
            continue
        if level not in LEVEL_RANK:
            errors.append(f"terms[{idx}] ('{term}'): invalid level '{level}'")
        if match not in VALID_MATCH_MODES:
            errors.append(f"terms[{idx}] ('{term}'): invalid match mode '{match}'")
        key = (term, match)
        if key in seen_terms:
            errors.append(f"duplicate term+match entry: {key}")
        seen_terms.add(key)
        declared_terms.add(term)

        excludes = entry.get("boundary_exclude")
        if excludes is not None:
            if not isinstance(excludes, list):
                errors.append(f"terms[{idx}] ('{term}'): boundary_exclude must be a list")
            else:
                if match != "boundary" and excludes:
                    errors.append(f"terms[{idx}] ('{term}'): boundary_exclude set but match != 'boundary'")
                for ex in excludes:
                    if term not in str(ex):
                        errors.append(
                            f"terms[{idx}] ('{term}'): boundary_exclude item '{ex}' does not contain term"
                        )

    cr = doc.get("context_rules") or {}
    rules = cr.get("rules") if isinstance(cr, Mapping) else cr
    if rules is not None:
        if not isinstance(rules, list):
            errors.append("context_rules.rules must be a list")
        else:
            seen_rule_names: set[str] = set()
            for ridx, rule in enumerate(rules):
                if not isinstance(rule, Mapping):
                    errors.append(f"context_rules.rules[{ridx}] must be an object")
                    continue
                rname = str(rule.get("name") or "")
                if not rname:
                    errors.append(f"context_rules.rules[{ridx}] missing 'name'")
                elif rname in seen_rule_names:
                    errors.append(f"duplicate context_rule name '{rname}'")
                seen_rule_names.add(rname)

                rterms = rule.get("terms") or []
                if not isinstance(rterms, list) or not rterms:
                    errors.append(f"context_rule '{rname}' must specify non-empty 'terms'")
                for rt in rterms:
                    if str(rt) not in declared_terms:
                        errors.append(f"context_rule '{rname}' references undeclared term '{rt}'")

                for branch in ("keep_if", "suppress_if"):
                    preds = rule.get(branch) or []
                    if not isinstance(preds, list):
                        errors.append(f"context_rule '{rname}'.{branch} must be a list")
                        continue
                    for pidx, pred in enumerate(preds):
                        if not isinstance(pred, Mapping):
                            errors.append(f"context_rule '{rname}'.{branch}[{pidx}] must be an object")
                            continue
                        pkeys = [k for k in pred.keys() if k not in ("note", "mark_ambiguous")]
                        if not pkeys:
                            errors.append(f"context_rule '{rname}'.{branch}[{pidx}] has no predicate key")
                        for pk in pkeys:
                            if pk not in PREDICATE_KEYS:
                                errors.append(
                                    f"context_rule '{rname}'.{branch}[{pidx}] has unknown predicate '{pk}'"
                                )

    return errors


def validate_lexicon_file(path: str | Path) -> list[str]:
    """Load a JSON lexicon file from disk and validate its schema and rules."""
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    return validate_lexicon(doc)
