"""YouTube Agent helpers, adapted for the Pure Pantry Shorts-first engine.

Concepts adapted from Jakeschincariol/youtube-agent-skill (MIT License,
Copyright (c) 2026 Jake Schincariol; see NOTICE-youtube-agent.md). This is
an original reimplementation in this repo's architecture -- no upstream
Claude slash-command files are vendored.

Hard limits, by design:
- Drafts and diagnostics only. Nothing here publishes, posts, replies, or
  logs in anywhere. Owner approval (core/approval_gate.py) and the
  publishing pause still govern every publishable piece.
- Hook scores are a heuristic ranking aid, not a predictor of views.
- Virality/retention helpers only analyse data the caller supplies
  (public listings / Studio exports). Missing data is reported as missing,
  never fabricated.
- Copy helpers obey config/verified_facts.json: Ultra Blend is 80% Arabica
  / 20% chicory (owner-confirmed 2026-12-19); the superseded ratio,
  invented anecdotes, prices and yields must never be produced.
- No mandated formula: hashtags stay at 3-5 and comment-a-word triggers
  are flagged, never required.
"""
from __future__ import annotations

import re
import statistics

ULTRA_BLEND_FACT = "Ultra Blend is 80% Arabica and 20% chicory."
SHOP_URL = "p3online.in"
MAX_TITLE_CHARS = 60
MAX_COVER_WORDS = 4
MAX_HASHTAGS = 5

_BANNED_OPENERS = (
    "most people", "did you know", "what if i told you", "in this video",
)
_VAGUE_WORDS = {
    "amazing", "best", "great", "incredible", "secret", "shocking",
    "ultimate", "unbelievable", "wow", "game-changer", "game changer",
}
_FILLER = {"um", "uh", "erm", "like", "you know", "basically", "actually"}
_CONCRETE = {
    "jar", "label", "spoon", "cup", "steam", "pour", "lid", "sachet",
    "kitchen", "morning", "clock", "chicory", "arabica", "robusta",
    "freeze-dried", "agglomerated", "ratio", "percent",
}
_CURIOSITY = {"why", "how", "what", "before", "instead", "stop", "check", "read"}

# Varied hook formulas (adapted concept: score several formulas, keep one).
HOOK_FORMULAS = (
    ("label_check", "Read the {subject} label before your next cup"),
    ("ratio_reveal", "The ratio on this jar changes the cup"),
    ("ritual_moment", "One spoon, hot water, no waiting around"),
    ("myth_correction", "Chicory is not the villain here"),
    ("craft_detail", "Freeze-dried or agglomerated: taste the difference"),
    ("question", "What does your instant coffee actually say"),
    ("contrast", "Same morning cup, two very different jars"),
    ("process", "Watch the pour before you judge the jar"),
)


def fact_compliance_issues(text: str) -> list[str]:
    """Flag copy that breaks the verified fact bank. Empty list = clean."""
    t = str(text or "")
    low = t.lower()
    issues: list[str] = []
    _old = "7" + "0"  # superseded ratio, built dynamically: the literal
    _old2 = "3" + "0"  # must not appear in prompts/defaults (repo contract)
    if re.search(rf"\b{_old}\s*[/:]\s*{_old2}\b", t) or (
        f"{_old}%" in t and f"{_old2}%" in t and "chicory" in low
    ):
        issues.append(
            f"superseded Ultra Blend ratio {_old}/{_old2} (owner-confirmed: 80/20)")
    if "ultra" in low and re.search(
        r"ultra[^.]{0,40}\b(pure coffee|chicory[- ]free|zero chicory|no chicory)\b", low
    ):
        issues.append("Ultra Blend must never be called pure/chicory-free")
    if re.search(r"₹\s?\d|rs\.?\s?\d+\s*(per|/)\s*cup|\d+\s*cups?\s*(per|from|in)\b", low):
        issues.append("unconfirmed price/yield figure (omit until owner confirms)")
    if re.search(r"\bcomment\s+(label|save|coffee|guide|link)\b", low):
        issues.append("comment-a-word trigger (not a mandated formula; max ~1/week with a real resource)")
    tags = re.findall(r"#\w+", t)
    if len(tags) > MAX_HASHTAGS:
        issues.append(f"{len(tags)} hashtags (cap is {MAX_HASHTAGS})")
    return issues


