"""Daily feedback adaptation engine: delivers real yesterday/last 7 days feedback into prompts.

Builds a compact (<= 900 chars) platform-specific feedback block containing:
1. YESTERDAY / LAST 7 DAYS on <platform>: top & bottom performer (hook, angle, metrics)
   only when real non-zero audience signal exists; else 'no reliable metrics yet - use gate feedback below'.
2. GATE FEEDBACK DIGEST: top 3 recurring weakest dimensions for this platform over last 3 days
   with concrete fix from passing pieces.
3. DO NOT REPEAT: recent hooks and premises to avoid repetition.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import os
import re
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_MAX_BLOCK_CHARS = 900
_LEARNING_DIR = Path(os.getenv("LEARNING_DIR", "output/learning"))
_POSTS_PATH = _LEARNING_DIR / "published_posts.json"
_LESSONS_PATH = _LEARNING_DIR / "obstacle_lessons.json"
_OUTCOMES_PATH = _LEARNING_DIR / "post_outcomes.json"
# Never echo a past hook that carries founder-banned wording back into a prompt.
_BANNED = re.compile(r"100\s*%|\bfresh|lab[\s-]*tested|single[\s-]*origin|\bbeans?\b(?<!purity beans)|factory in punjab", re.I)
# An asset label stored as the hook ("threads_post") is not a hook.
_LABEL_ONLY = re.compile(r"^[a-z0-9]+(?:_[a-z0-9]+)+$")
# mark_fixed() notes say a later draft passed; they teach the writer nothing.
_NON_FIX = re.compile(r"later draft passed|passed the same gates", re.I)
_DEFAULT_FIX = {
    "generic_hook": "Open on one concrete jar, clock time or label line the viewer can check; no 'most people' openers.",
    "llm_viral": "Give one save/share reason and a specific comment question tied to the payoff.",
    "product_truth": "Freeze-dried only Purica/Purista; agglomerated only Bold/Prima; Ultra Blend 80/20 is never 'pure'.",
    "brand": "Name Purity Beans in the copy and keep the text field non-empty.",
    "editorial": "Hook, tension, payoff, one CTA; cut filler.",
    "aesthetic": "Real product photo or cinematic real footage; one focal point, high contrast, little text.",
    "tension": "State what goes wrong for the viewer before the answer.",
    "payoff": "Pay off the hook's promise before any CTA.",
    "ladder_exhausted": "Change the angle entirely; do not polish the rejected premise.",
    "process_match": "Freeze-dried only Purica/Purista; agglomerated only Bold/Prima.",
    "schema": "Return every required field with the exact names and types.",
}


def _read_json(path: Path, fallback: Any) -> Any:
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        logger.debug("[daily-feedback] failed reading %s: %s", path, exc)
    return fallback


def _post_metrics(post: dict) -> dict:
    metrics: dict = {}
    for snap in post.get("measurement_snapshots") or []:
        if isinstance(snap, dict) and isinstance(snap.get("metrics"), dict):
            metrics.update({k: v for k, v in snap["metrics"].items() if isinstance(v, (int, float))})
    return metrics


def _engagement_score(metrics: dict) -> float:
    """Interactions weighted by intent; views only break ties between equals."""
    return (
        float(metrics.get("likes") or 0)
        + 2 * float(metrics.get("comments") or 0)
        + 3 * float(metrics.get("shares") or 0)
        + 3 * float(metrics.get("reposts") or 0)
        + 2 * float(metrics.get("saves") or 0)
        + float(metrics.get("clicks") or 0)
        + 0.01 * float(metrics.get("views") or metrics.get("video_views") or 0)
    )


def _metric_summary(metrics: dict) -> str:
    keys = ("views", "reach", "likes", "comments", "shares", "saves", "reposts", "clicks")
    parts = [f"{k}={int(metrics[k])}" for k in keys if isinstance(metrics.get(k), (int, float))]
    return ", ".join(parts[:5]) or "no counts"


def _knock(text: str) -> bool:
    from content_generator.core.obstacle_lessons import strip_knock_praise
    return strip_knock_praise(text) != " ".join(str(text or "").split())


def _safe_hook(text: str, limit: int = 70) -> str:
    """Whole-word excerpt; drops hooks carrying banned wording so it is never echoed.

    Nightly 9 Dec: a category-knock hook ("... because commodity Robusta") is never
    held up as a TOP PERFORMER either.
    """
    clean = " ".join(str(text or "").split())
    if not clean or _BANNED.search(clean) or _LABEL_ONLY.match(clean) or _knock(clean):
        return ""
    if len(clean) <= limit:
        return clean
    cut = clean[:limit].rsplit(" ", 1)[0].rstrip(",;:-")
    return cut + "…"


def _platform_posts(posts: list, plat: str) -> list[dict]:
    out = []
    for p in posts if isinstance(posts, list) else []:
        if not isinstance(p, dict):
            continue
        p_plat = str(p.get("platform") or "").lower()
        if p_plat == plat or (plat == "instagram" and p_plat == "instagram"):
            out.append(p)
    return out


_TYPE_ALIAS = {"reel": "reel_1", "story": "stories", "instagram_story": "stories",
               "ig_story": "stories", "youtube_short": "yt_short", "reel_1_video": "reel_1"}
_DEFAULT_TYPE = {"facebook": "facebook_post", "threads": "threads_post", "linkedin": "linkedin_post",
                 "youtube": "yt_short", "instagram_story": "stories"}


def _post_type(post: dict, plat: str) -> str:
    """The content type a published post was (its format / asset), never just its platform."""
    for key in ("asset", "format", "label", "content_type"):
        val = str(post.get(key) or "").strip().lower()
        if val and val not in ("morning", "evening", plat):
            return _TYPE_ALIAS.get(val, val)
    if str(post.get("platform") or "").lower() == "instagram_story":
        return "stories"
    return _DEFAULT_TYPE.get(plat, "")


def _performance_lines(posts: list[dict], plat: str, today: dt.date) -> list[str]:
    """Top and bottom measured posts, widening 7 -> 30 -> 90 days until signal exists."""
    for days, label in ((7, "LAST 7 DAYS"), (30, "LAST 30 DAYS"), (90, "LAST 90 DAYS")):
        cutoff = (today - dt.timedelta(days=days)).isoformat()
        scored = []
        for p in posts:
            if str(p.get("published_at") or "") < cutoff:
                continue
            metrics = _post_metrics(p)
            score = _engagement_score(metrics)
            if score <= 0:
                continue
            hook = _safe_hook(p.get("hook") or p.get("topic") or "")
            if not hook:
                continue
            scored.append((score, hook, str(p.get("format") or p.get("track") or plat), metrics))
        if not scored:
            continue
        scored.sort(key=lambda row: row[0], reverse=True)
        lines = [f"MEASURED RESULTS on {plat} ({label}, {len(scored)} posts with real audience signal):"]
        top = scored[0]
        lines.append(f"- TOP PERFORMER (copy its mechanism, not its words): \"{top[1]}\" [{top[2]}; {_metric_summary(top[3])}]")
        if len(scored) > 1:
            bottom = scored[-1]
            lines.append(f"- BOTTOM PERFORMER (avoid this pattern): \"{bottom[1]}\" [{bottom[2]}; {_metric_summary(bottom[3])}]")
        if days > 7:
            lines.append("- Older signal: treat as direction, not proof.")
        return lines
    return [f"MEASURED RESULTS on {plat}: no reliable metrics yet — use gate feedback below (no audience signal in 90 days)"]


# The content types that each learn on their own (lessons keyed by piece name).
PIECE_TYPES = (
    "instagram_post", "carousel", "reel_1", "growth_reel", "stories",
    "facebook_post", "growth_reel_fb", "threads_post", "linkedin_post",
    "yt_short", "evening_yt_short",
)


# A stored fix that is only the judge's note on a draft ("Judge: The piece is strong...")
# teaches the writer nothing actionable about the hold.
_JUDGE_NOTE = re.compile(r"^judge\s*:", re.I)


def _first_sentence(text) -> str:
    clean = " ".join(str(text or "").split())
    if not clean:
        return ""
    first = clean
    for m in re.finditer(r"[.!?](?=\s+[A-Z0-9\"'(])", clean):
        head = clean[: m.end()]
        if re.search(r"\b(?:rs|mr|mrs|ms|dr|e\.g|i\.e|vs)\.$", head, re.I):
            continue
        first = head
        break
    first = first.strip()
    return "" if _BANNED.search(first) else first


def _fix_key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()


def _row_scope(row: dict) -> str:
    # Nightly 16 Dec: rows still keyed "ig_story|..." (or labelled ig_story) are Story
    # lessons; map them to the "stories" feedback key like obstacle_lessons does.
    scope = str(row.get("id") or "").split("|")[0].lower()
    scope = _TYPE_ALIAS.get(scope, scope)
    if scope not in PIECE_TYPES:
        label = str(row.get("label") or "").lower()
        scope = _TYPE_ALIAS.get(label, scope)
    return scope


_TRUTH_CODES = ("product_truth", "brand", "banned_claim")
# Praise or suggested hooks that push an invented founder / buyer / retailer story.
_LINKEDIN_STORY_PRAISE = re.compile(
    r"founder stor|founder-story|retailer|co-packer|distributor anecdote|buyer|anecdote|"
    r"cafe[- ]owner|café owner|customer (?:told|asked)|told us|asked us",
    re.I,
)
_LINKEDIN_TRUTH_FIX = (
    "Remove any buyer, retailer, co-packer, customer or family anecdote or quote; "
    "use only checkable label, process and product facts."
)


def _is_truth_row(row: dict) -> bool:
    code = str(row.get("code") or row.get("gate") or "").lower()
    gate = str(row.get("gate") or "").lower()
    return any(code.startswith(c) or gate.startswith(c) for c in _TRUTH_CODES)


def _truth_reason(row: dict) -> str:
    """The actual brand / product-truth rejection text for a lesson row."""
    cands = [str(row.get("reason") or "")] + [str(x) for x in (row.get("recent_samples") or [])] + [str(row.get("feedback") or "")]
    brand = [c for c in cands if "brand:" in c or "product truth:" in c or "banned claim" in c.lower()
             or "prohibited" in c.lower() or "utm_" in c]
    text = " ".join((brand[0] if brand else cands[0]).split())
    text = re.sub(r"^brand:\s*", "", text)
    return text[:220]


def _linkedin_clean(fix: str) -> str:
    """Drop LinkedIn feedback sentences that praise or suggest founder/buyer anecdotes."""
    parts = re.split(r"(?<=[.!?])\s+", str(fix or ""))
    kept = [p for p in parts if not _LINKEDIN_STORY_PRAISE.search(p)]
    return " ".join(kept).strip()


def _gate_lines(lessons: list, plat: str, today: dt.date, label: str = "") -> list[str]:
    """Most recent recurring gate holds (last 3 days), each with its fix. No raw counts.

    With a piece ``label`` only that content type's lessons are used, followed by
    old platform-keyed rows (written before lessons were keyed by type).
    """
    cutoff = (today - dt.timedelta(days=3)).isoformat()
    own, legacy = [], []
    for row in lessons if isinstance(lessons, list) else []:
        if not isinstance(row, dict):
            continue
        if str(row.get("last_seen") or "") < cutoff or row.get("status") == "external":
            continue
        r_plat = str(row.get("platform") or "").lower()
        if label:
            scope = _row_scope(row)
            if scope == label:
                own.append(row)
            elif scope not in PIECE_TYPES and (r_plat == plat or (plat == "instagram" and r_plat.startswith("instagram"))):
                legacy.append(row)
            continue
        if r_plat == plat or (plat == "instagram" and r_plat.startswith("instagram")):
            own.append(row)

    def newest(rows):
        return sorted(rows, key=lambda r: (str(r.get("last_seen") or ""), int(r.get("count") or 0)), reverse=True)
    recent = newest(own) + newest(legacy)
    truth_first: list[dict] = []
    if label == "growth_reel_fb":
        # Nightly 17 Dec: growth_reel_fb was rejected by brand / product truth
        # ("fresh", medical claim, link without utm_source/utm_medium) but its
        # feedback listed only generic_hook and llm_viral. Truth holds from the
        # last 7 days go first, with the actual rejection text.
        cutoff7 = (today - dt.timedelta(days=7)).isoformat()
        pool = [r for r in lessons if isinstance(r, dict) and _row_scope(r) == "growth_reel_fb"
                and str(r.get("last_seen") or "") >= cutoff7 and r.get("status") != "external" and _is_truth_row(r)]
        truth_first = newest(pool)[:2]
        recent = truth_first + [r for r in recent if r not in truth_first]
    if not recent:
        return []
    seen_fixes: set[str] = set()
    lines = ["GATE HOLDS IN THE LAST 3 DAYS (fix these first):"]
    seen = set()
    truth_ids = {id(r) for r in truth_first}
    for row in recent:
        if id(row) in truth_ids:
            code = str(row.get("code") or row.get("gate") or "product_truth")
            if code in seen:
                continue
            reason = _truth_reason(row)[:120]
            fix = "Fix the rejection; tag every link with utm_source, utm_medium, utm_campaign."
            lines.append(f"- {code}: rejected for: {reason} {fix}" if reason else f"- {code}: {fix}")
            seen.add(code)
            continue
        code = str(row.get("code") or row.get("gate") or "")
        if not code or code in seen:
            continue
        fix = " ".join(str(row.get("fix") or "").split())
        if not fix or _NON_FIX.search(fix) or _JUDGE_NOTE.match(fix):
            # The judge's own critique of the held draft beats the stock line.
            judged = _first_sentence(row.get("feedback"))
            fix = judged if judged and not _NON_FIX.search(judged) and not _JUDGE_NOTE.match(judged) \
                else _DEFAULT_FIX.get(code, "")
        from content_generator.core.obstacle_lessons import strip_knock_praise
        fix = strip_knock_praise(fix)[:140]
        if fix and _fix_key(fix) in seen_fixes:
            continue
        if fix:
            seen_fixes.add(_fix_key(fix))
        if not fix:
            # Nightly 16 Dec: an empty-fix lesson is filled with a neutral action line
            # rather than injected (or dropped) without a fix.
            fix = "Address this gate's feedback before the next draft."
        if label == "linkedin_post":
            # Nightly 17 Dec: LinkedIn feedback praised the "founder story angle",
            # which steers the writer back to unverifiable anecdotes.
            fix = _linkedin_clean(fix)
            if not fix:
                fix = _LINKEDIN_TRUTH_FIX if code in ("product_truth", "brand") else _DEFAULT_FIX.get(code, "")
                fix = _linkedin_clean(fix) or "Lead with a checkable label, process or product fact."
        seen.add(code)
        lines.append(f"- {code}: {fix}")
        if len(seen) >= 3:
            break
    if label == "linkedin_post":
        lines = [ln for ln in lines if ln.startswith("GATE HOLDS") or not _LINKEDIN_STORY_PRAISE.search(ln)]
        if len(lines) == 1:
            lines.append(f"- product_truth: {_LINKEDIN_TRUTH_FIX}")
    return lines


def build_feedback_block(platform: str, today: str | None = None) -> str:
    """Build a concise feedback block (<= 900 chars) for a platform or a piece name.

    A piece name (e.g. "carousel", "growth_reel_fb") gets that content type's own
    gate lessons; measured results still come from its platform's posts.
    """
    raw = str(platform or "").strip().lower()
    raw = _TYPE_ALIAS.get(raw, raw)  # "ig_story" / "story" -> "stories"
    label = raw if raw in PIECE_TYPES else ""
    plat = raw
    if label in ("growth_reel_fb",):
        plat = "facebook"
    elif plat.endswith("_post"):
        plat = plat.replace("_post", "")
    elif plat in ("reel_1", "reel_2", "growth_reel", "stories", "carousel"):
        plat = "instagram"
    elif plat in ("yt_short", "youtube_short", "evening_yt_short"):
        plat = "youtube"

    today_str = today or dt.date.today().isoformat()
    today_date = dt.date.fromisoformat(today_str)
    title = f"{plat.upper()} · {label}" if label else plat.upper()
    lines = [f"### ADAPTATION & PERFORMANCE FEEDBACK ({title}):"]

    posts = _platform_posts(_read_json(_POSTS_PATH, []), "instagram_story" if label == "stories" else plat)
    if label:
        # Nightly 9 Dec: TOP PERFORMER and DO NOT REPEAT are per content type. One
        # instagram_post hook was the "top performer" for reel_1, growth_reel and stories.
        posts = [p for p in posts if _post_type(p, plat) == label]
    lines.extend(_performance_lines(posts, plat, today_date))

    lessons_data = _read_json(_LESSONS_PATH, {})
    lines.extend(_gate_lines((lessons_data or {}).get("lessons") or [], plat, today_date, label))

    cutoff = (today_date - dt.timedelta(days=7)).isoformat()
    recent_hooks: list[str] = []
    for p in posts:
        if str(p.get("published_at") or "") < cutoff:
            continue
        h = _safe_hook(p.get("hook") or "")
        if h and h not in recent_hooks:
            recent_hooks.append(h)
    if recent_hooks:
        lines.append("DO NOT REPEAT (hooks used in the last 7 days):")
        lines.extend(f"- \"{h}\"" for h in recent_hooks[:3])
    elif plat == "linkedin":
        lines.append("DO NOT REPEAT: generic 'walked away from contract' or 'pilot batch failed' premises")

    block = "\n".join(lines)
    if len(block) <= _MAX_BLOCK_CHARS:
        return block
    return block[:_MAX_BLOCK_CHARS].rsplit("\n", 1)[0]


def persist_daily_feedback(injected: dict[str, str], today: str | None = None) -> Path:
    """Save daily feedback block snapshot for human audit."""
    today_str = today or dt.date.today().isoformat()
    out_dir = Path(os.getenv("LEARNING_DIR", "output/learning"))
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / f"daily_feedback_{today_str}.json"
    
    payload = {
        "date": today_str,
        "generated_at": dt.datetime.now().isoformat(timespec="seconds"),
        "injected_feedback": injected,
    }
    out_file.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    logger.info("[daily-feedback] Saved feedback audit to %s", out_file)
    return out_file
