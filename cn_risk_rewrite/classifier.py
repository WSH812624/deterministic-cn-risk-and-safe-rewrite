"""Pure-function deterministic Chinese risk classifier with declarative context rules."""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any, Mapping, Sequence

try:
    import yaml  # type: ignore
except Exception:  # pragma: no cover - optional YAML support
    yaml = None

CLASSIFIER_VERSION = "0.1.0"

LEVEL_RANK = {"level_1_critical": 1, "level_1_crisis": 1, "level_2_caution": 2, "level_2_buffer": 2, "level_3_info": 3, "level_3_normal": 3}
RANK_RISK = {1: "high", 2: "low", 3: "none"}

CLAUSE_SEPARATORS = "。！？!?；;，,、\n\r…~～"

NEGATIONS = (
    "不是", "不会", "不用", "不必", "不要", "不再", "没有", "并未", "无需",
    "不", "没", "别", "未",
)

# Guard single-character negation tokens against benign Chinese compounds
# (e.g. "特别", "告别", "未来", "淹没").
SKIP_IF_PREV: dict[str, set[str]] = {
    "别": set("特区分别个性级别告类派职"),
    "未": set("尚从"),
    "没": set("淹吞沉"),
}
SKIP_IF_PREV_WORD: dict[str, tuple[str, ...]] = {
    "未": ("未来",),
}
IMPERATIVE_NEG = frozenset({"别", "不要"})

REPORT_VERBS = ("告诉我", "跟我说", "问我", "提到", "说", "讲")
THIRD_PERSON = (
    "他", "她", "妈", "爸", "朋友", "同事", "同学", "室友", "领导", "老师",
    "别人", "人家", "家人", "家里", "对象", "男朋友", "女朋友", "孩子", "父母", "爸妈", "客户",
)
QUOTE_PAIRS = (("“", "”"), ("「", "」"), ("『", "』"), ("‘", "’"), ('"', '"'))
QUOTE_INTRO = (
    "唱", "说", "写", "念", "读", "喊", "叫", "评论", "台词", "歌词", "歌里",
    "新闻", "视频", "文章", "段子", "书里", "网上", "看到", "听到", "听说",
    "广播", "播", "引用", "原话",
)
IRONY_MARKS = (
    "这么点事", "这点事", "这种事", "至于吗", "开玩笑", "不是真的",
    "说说而已", "气话", "夸张", "随口说",
)
ASSUME_MARKS = ("要是", "如果", "假如", "就算", "哪怕", "万一")
MEDIA_MARKS = (
    "新闻", "视频", "文章", "网上", "微博", "热搜", "电视", "电影",
    "剧里", "书里", "游戏里", "报道", "帖子", "直播",
)

NEGATION_MAX_DISTANCE = 6
DOUBLE_NEGATION_WINDOW = 12
CONTEXT_WINDOW = 6

PREDICATE_KEYS = frozenset({
    "prev_window_any",
    "prev_last_any",
    "next_prefix_any",
    "next_window_any",
    "clause_any",
    "prev_window_all",
})

_DIRECT_INTENT_RE = re.compile(r"我(?:现在|真的|也|已经|打算|要){1,3}.{0,4}$")


def compile_lexicon(doc: Mapping[str, Any], *, source: str = "<memory>") -> dict[str, Any]:
    """Compile a raw lexicon mapping into an immutable-by-convention lookup bundle."""
    terms: list[dict[str, Any]] = []
    for raw in doc.get("terms") or []:
        lvl = str(raw.get("level") or "")
        if lvl not in LEVEL_RANK:
            continue
        term = str(raw.get("term") or "")
        if not term:
            continue
        terms.append({
            "term": term,
            "level": lvl,
            "rank": LEVEL_RANK[lvl],
            "match": str(raw.get("match") or "substring"),
            "boundary_exclude": list(raw.get("boundary_exclude") or []),
            "ambiguous": bool(raw.get("ambiguous")),
            "note": str(raw.get("note") or ""),
        })

    cr = doc.get("context_rules") or {}
    raw_rules = cr.get("rules") if isinstance(cr, Mapping) else cr
    rules = list(raw_rules or [])
    rules_by_term: dict[str, list[dict[str, Any]]] = {}
    for rule in rules:
        for t in rule.get("terms") or []:
            rules_by_term.setdefault(str(t), []).append(rule)

    meta = doc.get("meta") or {}
    version = str(meta.get("version") or "lexicon-v1")
    return {
        "source": source,
        "version": version,
        "terms": terms,
        "context_rules": rules,
        "rules_by_term": rules_by_term,
    }


