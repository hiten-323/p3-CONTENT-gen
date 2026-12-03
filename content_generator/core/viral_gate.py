"""Pre-publish VIRAL POTENTIAL gate (LLM-scored, 9.0 pass mark, per platform/format).

Builds on the existing growth framework (core/growth_engine.py, core/viral_readiness.py,
prompts/growth_engine). Those stay as they are; this adds a free-LLM judge, routed through
providers/llm_router (label "viral_<piece>", so provider_budget rotation applies).

Order in the editorial loop (scheduler/daily.py): schema -> copy/claim gate -> editorial 8.0
-> THIS gate. It only scores pieces that already passed every honesty rule, and its own
honesty screen hard-fails fabricated urgency, reviews, metrics or health claims. Virality
never overrides honesty: a piece cannot pass here by adding anything the copy gate forbids.

A failing piece goes back into the mandatory regeneration ladder with this gate's feedback
plus a different hook template, then is rescored. PASS_MARK is never lowered.
"""
from __future__ import annotations

import datetime as _dt
import json
import logging
import os
import re

logger = logging.getLogger(__name__)

PASS_MARK = 9.0  # never lowered; raised from 8.0 on 2026-11-14

DIMENSIONS = {
    "hook": "first 1-2 seconds / first line stops the scroll (pattern interrupt, specific, not generic)",
    "curiosity_gap": "open loop or curiosity gap that is paid off inside the piece",
    "relatability": "emotional pull from Indian coffee life: the morning ritual, the office cup, filter-coffee homes, chai-vs-coffee households",
    "shareability": "save/share value: a usable tip, a myth-buster, a 'send this to a coffee lover' reason",
    "comment_trigger": "a real question or this-or-that that invites a comment",
    "format_fit": "native format mechanics for this platform (see FORMAT RULES)",
    "follow_cta": "a clear reason + CTA to follow @purepantryprovisions",
}

FORMAT_RULES = {
    "reel": "cut/new on-screen beat every 1-2s, hook in frame 1, ending that loops back into the opening",
    "yt_short": "hook in the first second, 3-beat pace, loopable ending, title that opens a loop",
    "carousel": "slide-1 promise, swipe tension on every slide (each slide teases the next), save-worthy final slide",
    "instagram_post": "one bold idea, caption first line works as a headline, save/share reason",
    "story": "one idea per frame, tap-forward tension, interactive prompt (poll/question/this-or-that)",
    "threads_post": "a confident hot take or contrarian-but-true opener that invites replies",
    "linkedin_post": "founder story: first line hook, a real lesson from building the brand, a question to the network",
    "facebook_post": "conversational, relatable household angle, a question that is easy to answer",
    "blog_post": "title and first paragraph open a loop, scannable useful answers, a shareable takeaway",
}

LABEL_FORMAT = {
    "reel_1": "reel", "reel_2": "reel", "growth_reel": "reel", "growth_reel_fb": "reel",
    "yt_short": "yt_short", "evening_yt_short": "yt_short",
    "carousel": "carousel", "instagram_post": "instagram_post", "story": "story",
    "instagram_story": "story", "stories": "story", "threads_post": "threads_post",
    "linkedin_post": "linkedin_post", "facebook_post": "facebook_post", "blog_post": "blog_post",
}

