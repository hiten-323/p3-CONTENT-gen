"""4-part Instagram Story sequence prompt."""
from content_generator.core import price_truth as _PT
from content_generator.prompts.brand import brand_block
from content_generator.rotation import WEBSITE_URL, get_todays_viral_idea


# Total words allowed across every on-screen field of one Story frame. The
# Instagram-native gate (creative/instagram_quality_gate.inspect_copy, story
# surface) holds a frame above 34 words / 220 characters; 24 leaves room for the
# brand-fact line that daily._ensure_story_brand_fact may append.
STORY_TOTAL_ONSCREEN_WORDS = 24


def _build_base(day: int = 0) -> str:
    # Story + YouTube Short share ONE companion concept (same video is reused
    # for both). Offset keeps it DISTINCT from today's reels.
    companion = get_todays_viral_idea(day + 15)

    prices = _PT.prompt_block()
    return f"""{brand_block()}

{prices}

STORY FORMAT (STRICT):
- Minimal on-screen text: headline 2-4 words, subtext max 8 words. No dense paragraphs on the frame.
- Real product photo of today's jar only. Never an AI-invented or generic jar.
- Single link (link sticker / on-frame URL) with a dated UTM campaign. No second link.
- No prices on any frame unless they are an exact live Shopify figure from the list above. Never invent a ₹ amount (including monthly spend). Prefer omitting prices.
- No hashtags, no "comment" or "reply" CTAs.
- Never write bean/beans (except the brand name Purity Beans), a hundred-percent claim (no "100" followed by a percent sign), fresh, lab tested, or single-origin.


Generate ONE 4-story Instagram Story sequence for Purity Beans. Return a single JSON object.

COMPANION CONCEPT (shared with today's YouTube Short — the same vertical video
is posted to both): {companion}
ON-CANVAS WORD CAP: Every frame headline, subtext, body or question on-screen must be concise (<= 12 words per frame) to fit vertical mobile screens without clutter.
TOTAL ON-SCREEN WORD CAP: Add up ALL text that appears on one Story frame (headline + subtext + poll question + option_a + option_b + body). The total must be at most {STORY_TOTAL_ONSCREEN_WORDS} words. The mobile gate holds a Story above 34 words or 220 characters on canvas, so count every field before you answer. Prefer omitting prices on the frame.
STORY PRICES: If a price appears, it must be one of the LIVE SHOPIFY PRICES listed above and below. Struck-through / compare-at / old MRP figures are not live prices. Never copy a ₹ amount from obstacle lessons or older feedback.
IMPORTANT: This concept is deliberately DIFFERENT from today's Instagram Reels.
Do not reuse the reels' hooks or angles.

{{
  "story_1": {{
    "type": "poll",
    "headline": "2-4 WORDS ALL CAPS — pattern interrupt. E.g. THIS OR THAT / HOT TAKE / REAL TALK. If comparing processes, MUST name the product with each process: e.g. 'PURISTA: FREEZE-DRIED VS BOLD: AGGLOMERATED'. Never mention agglomerated without naming Bold, or freeze-dried without naming Purica/Purista.",
    "subtext": "Context line — max 8 words",
    "poll_question": "Max 10 words — polarising, instantly answerable. Always name the product with each process if asking about methods (e.g. 'Purista: freeze-dried vs Bold: agglomerated').",
    "option_a": "Max 4 words — e.g. 'Bold: Agglomerated'",
    "option_b": "Max 4 words — e.g. 'Purista: Freeze-dried'"
  }},
  "story_2": {{
    "type": "bts",
    "badge": "BEHIND THE SCENES",
    "headline": "Max 12 words — raw sourcing fact or industry truth. Unscripted feel.",
    "body": "One short line (max 12 words). No prices, no hashtags, no comment CTA.",
    "screenshot_hook": "The one fact that makes them screenshot and share"
  }},
  "story_3": {{
    "type": "clean_truth",
    "headline": "THE INGREDIENT TRUTH",
    f"fact": "Verifiable coffee truth. Freeze-dried is only Purica and Purista. Agglomerated is Bold (Prima is out of stock — do not promote it). Do not name a process for Ultra Blend. On Ultra Blend days only, at least {_PT.ultra('cups')} cups per 100g jar is allowed. ZERO fabrication: NEVER invent fake customer counts, fake DMs, or synthetic handles.",
    "sticker_prompt": "Interactive quiz or emoji slider sticker for audience engagement"
  }},
  "story_4": {{
    "type": "cta",
    "headline": "Max 10 words — low-pressure value question",
    "reply_keyword": "1-2 WORDS ALL CAPS",
    "offer": "What they get on reply — specific and immediate. Max 15 words.",
    "question_sticker": "Fun easy question for the sticker — one-sentence answer",
    "link": "the single p3online.in URL with a dated utm_campaign — no other links"
  }}
}}"""


# Instagram-native V2 rules (shared growth/creative contract)
from content_generator.prompts.instagram_native import INSTAGRAM_NATIVE_RULES


def build(day: int = 0) -> str:
    """Native prompt plus this piece's obstacle lessons and measured post outcomes."""
    from content_generator.prompts.piece_craft import lessons_block
    prompt = _build_base(day)
    extra = lessons_block("stories")
    if extra:
        # Lessons quote older judge feedback that can contain retired prices
        # (e.g. the Bold compare-at figures). Scrub any ₹ amount that is not a
        # live Shopify price before it reaches the Story writer.
        try:
            extra = _PT.repair_unverified_prices(extra)
        except Exception:
            pass
        prompt += "\n\n" + extra
    # Live prices again at the end, after the lessons, so the last price list
    # the writer reads is the live one.
    prompt += "\n\n" + _PT.prompt_block()
    return prompt