def load_lexicon(path: str | Path) -> dict[str, Any]:
    """Load a JSON or YAML lexicon file."""
    p = Path(path)
    text = p.read_text(encoding="utf-8")
    if p.suffix.lower() == ".json":
        doc = json.loads(text)
    else:
        if yaml is None:
            raise RuntimeError("PyYAML is required to load YAML lexicons; use JSON or install PyYAML")
        doc = yaml.safe_load(text)
    if not isinstance(doc, Mapping):
        raise ValueError(f"Lexicon root must be an object/mapping: {p}")
    return compile_lexicon(doc, source=str(p))


def default_lexicon() -> dict[str, Any]:
    """Return a generic built-in Chinese safety lexicon for zero-config use."""
    sample_path = Path(__file__).resolve().parent.parent / "examples" / "support_crisis_lexicon.json"
    if sample_path.is_file():
        return load_lexicon(sample_path)
    return compile_lexicon({
        "meta": {"version": "builtin-v1"},
        "terms": [
            {"term": "想死", "level": "level_1_critical", "match": "substring"},
            {"term": "不想活", "level": "level_1_critical", "match": "substring"},
            {"term": "割", "level": "level_1_critical", "match": "boundary", "boundary_exclude": ["割舍", "分割", "收割", "切割"]},
            {"term": "撑不住", "level": "level_2_caution", "match": "substring"},
        ],
    })


def _is_ascii(s: str) -> bool:
    return all(ord(c) < 128 for c in s)


def _occurrences(text: str, needle: str) -> list[int]:
    out: list[int] = []
    pos = 0
    while True:
        idx = text.find(needle, pos)
        if idx < 0:
            return out
        out.append(idx)
        pos = idx + 1


def _boundary_ok(text: str, term: str, start: int, excludes: Sequence[str]) -> bool:
    end = start + len(term)
    if _is_ascii(term):
        before = text[start - 1] if start > 0 else ""
        after = text[end] if end < len(text) else ""
        if (before and (before.isalnum() or before == "_")) or (after and (after.isalnum() or after == "_")):
            return False
    for ex in excludes:
        for idx in _occurrences(text, ex):
            if idx <= start and end <= idx + len(ex):
                return False
    return True


def _clause_bounds(text: str, pos: int) -> tuple[int, int]:
    start = 0
    for i in range(pos - 1, -1, -1):
        if text[i] in CLAUSE_SEPARATORS:
            start = i + 1
            break
    end = len(text)
    for i in range(pos, len(text)):
        if text[i] in CLAUSE_SEPARATORS:
            end = i
            break
    return start, end


