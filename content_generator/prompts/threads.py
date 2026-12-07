"""Threads post prompt — snappy, conversation-starting, native micro-content."""
from content_generator.prompts.brand import brand_block


def _build_base(angle: tuple, avoid: str = "", day: int = 0) -> str:
    from content_generator.core.product_truth import ultra_blend_feature_prompt
    from content_generator.rotation import PRODUCTS, pick
    featured_rule = ultra_blend_feature_prompt(str(pick(PRODUCTS, day)))
    extra = f"\n{featured_rule}\n" if featured_rule else ""
    return f"""{brand_block()}

Generate ONE ultra-viral, conversation-starting, follower-converting Threads post. Return a single JSON object.

{avoid}
{extra}

KNOWLEDGE ANGLE: [{angle[0]}] — {angle[1]}

NATIVE THREADS ARCHITECTURE (OPTIMIZED FOR REPLIES, QUOTES & FOLLOWS):
1. CONVERSATION HOOK: Raw observation or contrarian stance that sparks immediate mental reaction (e.g. 'Unpopular opinion: most bitter instant coffee is just water that was too hot.').
2. UNVARNISHED INSIGHT: 1-2 punchy lines breaking down the reality (dose per cup, or 85°C extraction). Name the jar in the first lines and answer the hook before the CTA. Freeze-drying may be explained only when the linked jar is Purica or Purista (or Variety Box / Gourmet Duo Mini). Bold is agglomerated pure coffee. You must not call Bold freeze-dried. Do not name a process for Ultra Blend. A freeze-dried vs agglomerated comparison may link Bold for the agglomerated side only. Never attack chicory or other brands. Never write the word fully. Stay under 480 characters.
3. DISCUSSION SPARK: Prompt an effortless reply or quote ('Check the ingredient panel on your kitchen jar right now — what does it list?', 'Agree or disagree?').
4. CLOSE: Invite a reply with a concrete check (read the jar in front of you). Never knock other brands or 'Big Coffee'.

PLATFORM RULES (STRICT):
- Total length MUST BE UNDER 480 CHARACTERS.
- FORBID COMPETITOR-KNOCKING: Do not use speculative competitor attacks or hedging phrases ('might be', 'other brands cut', 'most brands secretly'). Speak only about Purity Beans' own processes and verifiable label facts.
- ULTRA BLEND DISCLOSURE: Ultra Blend is 80% Arabica and 20% chicory (never call it pure). Disclose this honestly for traditional South Indian filter-style coffee lovers; never attack chicory or treat it as a filler attack.
- LAYOUT: the CONVERSATION HOOK alone on the first line, then a blank line, then the insight that ANSWERS it (a concrete fact, check, comparison or action), then the discussion spark. Never one run-on paragraph.
- One p3online.in link with a dated utm_campaign, and no other links.
- 0 or 1 hashtag only (optional #PurityBeans). Never a hashtag block.
- Short, confident, conversational hook on the first line. Never hedge ("might be", "unpopular opinion", "did you know").
- Never knock competitors or "Big Coffee". Never write bean/beans except the brand name Purity Beans.
- Raw, witty, insider perspective. Zero corporate pitch.
- Optional subtle brand signature only if natural (e.g., '— Hiten Jain / Purity Beans').

{{
  "angle": "{angle[0]}",
  "text": "Your sharp, conversational viral thread under 480 characters ending with a discussion prompt and follower reason."
}}"""


_ARTICLE_KEYS = ("blog_post", "sections", "introduction", "slides", "frames", "scenes")


def regeneration_prompt(piece: dict, feedback: str, threshold: float, brand: str,
                        from_scratch: bool = False) -> str:
    """Native Threads regen. The model must return text, not another platform's pack."""
    featured = (piece or {}).get("featured_product") or "the featured Purity Beans jar"
    from content_generator.core.product_truth import ultra_blend_feature_prompt
    featured_rule = ultra_blend_feature_prompt(str(featured if featured != "the featured Purity Beans jar" else ""))
    reasons = " ".join(str(feedback or "").split())[:600]
    source = ""
    if not from_scratch and isinstance(piece, dict):
        text = str(piece.get("text") or piece.get("body") or "").strip()
        if text:
            source = "ORIGINAL TEXT (rewrite it; stay under 480 characters):\n" + text[:480] + "\n\n"
    return (
        f"{brand}\n\n"
        f"TASK: Write a native Threads post for {featured}. "
        f"It must pass an editorial score of {threshold}.\n"
        f"{(featured_rule + chr(10)) if featured_rule else ''}"
        f"{source}"
        f"REJECTION TO FIX:\n{reasons}\n"
        "This is a Threads post, not a blog, a reel, or a Facebook article. "
        "Do not write an introduction, sections, slides, frames, or scenes. "
        'Return ONE JSON object with exactly this key: ["text"]. '
        "text is under 480 characters. Put the hook alone on the first line, then a blank line, "
        "then the payoff that answers the hook, then one reply prompt. "
        "Name the jar. One dated p3online.in link. At most one hashtag. Confident hook, no hedging, no knocking competitors. "
        "Do not include an editorial_score. Return ONLY the JSON object."
    )


def accept_threads_regen(improved: dict, original: dict | None = None) -> dict | None:
    """Keep a short native post. An article pack or an over-long line is not stored."""
    if not isinstance(improved, dict) or any(key in improved for key in _ARTICLE_KEYS):
        return None
    text = ""
    for key in ("text", "body", "content"):
        value = improved.get(key)
        if isinstance(value, str) and value.strip():
            text = value.strip()
            break
    if not text:
        nested = improved.get("threads_post")
        if isinstance(nested, str):
            text = nested.strip()
    if len(text) < 20:
        return None
    if len(text) > 480:
        window = text[:480]
        end = max(window.rfind("."), window.rfind("!"), window.rfind("?"))
        if end < 40:
            return None
        text = window[: end + 1].strip()
    if len(text) > 480 or len(text) < 20:
        return None
    merged = dict(improved)
    merged["text"] = text
    if isinstance(original, dict):
        for key in ("featured_product", "objective", "primary_cta", "success_metric", "day_number", "type", "regen_round"):
            if key not in merged and key in original:
                merged[key] = original[key]
    return merged


def build(angle: tuple, avoid: str = "", day: int = 0) -> str:
    """Native prompt plus this piece's obstacle lessons and measured post outcomes."""
    from content_generator.prompts.piece_craft import lessons_block
    prompt = _build_base(angle, avoid, day)
    extra = lessons_block("threads_post")
    return prompt + ("\n\n" + extra if extra else "")