# Proven hook templates per format. Filled only with verified facts; never with invented numbers.
HOOK_TEMPLATES = {
    "reel": [
        "Stop stirring your coffee like this ↓ (pattern interrupt + fix)",
        "POV: it's 9:40 at the office and the cup actually tastes good",
        "The back of this jar lists <one real, specific label fact>",
        "You've been making instant coffee wrong. Here's the 30-second fix",
        "Freeze-dried vs spray-dried: watch what happens in hot water",
    ],
    "yt_short": [
        "One spoon, 85°C water, wait 30 seconds. Watch.",
        "The coffee mistake almost every Indian kitchen makes",
        "What's actually inside this jar? Let's read it",
    ],
    "carousel": [
        "5 coffee myths your office still believes (swipe → #3 surprises everyone)",
        "Save this: the 4-step cup that tastes like a café's",
        "Which coffee person are you? Swipe to find your jar",
    ],
    "instagram_post": [
        "Unpopular opinion: the best cup of the day is the 4 PM one",
        "Send this to the friend who drinks 3 cups before lunch",
        "Black, milky or smooth blend? Pick one ↓",
    ],
    "story": [
        "Quick poll: filter coffee or instant on a weekday?",
        "Tap → the 30-second trick for a better morning cup",
        "This or that: strong & black / smooth with milk",
    ],
    "threads_post": [
        "Hot take: most people never taste their coffee, they just drink it.",
        "Unpopular opinion: water temperature matters more than the brand.",
        "Things nobody tells you about instant coffee, a thread:",
    ],
    "linkedin_post": [
        "The first jar we sold taught me more than any plan did.",
        "We almost launched with the wrong label. Here's what changed it.",
        "Building a coffee brand from India: one lesson from this week.",
    ],
    "facebook_post": [
        "Who makes the coffee in your house, and who complains about it?",
        "Morning question: how many spoons do you actually use?",
    ],
    "blog_post": [
        "Is instant coffee 'real' coffee? What the label tells you",
        "How to make instant coffee taste like a café cup (tested at home)",
    ],
}

# Founder-confirmed campaign facts. The deadline is the gift-pack line only,
# and only through 2 Nov 2026. Other urgency stays a hard fail.
_CONFIRMED_CODES = ("FREESHIP", "BUNDLE10")
_CONFIRMED_ORDER_BY = re.compile(r"\border by 2 nov\b", re.I)
_ANY_ORDER_BY = re.compile(r"\border\s+by\b", re.I)
_ORDER_BY_UNTIL = _dt.date(2026, 11, 2)

# Fabrication screen: virality must never come from invented urgency, social proof, metrics or health.
_DISHONEST = [
    (re.compile(r"\b(only \d+ (left|jars?|units?)|last chance|ends (tonight|today|in \d+)|hurry|selling out|sold out fast|limited stock|few hours left)\b", re.I), "fabricated urgency"),
    (re.compile(r"\b(\d[\d,.]*\s*(k|lakh|million)?\+?\s*(happy )?(customers|reviews|buyers|followers|orders)|5[- ]star reviews?|rated #?1|india'?s #?1|best[- ]selling|bestseller|\d(\.\d)? ?(stars?|★))\b", re.I), "fabricated reviews/metrics"),
    (re.compile(r"\b(went viral|million views|everyone is switching|\d+% of (people|indians|customers))\b", re.I), "fabricated metrics"),
    (re.compile(r"\b(boosts? (immunity|metabolism)|burns? fat|weight loss|detox|cures? \w+|prevents? (cancer|disease|diabetes|heart)|lowers? (blood|sugar|cholesterol)|anti[- ]?oxidant[- ]rich|healthy heart|doctor[- ]recommended)\b", re.I), "health claim"),
    (re.compile(r"100\s*%", re.I), "'100%' is not allowed (FSSAI)"),
]


def format_for(label: str) -> str:
    return LABEL_FORMAT.get(label, label)


def platform_for(label: str) -> str:
    key = str(label or "").strip().lower()
    if key in {"yt_short", "evening_yt_short"}:
        return "youtube"
    if key == "threads_post":
        return "threads"
    if key == "linkedin_post":
        return "linkedin"
    if key in {"facebook_post", "growth_reel_fb"}:
        return "facebook"
    if key == "blog_post":
        return "shopify"
    if key in {"reel_1", "reel_2", "growth_reel", "carousel", "instagram_post",
               "story", "instagram_story", "stories"}:
        return "instagram"
    return ""


def _format_score(score: float) -> str:
    rendered = f"{score:.1f}" if abs(score - round(score, 1)) < 1e-9 else f"{score:.2f}"
    if rendered.endswith(".0") and score == int(score):
        return str(int(score))
    return rendered