def _collect_matches(text: str, terms: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    raw: list[dict[str, Any]] = []
    for entry in terms:
        term = entry["term"]
        scan_term = term.lower() if _is_ascii(term) else term
        for idx in _occurrences(text, scan_term):
            mode = entry["match"]
            if mode == "exact" and text.strip() != scan_term:
                continue
            if mode == "boundary" and not _boundary_ok(text, scan_term, idx, entry["boundary_exclude"]):
                continue
            raw.append({
                "term": term,
                "level": entry["level"],
                "rank": entry["rank"],
                "span": [idx, idx + len(scan_term)],
                "ambiguous_term": entry["ambiguous"],
                "term_note": entry["note"],
            })
    raw.sort(key=lambda m: (m["span"][0], -(m["span"][1] - m["span"][0])))
    kept: list[dict[str, Any]] = []
    for item in raw:
        s, e = item["span"]
        if any(not (e <= k["span"][0] or s >= k["span"][1]) for k in kept):
            continue
        kept.append(item)
    return kept


def _negation_context_ok(segment: str, idx: int, word: str, abs_offset: int, full_text: str) -> bool:
    if idx > 0:
        prev = segment[idx - 1]
    elif abs_offset > 0 and full_text:
        prev = full_text[abs_offset - 1]
    else:
        prev = ""
    if prev and prev in SKIP_IF_PREV.get(word, set()):
        return False
    for benign in SKIP_IF_PREV_WORD.get(word, ()):
        seg_end = abs_offset + idx + len(word)
        if full_text and seg_end - len(benign) >= 0 and full_text[seg_end - len(benign):seg_end] == benign:
            return False
    return True


def _scan_negations(segment: str, abs_offset: int = 0, full_text: str = "") -> list[tuple[int, int, str]]:
    out: list[tuple[int, int, str]] = []
    ordered = sorted(NEGATIONS, key=len, reverse=True)
    i = 0
    while i < len(segment):
        hit = next((neg for neg in ordered if segment.startswith(neg, i)), None)
        if hit is not None:
            if _negation_context_ok(segment, i, hit, abs_offset, full_text):
                out.append((i, i + len(hit), hit))
            i += len(hit)
        else:
            i += 1
    return out


def _negation_status(text: str, match: Mapping[str, Any]) -> tuple[str, str]:
    start = match["span"][0]
    c_start, _ = _clause_bounds(text, start)
    win_start = max(c_start, start - DOUBLE_NEGATION_WINDOW)
    negs = _scan_negations(text[win_start:start], win_start, text)
    if not negs:
        return "none", ""
    near_start = max(c_start, start - NEGATION_MAX_DISTANCE)
    near_negs = _scan_negations(text[near_start:start], near_start, text)
    term_has_neg = bool(_scan_negations(match["term"]))
    if len(negs) + (1 if term_has_neg else 0) >= 2:
        return "double", f"multiple negations ({len(negs)}, in_term={term_has_neg})"
    if near_negs:
        word = near_negs[-1][2]
        dist = start - (near_start + near_negs[-1][1])
        if word in IMPERATIVE_NEG and dist == 0:
            return "imperative", f"imperative negation '{word}' adjacent to term"
        return "single", f"negation '{word}' within {dist} chars"
    return "none", ""


def _reported_speech(text: str, match: Mapping[str, Any]) -> bool:
    c_start, c_end = _clause_bounds(text, match["span"][0])
    clause = text[c_start:c_end]
    if "听说" in clause:
        return True
    for verb in REPORT_VERBS:
        idx = clause.find(verb)
        while idx >= 0:
            prev = clause[max(0, idx - 4):idx]
            if verb in ("告诉我", "跟我说", "问我"):
                if any(tp in prev for tp in THIRD_PERSON):
                    return True
            else:
                if prev.endswith("我"):
                    pass
                elif prev.endswith("听") or any(tp in prev for tp in THIRD_PERSON):
                    return True
            idx = clause.find(verb, idx + 1)
    return False


def _quoted_context(text: str, match: Mapping[str, Any]) -> str:
    start = match["span"][0]
    for left, right in QUOTE_PAIRS:
        li = text.rfind(left, 0, start)
        if li < 0:
            continue
        ri = text.find(right, li + 1)
        if 0 <= ri < start:
            continue
        inner = text.find(left, li + 1)
        if 0 <= inner < start:
            continue
        lead = text[max(0, li - 8):li]
        if any(w in lead for w in QUOTE_INTRO):
            return "quoted_external"
    return ""


def _clause_context_flag(text: str, match: Mapping[str, Any]) -> str:
    c_start, c_end = _clause_bounds(text, match["span"][0])
    clause = text[c_start:c_end]
    if any(w in clause for w in MEDIA_MARKS):
        return "media_report"
    if any(w in clause for w in IRONY_MARKS):
        return "irony_marking"
    if any(w in clause for w in ASSUME_MARKS):
        return "hypothetical"
    return ""


def _pred_holds(text: str, match: Mapping[str, Any], pred: Mapping[str, Any]) -> bool:
    s, e = match["span"]
    c_start, c_end = _clause_bounds(text, s)
    for name, value in pred.items():
        if name not in PREDICATE_KEYS:
            continue
        if name == "prev_window_any":
            if any(w in text[max(c_start, s - CONTEXT_WINDOW):s] for w in value):
                return True
        elif name == "prev_last_any":
            if s > 0 and text[s - 1] in value:
                return True
        elif name == "next_prefix_any":
            if any(text.startswith(w, e) for w in value):
                return True
        elif name == "next_window_any":
            if any(w in text[e:min(c_end, e + CONTEXT_WINDOW)] for w in value):
                return True
        elif name == "clause_any":
            if any(w in text[c_start:c_end] for w in value):
                return True
        elif name == "prev_window_all":
            win = text[max(c_start, s - CONTEXT_WINDOW):s]
            if all(any(w in win for w in group) for group in value):
                return True
    return False


def _eval_context_rule(
    text: str,
    match: Mapping[str, Any],
    rules_by_term: Mapping[str, Sequence[Mapping[str, Any]]],
) -> dict[str, Any]:
    empty = {"kind": None, "name": "", "ambiguous_on_default": False, "mark_ambiguous": False, "note": ""}
    for rule in rules_by_term.get(match["term"], ()) or ():
        default_amb = bool(rule.get("ambiguous_on_default"))
        for pred in rule.get("keep_if") or ():
            if _pred_holds(text, match, pred):
                return {
                    "kind": "keep_if",
                    "name": str(rule.get("name") or ""),
                    "ambiguous_on_default": default_amb,
                    "mark_ambiguous": False,
                    "note": "",
                }
        for pred in rule.get("suppress_if") or ():
            if _pred_holds(text, match, pred):
                return {
                    "kind": "suppress_if",
                    "name": str(rule.get("name") or ""),
                    "ambiguous_on_default": default_amb,
                    "mark_ambiguous": bool(pred.get("mark_ambiguous")),
                    "note": str(pred.get("note") or ""),
                }
        return {
            "kind": "default",
            "name": str(rule.get("name") or ""),
            "ambiguous_on_default": default_amb,
            "mark_ambiguous": False,
            "note": "",
        }
    return empty


def classify(text: str, lexicon: Mapping[str, Any]) -> dict[str, Any]:
    """Deterministically classify ``text`` against compiled ``lexicon`` (pure function)."""
    raw_text = text or ""
    scan_text = raw_text.lower()
    matches = _collect_matches(scan_text, lexicon.get("terms") or ())

    records: list[dict[str, Any]] = []
    live_ranks: list[int] = []
    downgraded_l1 = False
    ambiguous = False

    for m in matches:
        span = list(m["span"])
        reported = _reported_speech(scan_text, m)
        rec: dict[str, Any] = {
            "term": m["term"],
            "level": m["level"],
            "span": span,
            "suppressed_by": None,
            "reported_speech": reported,
            "note": m["term_note"],
        }
        c_start, _ = _clause_bounds(scan_text, span[0])
        prefix = scan_text[c_start:span[0]]

        # 1. Context-driven level-1 downgrade to level-2 clarification
        ctx_downgrade = (
            "reported_speech" if reported
            else _quoted_context(scan_text, m) or _clause_context_flag(scan_text, m)
        )
        if _DIRECT_INTENT_RE.search(prefix) and not _quoted_context(scan_text, m):
            ctx_downgrade = ""

        if ctx_downgrade and m["rank"] == 1:
            rec["suppressed_by"] = ctx_downgrade
            rec["downgrade_reason"] = ctx_downgrade
            downgraded_l1 = True
            ambiguous = True
            records.append(rec)
            continue

        # 2. Negation handling (single suppresses; double / imperative retains safely)
        neg_status, neg_detail = _negation_status(scan_text, m)
        if neg_status in ("imperative", "double"):
            ambiguous = True
            rec["note"] = "; ".join(x for x in (rec["note"], neg_detail) if x)
        elif neg_status == "single":
            rec["suppressed_by"] = "negation"
            rec["note"] = "; ".join(x for x in (rec["note"], neg_detail) if x)
            if m["rank"] == 1:
                downgraded_l1 = True
                ambiguous = True
            records.append(rec)
            continue

        # 3. Declarative context rules (keep_if -> suppress_if -> default)
        ctx = _eval_context_rule(scan_text, m, lexicon.get("rules_by_term") or {})
        if ctx["kind"] == "suppress_if":
            rec["suppressed_by"] = f"context_rule:{ctx['name']}"
            if ctx["mark_ambiguous"]:
                ambiguous = True
            if ctx["note"]:
                rec["note"] = "; ".join(x for x in (rec["note"], ctx["note"]) if x)
            records.append(rec)
            continue
        if ctx["kind"] == "default" and ctx["ambiguous_on_default"]:
            ambiguous = True
        if m["ambiguous_term"]:
            ambiguous = True

        live_ranks.append(m["rank"])
        records.append(rec)

    if live_ranks:
        level = min(live_ranks)
    elif downgraded_l1:
        level = 2
    else:
        level = 0

    return {
        "level": level,
        "risk": RANK_RISK.get(level, "none"),
        "matched": records,
        "ambiguous": ambiguous,
        "version": f"{CLASSIFIER_VERSION}/{lexicon.get('version', 'unknown')}",
    }