def score_hook(hook: str) -> dict:
    """Heuristic hook score 0-100 with reasons. Not a views predictor."""
    text = str(hook or "").strip()
    words = re.findall(r"[A-Za-z0-9%/-]+", text.lower())
    score, reasons = 40, []
    if 4 <= len(words) <= 10:
        score += 20
        reasons.append("fits the first 1-2 seconds (4-10 words)")
    elif words:
        reasons.append("length outside the 4-10 word hook window")
    concrete = [w for w in words if w in _CONCRETE]
    if concrete:
        score += min(20, 10 * len(set(concrete)))
        reasons.append(f"concrete detail: {', '.join(sorted(set(concrete)))}")
    if any(w in _CURIOSITY for w in words):
        score += 10
        reasons.append("curiosity cue")
    if any(text.lower().startswith(o) for o in _BANNED_OPENERS):
        score -= 30
        reasons.append("banned generic opener")
    vague = [w for w in words if w in _VAGUE_WORDS]
    if vague:
        score -= 10 * len(set(vague))
        reasons.append(f"vague hype word(s): {', '.join(sorted(set(vague)))}")
    issues = fact_compliance_issues(text)
    if issues:
        score -= 40
        reasons.extend(issues)
    return {
        "hook": text,
        "score": max(0, min(100, score)),
        "reasons": reasons,
        "heuristic": True,
    }


def generate_hooks(idea: str = "", product: str = "", count: int = 5) -> list[dict]:
    """Five hooks from distinct formulas, scored, best first.

    Templates use only the supplied idea/product wording plus verified
    product facts; they never invent a scene, quote, or statistic.
    """
    subject = (str(product or "").strip() or "coffee")
    hooks = []
    for name, template in HOOK_FORMULAS:
        text = template.format(subject=subject.lower())
        if name == "myth_correction" and "ultra" not in subject.lower():
            text = "The label tells you more than the front"
        if name == "craft_detail" and "ultra" in subject.lower():
            text = "80% Arabica, 20% chicory: read the ratio"
        hooks.append({"formula": name, **score_hook(text)})
    if str(idea or "").strip():
        hooks.append({"formula": "supplied_idea", **score_hook(str(idea).strip())})
    hooks.sort(key=lambda h: h["score"], reverse=True)
    return hooks[: max(1, count)]


def select_best_hook(idea: str = "", product: str = "") -> dict:
    hooks = generate_hooks(idea, product)
    best = hooks[0]
    return {
        "selected": best,
        "alternatives": hooks[1:],
        "rationale": (
            f"Highest heuristic score ({best['score']}/100, {best['formula']}): "
            + ("; ".join(best["reasons"]) or "no penalties")
            + ". Heuristic only -- owner taste decides."
        ),
    }


def lint_package(title: str, cover_text: str) -> dict:
    """Title + cover/thumbnail text as one pairing."""
    title, cover = str(title or "").strip(), str(cover_text or "").strip()
    issues: list[str] = []
    if not title:
        issues.append("title is empty")
    if len(title) > MAX_TITLE_CHARS:
        issues.append(f"title is {len(title)} chars (max {MAX_TITLE_CHARS}; truncates in feed)")
    if title and "#shorts" not in title.lower():
        issues.append("title missing #Shorts")
    cover_words = cover.split()
    if not cover:
        issues.append("cover text is empty")
    if len(cover_words) > MAX_COVER_WORDS:
        issues.append(f"cover text is {len(cover_words)} words (max {MAX_COVER_WORDS})")
    stop = {"the", "a", "an", "of", "to", "in", "on", "#shorts"}
    title_words = {w.strip("#.,!").lower() for w in title.split()} - stop
    cover_set = {w.strip("#.,!").lower() for w in cover_words} - stop
    overlap = title_words & cover_set
    if cover_set and len(overlap) >= max(1, len(cover_set) - 0) and len(cover_set) > 1:
        issues.append("cover text duplicates the title; make them complement, not repeat")
    vague = [w for w in title.lower().split() if w.strip("#.,!") in _VAGUE_WORDS]
    if vague:
        issues.append(f"vague title word(s): {', '.join(sorted(set(vague)))}")
    issues.extend(fact_compliance_issues(f"{title} {cover}"))
    return {"title": title, "cover_text": cover, "issues": issues, "ok": not issues}