def dimension_breakdown(result: dict) -> str:
    """Per-dimension KEEP / LIFT line. Example: ``hook: 9 [KEEP], shareability: 7 [LIFT TO 9+]``."""
    scores = result.get("scores") if isinstance(result, dict) else None
    if not isinstance(scores, dict) or not scores:
        return ""
    parts = []
    for name in DIMENSIONS:
        if name not in scores:
            continue
        try:
            score = float(scores[name])
        except (TypeError, ValueError):
            continue
        tag = "KEEP" if score >= PASS_MARK else "LIFT TO 9+"
        parts.append(f"{name}: {_format_score(score)} [{tag}]")
    return ", ".join(parts)


def _native_follow(label: str) -> str:
    """Platform CTA the judge and rewriter should ask for. Instagram keeps the handle."""
    return {
        "youtube": "a clear YouTube-native Subscribe CTA ('Subscribe for the next coffee truth')",
        "threads": "a reply prompt native to Threads that names Purity Beans",
        "linkedin": "one B2B question to the professional network, or a business starter pack invitation",
        "facebook": "an easy household question and a follow for the Pure Pantry Provisions page",
        "shopify": "a shop CTA on p3online.in",
    }.get(platform_for(label), "a platform-native follow or subscribe CTA")


def follow_cta_dimension(label: str) -> str:
    """Judge rubric for follow_cta. Instagram keeps the handle; other platforms stay native."""
    if platform_for(label) == "instagram":
        return DIMENSIONS["follow_cta"]
    return _native_follow(label) + " (never an Instagram handle)"


def dimensions_for(label: str) -> dict:
    """Scoring rubric. Non-Instagram pieces are not judged on the Instagram handle."""
    dims = dict(DIMENSIONS)
    dims["follow_cta"] = follow_cta_dimension(label)
    return dims


def cta_instruction(label: str, *, hook: bool = False) -> str:
    if platform_for(label) == "instagram":
        if hook:
            return "a clear follow CTA for @purepantryprovisions"
        return "a clear 'Follow @purepantryprovisions' reason"
    return _native_follow(label)


def native_cta_instruction(label: str) -> str:
    """Rewrite/ladder CTA line. Instagram may name the handle; other platforms must not."""
    if platform_for(label) == "instagram":
        return "Add a comment trigger and a clear 'Follow @purepantryprovisions' reason."
    return (f"Add a comment trigger and {_native_follow(label)}. "
            "Do not tell the audience to follow an Instagram handle.")


def closing_cta(label: str) -> str:
    """Last-line instruction. Instagram keeps the handle; other platforms do not."""
    if platform_for(label) == "instagram":
        closer = "End with 'Follow @purepantryprovisions'."
        if label not in ("instagram_post", "carousel", "growth_reel"):
            closer += " And 'Shop p3online.in'."
        return closer
    closer = {
        "youtube": "End with 'Subscribe for the next coffee truth.'",
        "threads": "End with a reply prompt native to Threads that names Purity Beans.",
        "linkedin": "End with one B2B question to the professional network, or a business starter pack invitation.",
        "facebook": "End with an easy household question and a follow for the Pure Pantry Provisions page.",
        "shopify": "End with one shareable takeaway.",
    }.get(platform_for(label), "End with a platform-native follow or subscribe CTA.")
    if label not in ("instagram_post", "carousel", "growth_reel"):
        closer += " And 'Shop p3online.in'."
    return closer


def _text(piece) -> str:
    try:
        return json.dumps(piece, ensure_ascii=False)
    except Exception:
        return str(piece)


def _piece_day(piece: dict) -> _dt.date:
    for key in ("date", "on", "asset_date", "on_date"):
        raw = str((piece or {}).get(key) or "").strip()[:10]
        try:
            return _dt.date.fromisoformat(raw)
        except ValueError:
            continue
    return _dt.date.today()


def _without_confirmed(text: str, day: _dt.date) -> str:
    """Drop founder-confirmed codes, and the 2 Nov line while it is still open."""
    cleaned = text
    for code in _CONFIRMED_CODES:
        cleaned = re.sub(rf"\buse\s+code\s+{code}\b", " ", cleaned, flags=re.I)
        cleaned = re.sub(rf"\b{code}\b", " ", cleaned, flags=re.I)
    if day <= _ORDER_BY_UNTIL:
        cleaned = _CONFIRMED_ORDER_BY.sub(" ", cleaned)
    return cleaned


