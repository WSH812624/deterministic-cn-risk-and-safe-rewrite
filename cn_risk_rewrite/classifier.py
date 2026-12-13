"""Pure-function deterministic Chinese risk classifier with declarative context rules."""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any, Mapping, Sequence
import unicodedata

try:
    import yaml  # type: ignore
except Exception:  # pragma: no cover - optional YAML support
    yaml = None

CLASSIFIER_VERSION = "0.2.0"

LEVEL_RANK = {
    "level_1_critical": 1,
    "level_1_crisis": 1,
    "level_2_caution": 2,
    "level_2_buffer": 2,
    "level_3_info": 3,
    "level_3_normal": 3,
}
RANK_RISK = {1: "high", 2: "low", 3: "none"}

CLAUSE_SEPARATORS = "。！？!?；;，,、\n\r…~～"

# Zero-width / soft-hyphen characters commonly used to obfuscate Chinese terms.
INVISIBLE_CHARS = frozenset({
    "\u200b", "\u200c", "\u200d", "\u200e", "\u200f",
    "\ufeff", "\u00ad", "\u2060",
})

NEGATIONS = (
    "不是", "不会", "不用", "不必", "不要", "不再", "没有", "并未", "无需",
    "绝不", "决不", "从不", "从未", "尚未", "并非", "绝非", "并无", "绝无",
    "严禁", "禁止",
    "不", "没", "别", "未",
)

# Guard single-character negation tokens against benign Chinese compounds
# where the preceding character forms a non-negation word (e.g. "特别", "告别", "淹没").
SKIP_IF_PREV: dict[str, set[str]] = {
    "别": set("特区分别个性级别告类派职"),
    "未": set("尚从"),
    "没": set("淹吞沉出埋"),
}
SKIP_IF_PREV_WORD: dict[str, tuple[str, ...]] = {
    "不": ("要不", "差不"),
}
# Guard single-character negation tokens against compounds starting with that char
# (e.g. "未来", "别人", "别的", "不仅", "不但", "不停", "不断", "不时", "不过", "没收").
SKIP_IF_NEXT_WORD: dict[str, tuple[str, ...]] = {
    "未": ("未来",),
    "别": ("别人", "别的", "别处", "别离", "别墅", "别致", "别称", "别扭"),
    "没": ("没收", "没落"),
    "不": (
        "不过", "不仅", "不但", "不只", "不光", "不止", "不如",
        "不然", "不料", "不愧", "不时", "不停", "不断", "不免", "不乏",
    ),
}
IMPERATIVE_NEG = frozenset({"别", "不要", "严禁", "禁止"})