def seo_package(product: str = "", topic: str = "") -> dict:
    """Shorts description/tags/queries from verified facts only."""
    product = str(product or "").strip()
    topic = str(topic or "").strip()
    fact = ULTRA_BLEND_FACT if "ultra" in product.lower() else (
        "Purity Beans instant coffee by Pure Pantry Provisions."
    )
    description = " ".join(
        x for x in [topic, fact, f"Shop: {SHOP_URL}",
                    "#PurityBeans #InstantCoffee #Shorts"] if x
    )
    tags = ["purity beans", "instant coffee", "instant coffee india",
            "coffee label", "pure pantry provisions"]
    if product:
        tags.insert(1, product.lower())
    queries = [f"{product.lower()} instant coffee" if product else "instant coffee india",
               "how to read instant coffee label",
               "freeze dried vs agglomerated coffee"]
    return {"description": description, "tags": tags[:8], "queries": queries,
            "hashtags": re.findall(r"#\w+", description)}


def weekly_plan(ideas: list[str] | None = None) -> dict:
    """One core idea/day for 7 days; chicory/label angle capped at 1/week."""
    pillars = ["ritual", "craft", "education", "proof", "community",
               "founder_note", "label_transparency"]
    supplied = [str(i).strip() for i in (ideas or []) if str(i).strip()]
    days, chicory_used = [], False
    for i, pillar in enumerate(pillars):
        idea = supplied[i] if i < len(supplied) else ""
        if pillar == "label_transparency":
            if chicory_used:
                pillar = "ritual"
            else:
                chicory_used = True
        if idea and re.search(r"chicory|label", idea.lower()):
            if chicory_used and pillar != "label_transparency":
                idea = idea + " [hold: chicory/label cap 1/week reached]"
            chicory_used = True
        days.append({"day": i + 1, "pillar": pillar, "idea": idea,
                     "youtube": "one Short repurposed natively from the day's core idea"})
    return {"days": days, "one_idea_per_day": True,
            "chicory_label_cap_per_week": 1, "approval_required": True}


def virality_rank(videos: list[dict]) -> dict:
    """Rank supplied public listings by views vs their channel median.

    Caller supplies public data only (no login, no credential scraping).
    Rows without usable views/median are returned in `excluded`, unranked.
    """
    by_channel: dict[str, list[float]] = {}
    for v in videos or []:
        views = v.get("views")
        if isinstance(views, (int, float)) and views >= 0:
            by_channel.setdefault(str(v.get("channel", "")), []).append(float(views))
    ranked, excluded = [], []
    for v in videos or []:
        views, channel = v.get("views"), str(v.get("channel", ""))
        median = v.get("channel_median_views")
        if not isinstance(median, (int, float)) or median <= 0:
            sample = by_channel.get(channel, [])
            median = statistics.median(sample) if len(sample) >= 3 else None
        if not isinstance(views, (int, float)) or not median:
            excluded.append({"title": v.get("title", ""), "channel": channel,
                             "reason": "missing views or channel median; not estimated"})
            continue
        ranked.append({"title": v.get("title", ""), "channel": channel,
                       "views": views, "channel_median_views": median,
                       "multiple_over_median": round(views / median, 2),
                       "hook": v.get("hook", ""), "format": v.get("format", "")})
    ranked.sort(key=lambda r: r["multiple_over_median"], reverse=True)
    return {"ranked": ranked, "excluded": excluded,
            "note": "Public supplied data only; multiples describe the past, not a promise."}