def honesty_issues(piece: dict) -> list[str]:
    """Deterministic screen; any hit is a hard fail no matter how 'viral' the piece is."""
    raw = _text({k: v for k, v in (piece or {}).items()
                 if not str(k).startswith(("editorial", "viral", "_")) and k not in ("fallback_ladder",)})
    text = _without_confirmed(raw, _piece_day(piece or {}))
    issues = {why for rx, why in _DISHONEST if rx.search(text)}
    if _ANY_ORDER_BY.search(text):
        issues.add("fabricated urgency")
    return sorted(issues)


def build_prompt(label: str, piece: dict) -> str:
    fmt = format_for(label)
    dims = "\n".join(f"- {k}: {v}" for k, v in dimensions_for(label).items())
    body = _text({k: v for k, v in (piece or {}).items()
                  if not str(k).startswith(("editorial", "viral", "_"))})[:6000]
    if platform_for(label) == "instagram":
        brand = "Purity Beans (Instagram @purepantryprovisions, shop p3online.in)"
    else:
        brand = "Purity Beans (shop p3online.in)"
    return (
        f"You are a strict short-form growth editor for {brand}, "
        "an Indian instant-coffee brand. Score the VIRAL POTENTIAL of this piece honestly; most first drafts score 5-7.\n"
        f"Platform/format: {label} ({fmt}). FORMAT RULES: {FORMAT_RULES.get(fmt, 'platform-native pacing')}\n"
        f"Score each dimension 0-10:\n{dims}\n"
        "Honesty overrides virality: never reward or suggest fake urgency, invented reviews/metrics/follower counts, "
        "health claims, '100%', anti-chicory wording, bean varieties for Bold, or prices not already in the piece.\n"
        f"PIECE JSON:\n{body}\n\n"
        'Return ONLY JSON: {"scores": {<each dimension>: number}, "overall": number, '
        '"weakest": [dimension names], "feedback": "concrete fixes", "better_hook": "one stronger honest opening line"}'
    )


def _num(v):
    try:
        return max(0.0, min(10.0, float(v)))
    except (TypeError, ValueError):
        return None


def _score_map(raw: dict) -> dict:
    """Nested scores win. A flat object that already has the dimension keys counts too."""
    nested = raw.get("scores") if isinstance(raw.get("scores"), dict) else {}
    flat = {k: raw[k] for k in DIMENSIONS if k in raw}
    return {**flat, **nested}


def normalize(raw: dict) -> dict:
    """overall = the LOWER of the model's overall and the dimension mean (no inflation)."""
    raw = raw if isinstance(raw, dict) else {}
    scores = _score_map(raw)
    dims = {k: _num(scores.get(k)) for k in DIMENSIONS}
    missing = [k for k, v in dims.items() if v is None]
    if missing:
        raise ValueError(f"viral score missing dimensions: {missing}")
    mean = sum(dims.values()) / len(dims)
    model_overall = _num(raw.get("overall"))
    overall = round(min(mean, model_overall) if model_overall is not None else mean, 2)
    return {"scores": dims, "overall": overall,
            "weakest": [w for w in (raw.get("weakest") or []) if w in DIMENSIONS] or
                       sorted(dims, key=dims.get)[:2],
            "feedback": str(raw.get("feedback") or "")[:600],
            "better_hook": str(raw.get("better_hook") or "")[:200]}


def enabled() -> bool:
    return os.getenv("VIRAL_GATE", "1").strip().lower() not in ("0", "false", "off")