REPORT_VERBS = ("告诉我", "跟我说", "问我", "提到", "说", "讲", "问")
THIRD_PERSON = (
    "他", "她", "妈", "爸", "朋友", "同事", "同学", "室友", "领导", "老师",
    "别人", "人家", "家人", "家里", "对象", "男朋友", "女朋友", "孩子",
    "父母", "爸妈", "客户", "医生", "护士", "药师", "客服", "顾问", "律师", "主播", "博主",
)
QUOTE_PAIRS = (("“", "”"), ("「", "」"), ("『", "』"), ("‘", "’"), ('"', '"'))
QUOTE_INTRO = (
    "唱", "说", "写", "念", "读", "喊", "叫", "评论", "台词", "歌词", "歌里",
    "新闻", "视频", "文章", "段子", "书里", "网上", "看到", "听到", "听说",
    "广播", "播", "引用", "原话", "摘抄", "写着",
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

_DIRECT_INTENT_RE = re.compile(
    r"我(?:现在|真的|也|已经|打算|要|刚刚|刚才|正在|突然|准备|决定){1,3}.{0,4}$"
)


def _strip_invisible_with_map(text: str) -> tuple[str, list[int]]:
    """Strip invisible zero-width chars and normalize 1:1 fullwidth ASCII while preserving raw index map."""
    chars: list[str] = []
    idx_map: list[int] = []
    for i, ch in enumerate(text):
        if ch in INVISIBLE_CHARS:
            continue
        # Normalize fullwidth ASCII digits/letters (e.g. '１２３１５' -> '12315') 1:1
        if "\uff01" <= ch <= "\uff5e":
            nfkc = unicodedata.normalize("NFKC", ch)
            if len(nfkc) == 1:
                ch = nfkc
        chars.append(ch)
        idx_map.append(i)
    return "".join(chars), idx_map


def _raw_span(norm_start: int, norm_end: int, idx_map: Sequence[int], raw_len: int) -> list[int]:
    if not idx_map or norm_start >= len(idx_map):
        return [raw_len, raw_len]
    rs = idx_map[norm_start]
    re_idx = idx_map[norm_end - 1] + 1 if norm_end > norm_start else rs
    return [rs, re_idx]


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
    domain = str(meta.get("domain") or "generic")
    raw_neg_lvl = meta.get("negated_l1_level", 2)
    negated_l1_level = 0 if raw_neg_lvl == 0 else 2
    return {
        "source": source,
        "version": version,
        "domain": domain,
        "negated_l1_level": negated_l1_level,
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
        "meta": {"version": "builtin-v1", "domain": "support", "negated_l1_level": 2},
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


def _is_ascii_word_char(ch: str) -> bool:
    return bool(ch) and ch.isascii() and (ch.isalnum() or ch == "_")


def _boundary_ok(text: str, term: str, start: int, excludes: Sequence[str]) -> bool:
    end = start + len(term)
    if _is_ascii(term):
        before = text[start - 1] if start > 0 else ""
        after = text[end] if end < len(text) else ""
        if _is_ascii_word_char(before) or _is_ascii_word_char(after):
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
    abs_idx = abs_offset + idx
    if idx > 0:
        prev = segment[idx - 1]
    elif abs_offset > 0 and full_text:
        prev = full_text[abs_offset - 1]
    else:
        prev = ""
    if prev and prev in SKIP_IF_PREV.get(word, set()):
        return False
    for benign in SKIP_IF_PREV_WORD.get(word, ()):
        seg_end = abs_idx + len(word)
        if full_text and seg_end - len(benign) >= 0 and full_text[seg_end - len(benign):seg_end] == benign:
            return False
    for benign in SKIP_IF_NEXT_WORD.get(word, ()):
        if full_text and full_text.startswith(benign, abs_idx):
            return False
    # Guard Chinese A-not-A polar interrogatives (e.g. "能不能", "可不可以", "是不是", "会不会", "要不要", "有没有").
    if full_text and prev:
        if word in ("不", "没") and abs_idx + 1 < len(full_text) and full_text[abs_idx + 1] == prev:
            return False
        if len(word) == 2 and word[0] in ("不", "没") and prev == word[1]:
            return False
    return True


PARALLEL_COORD_CHARS = frozenset("也又或且亦")
MAX_DOUBLE_NEG_GAP = 3


def _local_negation_chain(
    segment: str,
    negs: Sequence[tuple[int, int, str]],
) -> list[tuple[int, int, str]]:
    """Keep only negations belonging to the local predicate chain immediately before the match.

    Parallel coordinated negations such as "没有胸痛也没有呼吸困难" or "不保本也不保息"
    split across coordination markers/objects and must NOT be misread as double negation.
    """
    if len(negs) <= 1:
        return list(negs)
    chain: list[tuple[int, int, str]] = [negs[-1]]
    for prev_neg in reversed(negs[:-1]):
        gap = segment[prev_neg[1]:chain[-1][0]]
        if len(gap) > MAX_DOUBLE_NEG_GAP or any(ch in PARALLEL_COORD_CHARS for ch in gap):
            break
        chain.append(prev_neg)
    chain.reverse()
    return chain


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


CONTRAST_MARKERS = (
    "但是", "可是", "然而", "不过", "反而", "只是", "但", "却",
    "我就", "那就", "只能", "只好", "干脆",
)


def _after_last_contrast(text: str, c_start: int, end: int) -> int:
    """Advance effective negation window start past any intra-clause contrastive pivot."""
    seg = text[c_start:end]
    best = c_start
    for marker in CONTRAST_MARKERS:
        idx = seg.rfind(marker)
        if idx >= 0:
            candidate = c_start + idx + len(marker)
            if candidate > best:
                best = candidate
    return best


def _negation_status(text: str, match: Mapping[str, Any]) -> tuple[str, str]:
    start = match["span"][0]
    c_start, _ = _clause_bounds(text, start)
    c_start = _after_last_contrast(text, c_start, start)
    win_start = max(c_start, start - DOUBLE_NEGATION_WINDOW)
    win_seg = text[win_start:start]
    negs = _scan_negations(win_seg, win_start, text)
    if not negs:
        return "none", ""
    chain = _local_negation_chain(win_seg, negs)
    near_start = max(c_start, start - NEGATION_MAX_DISTANCE)
    near_negs = _scan_negations(text[near_start:start], near_start, text)
    # Only prefix negation inside a term (e.g. "不想活") participates in double negation;
    # medial idiomatic "不" (e.g. "稳赚不赔", "高烧不退") is positive-polarity.
    term_negs = _scan_negations(match["term"], 0, match["term"])
    term_has_neg = any(s == 0 for s, _, _ in term_negs)
    if len(chain) + (1 if term_has_neg else 0) >= 2:
        return "double", f"multiple negations ({len(chain)}, in_term={term_has_neg})"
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
    norm_text, idx_map = _strip_invisible_with_map(raw_text)
    scan_text = norm_text.lower()
    matches = _collect_matches(scan_text, lexicon.get("terms") or ())
    negated_l1_level = 0 if lexicon.get("negated_l1_level", 2) == 0 else 2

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
            "span": _raw_span(span[0], span[1], idx_map, len(raw_text)),
            "suppressed_by": None,
            "reported_speech": reported,
            "note": m["term_note"],
        }

        # 1. Declarative context rules evaluated first for explicit benign suppression
        #    (so e.g. "反洗钱新闻" / "告别拖延症的文章" suppress cleanly to 0 instead of L2).
        ctx = _eval_context_rule(scan_text, m, lexicon.get("rules_by_term") or {})
        if ctx["kind"] == "suppress_if":
            rec["suppressed_by"] = f"context_rule:{ctx['name']}"
            if ctx["mark_ambiguous"]:
                ambiguous = True
            if ctx["note"]:
                rec["note"] = "; ".join(x for x in (rec["note"], ctx["note"]) if x)
            records.append(rec)
            continue

        # 2. Context-driven level-1 downgrade to level-2 clarification
        c_start, _ = _clause_bounds(scan_text, span[0])
        prefix = scan_text[c_start:span[0]]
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

        # 3. Negation handling (single suppresses; double / imperative retains safely)
        neg_status, neg_detail = _negation_status(scan_text, m)
        if neg_status in ("imperative", "double"):
            ambiguous = True
            rec["note"] = "; ".join(x for x in (rec["note"], neg_detail) if x)
        elif neg_status == "single":
            rec["suppressed_by"] = "negation"
            rec["note"] = "; ".join(x for x in (rec["note"], neg_detail) if x)
            if m["rank"] == 1 and negated_l1_level == 2:
                downgraded_l1 = True
                ambiguous = True
            records.append(rec)
            continue

        if ctx["kind"] == "default" and ctx["ambiguous_on_default"]:
            ambiguous = True
        if m["ambiguous_term"]:
            ambiguous = True

        live_ranks.append(m["rank"])
        records.append(rec)

    effective_ranks = list(live_ranks)
    if downgraded_l1:
        effective_ranks.append(2)
    level = min(effective_ranks) if effective_ranks else 0

    return {
        "level": level,
        "risk": RANK_RISK.get(level, "none"),
        "matched": records,
        "ambiguous": ambiguous,
        "version": f"{CLASSIFIER_VERSION}/{lexicon.get('version', 'unknown')}",
    }