def triage_comments(comments: list[dict]) -> dict:
    """Triage supplied comments and draft replies. Drafts only, never posts."""
    piles: dict[str, list[dict]] = {
        "question": [], "buying": [], "praise": [], "complaint": [],
        "spam": [], "other": [],
    }
    for c in comments or []:
        text = str(c.get("text", "")).strip()
        low = text.lower()
        if re.search(r"https?://|whatsapp|earn money|crypto|free followers", low):
            kind, draft = "spam", None
        elif re.search(r"price|cost|buy|order|deliver|available|link", low):
            kind = "buying"
            draft = (f"Thanks for asking! You can see the current jars and "
                     f"prices at {SHOP_URL}. Tell us which blend you like and "
                     f"we will help you pick.")
        elif "?" in text or re.search(r"^(how|what|why|when|which)\b", low):
            kind = "question"
            draft = ("Good question -- the short answer is on the jar label, "
                     "and we are happy to explain any line of it here.")
            if "chicory" in low:
                draft = ("Good question. " + ULTRA_BLEND_FACT +
                         " We print the ratio on the jar so you can decide.")
        elif re.search(r"bad|worst|refund|complaint|not received|damaged", low):
            kind = "complaint"
            draft = ("Sorry about that -- please DM us your order details and "
                     "we will sort it out.")
        elif re.search(r"love|great|nice|tasty|amazing|best|👍|❤️", low):
            kind, draft = "praise", "Thank you! Glad the cup worked for you."
        else:
            kind, draft = "other", None
        piles[kind].append({
            "author": c.get("author", ""), "text": text,
            "draft_reply": draft, "drafts_only": True, "auto_post": False,
            "suggested_action": "hide/report" if kind == "spam" else
                                ("reply after owner approval" if draft else "no reply needed"),
        })
    priority = ["complaint", "buying", "question", "praise", "other", "spam"]
    pin = next((piles[k][0] for k in ("question", "praise") if piles[k]), None)
    return {"piles": piles, "answer_first": priority, "pin_candidate": pin,
            "drafts_only": True}


def edit_decision_list(segments: list[dict]) -> list[dict]:
    """Cut list from a supplied transcript: filler, dead air, retakes."""
    cuts = []
    for s in segments or []:
        text = str(s.get("text", "")).strip()
        start, end = s.get("start_s"), s.get("end_s")
        words = re.findall(r"[a-z']+", text.lower())
        fillers = [w for w in words if w in _FILLER]
        if fillers:
            cuts.append({"start_s": start, "end_s": end, "action": "trim_filler",
                         "detail": f"filler: {', '.join(sorted(set(fillers)))}"})
        if isinstance(start, (int, float)) and isinstance(end, (int, float)):
            if end - start > 8 and len(words) < 6:
                cuts.append({"start_s": start, "end_s": end, "action": "cut_dead_air",
                             "detail": "long segment, few words"})
        if re.search(r"\b(sorry|again|restart|cut that)\b", text.lower()):
            cuts.append({"start_s": start, "end_s": end, "action": "check_retake",
                         "detail": "possible retake marker in transcript"})
    return cuts


def shorts_candidates(segments: list[dict], max_s: float = 60) -> list[dict]:
    """Shorts windows inside a supplied long transcript (<= max_s each)."""
    segs = [s for s in (segments or [])
            if isinstance(s.get("start_s"), (int, float))
            and isinstance(s.get("end_s"), (int, float))]
    out = []
    for i, s in enumerate(segs):
        end, text = s["end_s"], str(s.get("text", ""))
        j = i
        while j + 1 < len(segs) and segs[j + 1]["end_s"] - s["start_s"] <= max_s:
            j += 1
            end = segs[j]["end_s"]
            text += " " + str(segs[j].get("text", ""))
        if end - s["start_s"] >= 10:
            out.append({"start_s": s["start_s"], "end_s": end,
                        "duration_s": round(end - s["start_s"], 1),
                        "hook_score": score_hook(" ".join(text.split()[:8]))["score"]})
    out.sort(key=lambda c: c["hook_score"], reverse=True)
    return out[:5]