def evaluate(label: str, piece: dict, *, call=None) -> dict:
    """Returns {"passed", "overall", "scores", "feedback", "honesty", ...}. Fails closed."""
    issues = honesty_issues(piece)
    if issues:
        return {"passed": False, "overall": 0.0, "scores": {}, "honesty": issues, "pass_mark": PASS_MARK,
                "feedback": "HONESTY: remove " + "; ".join(issues) + ". Earn attention with a true, specific hook instead."}
    if call is None:
        from content_generator.providers.llm_router import call as _call
        call = _call
    prompt = build_prompt(label, piece)
    last_error: Exception | None = None
    res = None
    # A truncated judge response is not a verdict on the draft. Retry once,
    # the same way editorial scoring does, before failing closed.
    for _attempt in range(2):
        try:
            res = normalize(call(prompt, label=f"viral_{label}", max_tokens=700))
            break
        except Exception as e:
            last_error = e
            logger.warning("[viral] %s scoring failed: %s", label, e)
            res = None
    if res is None:
        detail = str(last_error or "unknown").strip()[:180]
        message = f"viral_scoring_failed: {type(last_error).__name__}: {detail}" if last_error else "viral_scoring_failed"
        return {"passed": False, "overall": None, "scores": {}, "honesty": [], "pass_mark": PASS_MARK,
                "error": message, "feedback": message}
    res.update(passed=res["overall"] >= PASS_MARK, honesty=[], pass_mark=PASS_MARK)
    return res


def choose_template(label: str, attempt: int = 0) -> str:
    """Choose a measured-safe template, or request a novel pattern from scratch.

    A retirement-store error or an exhausted template pool must never cause a
    measured loser to be offered again. The generator can still create a fresh
    hook without a template; the publish gate judges that draft normally.
    """
    fmt = format_for(label)
    templates = HOOK_TEMPLATES.get(fmt) or HOOK_TEMPLATES["instagram_post"]
    try:
        from content_generator.core import hook_retirement
        active = hook_retirement.active_templates(templates, platform=platform_for(label), fmt=fmt)
    except Exception as e:  # fail closed on reuse; generation can invent a fresh hook
        logger.warning("[viral] retirement filter unavailable for %s: %s", fmt, e)
        active = []
    if not active:
        return ("Create a completely original hook pattern from verified facts; "
                "do not reuse any retired hook or strategy.")
    return active[int(attempt) % len(active)]


def feedback_for(label: str, result: dict, attempt: int = 0) -> str:
    """Regeneration instruction: judge notes plus an active template or novel-pattern direction."""
    fmt = format_for(label)
    tmpl = choose_template(label, attempt)
    weak = ", ".join(result.get("weakest") or [])
    parts = [f"viral: score {result.get('overall')} < {PASS_MARK} (weakest: {weak or 'n/a'})."]
    breakdown = dimension_breakdown(result)
    if breakdown:
        parts.append(
            "Per-dimension scores (keep every dimension already at "
            f"{PASS_MARK:.0f}; lift each score under {PASS_MARK:.0f} to {PASS_MARK:.0f}+): {breakdown}."
        )
    note = str(result.get("feedback") or "").strip()
    if note:
        parts.append(note)
    if result.get("better_hook"):
        parts.append(f"Suggested hook: {result['better_hook']}")
    parts.append(f"Use a DIFFERENT hook and angle from the last draft. Starting point: \"{tmpl}\". "
                 f"Format rules: {FORMAT_RULES.get(fmt, '')}. {native_cta_instruction(label)} "
                 "Never invent urgency, reviews, metrics, health claims, '100%', or prices; never knock chicory.")
    return " ".join(p for p in parts if p)


def hook_block(label: str) -> str:
    fmt = format_for(label)
    templates = HOOK_TEMPLATES.get(fmt)
    if not templates:
        return ""
    try:
        from content_generator.core import hook_retirement
        active = hook_retirement.active_templates(templates, platform=platform_for(label), fmt=fmt)
    except Exception as e:
        logger.warning("[viral] retirement filter unavailable for %s: %s", fmt, e)
        active = []
    if active:
        choices = " | ".join(active)
        lead = "VIRAL HOOK TEMPLATES (pick one, fill only with verified facts, never invented numbers): " + choices
    else:
        lead = ("VIRAL HOOK TEMPLATES: no non-retired templates are available for this format. "
                "Create a completely original hook pattern from verified facts; do not reuse any "
                "retired hook or strategy.")
    cta = native_cta_instruction(label)
    return (lead + f"\nFORMAT MECHANICS: {FORMAT_RULES.get(fmt, '')}. "
            "Include a curiosity gap that pays off, a comment trigger (question or this-or-that), a "
            f"save/share reason. {cta}")