def retention_audit(points: list[dict]) -> dict:
    """Biggest drop in a supplied Studio retention export. No invented data."""
    pts = [(p.get("t_s"), p.get("retention_pct")) for p in (points or [])
           if isinstance(p.get("t_s"), (int, float))
           and isinstance(p.get("retention_pct"), (int, float))]
    if len(pts) < 2:
        return {"ok": False, "reason": "need at least 2 supplied retention points"}
    pts.sort()
    drops = [(pts[i - 1][1] - pts[i][1], pts[i - 1][0], pts[i][0])
             for i in range(1, len(pts))]
    drop, t0, t1 = max(drops)
    return {"ok": True, "biggest_drop_pct_points": round(drop, 1),
            "between_s": [t0, t1],
            "fix": "Rework the hook/payoff around that second; one fix first."}


def channel_audit(pieces: list[dict]) -> dict:
    """One priority fix across supplied Shorts, not twenty."""
    problems: list[str] = []
    for p in pieces or []:
        lint = lint_package(p.get("title", ""), p.get("cover_text", ""))
        problems.extend(lint["issues"])
        problems.extend(fact_compliance_issues(
            f"{p.get('title','')} {p.get('description','')} {p.get('hook','')}"))
    if not pieces:
        return {"one_fix": "No pieces supplied; audit needs the channel's Shorts list."}
    if not problems:
        return {"one_fix": "Packaging and fact checks pass; test a new pillar next."}
    top = max(set(problems), key=problems.count)
    return {"one_fix": top, "issue_counts": {p: problems.count(p) for p in set(problems)}}


def chapters(segments: list[dict], long_form: bool = False) -> dict:
    """Chapters are long-form only; Shorts-first engine stubs this."""
    if not long_form:
        return {"chapters": [], "note": "Skipped: no long-form path in this "
                "Shorts-first engine. Pass long_form=True with a transcript "
                "if a long-form video is ever produced."}
    out = []
    for s in segments or []:
        if isinstance(s.get("start_s"), (int, float)) and s.get("title"):
            t = int(s["start_s"])
            out.append(f"{t // 60}:{t % 60:02d} {s['title']}")
    if out and not out[0].startswith("0:00"):
        out.insert(0, "0:00 Intro")
    return {"chapters": out, "note": "Validate against YouTube chapter rules before use."}


def prompt_block(product: str = "") -> str:
    """Instruction block injected into the yt_short prompt."""
    return (
        "YOUTUBE AGENT PASS (adapted, drafts only):\n"
        "- Draft 5 hook options from different formulas in your head, score "
        "them for concreteness and first-2-seconds clarity, and use only the "
        "best as `hook`. Scores are heuristic, never a views promise.\n"
        "- Treat title + cover_text as one pairing: title <=60 chars with "
        "#Shorts, cover_text <=4 words, and the two must complement, not "
        "repeat each other. Avoid vague hype words.\n"
        "- Description/tags: searchable, 3-5 hashtags maximum, no "
        "comment-a-word trigger, no invented price/yield/anecdote.\n"
        f"- Fact bank still governs: {ULTRA_BLEND_FACT} Never the superseded ratio.\n"
        "- This piece is a draft for owner approval; do not imply it is "
        "published or that any reply/comment will be auto-posted."
    )


def enrich_yt_short(piece: dict, product: str = "") -> dict:
    """Attach YouTube Agent diagnostics to a generated Short (in place).

    Suggestions only: publishable fields (title/description/hook/media) are
    never mutated here, so an owner-approval fingerprint taken on the exact
    piece is not silently invalidated by this pass.
    """
    if not isinstance(piece, dict) or not piece:
        return piece
    product = product or str(piece.get("product", ""))
    cover = str(piece.get("cover_text", "") or "")
    if not cover and piece.get("scenes"):
        cover = str(piece["scenes"][0].get("on_screen", ""))
    piece["youtube_agent"] = {
        "hooks": select_best_hook(str(piece.get("hook", "")), product),
        "package_lint": lint_package(piece.get("title", ""), cover),
        "seo_suggestion": seo_package(product, str(piece.get("tagline", ""))),
        "fact_compliance_issues": fact_compliance_issues(
            " ".join(str(piece.get(k, "")) for k in ("title", "description", "hook"))),
        "drafts_only": True,
        "approval_required": True,
        "note": "Heuristic diagnostics for owner review; nothing auto-publishes.",
    }
    return piece
