"""LinkedIn post prompt — high-authority, educational, brand-aware asset."""
from content_generator.prompts.brand import brand_block
from content_generator.rotation import WEBSITE_URL, LINKEDIN_SEO_KEYWORDS

# Best practice: <= 3 relevant tags
HASHTAG_SET = "#OfficeCoffee #OfficePantry #PurityBeans"


def _build_base(angle: tuple, avoid: str, day: int = 0) -> str:
    return f"""{brand_block()}

Generate ONE complete, high-authority, educational LinkedIn post for Purity Beans (Pure Pantry Provisions). Return a single JSON object.

{avoid}

KNOWLEDGE ANGLE: [{angle[0]}] — {angle[1]}

OBJECTIVE & PERSONA:
You are writing in the authentic, deeply knowledgeable voice of Hiten Jain, Founder of Pure Pantry Provisions (makers of Purity Beans).
Your primary mission on LinkedIn is to elevate office coffee culture and B2B pantry standards in India.
You speak directly to founders, HR leaders, office experience managers, and corporate decision-makers who care about employee performance, pantry economics, and honest ingredients.

B2B PANTRY & OFFICE COFFEE PILLARS:
1. Decision-Maker Dilemmas & Office Economics:
   - The ONLY verified per-cup figure: retail Ultra Blend 100g at ₹309 makes at least 66 cups (about ₹5 a cup). Name Ultra Blend in that sentence. No other jar has a confirmed per-cup cost: never state one, never give a ₹ range per cup, never invent café or vending prices.
   - Pantry presentation: clean glass jars on an office counter, one honest label per jar, easy restocking.
   - Bulk supply at factory rates for offices (never say where the factory is).
2. Coffee Craft at the Desk:
   - Process truth: Purica and Purista are freeze-dried; Bold and Prima are agglomerated. Explain what that means for texture and dissolving, without attacking any other brand or method.
   - Brewing: water just off the boil and the right dose for a consistent desk cup. No health, energy, focus, or crash claims.
3. Clean-Label Transparency:
   - Label literacy: what the ingredient line and process on a jar tell a buyer.
   - Ultra Blend ratios: the retail jar on p3online.in is 80% Arabica and 20% chicory; the B2B Ultra Blend 1kg / catalogue pack is 80% Arabica and 20% chicory. Always name which pack you mean. Never call Ultra Blend pure.
4. Executive Routine & Corporate Gifting:
   - Office desk rituals and corporate hampers featuring lead-free glass jars.

CONTENT CONSTRAINTS & COMPLIANCE:
- Hook MUST be 1–2 lines, maximum 200 characters before "...see more" with genuine professional tension or contrarian insight.
- Body length MUST be 120–200 words. Keep it tight, punchy, mobile-readable with bullet points.
- Single B2B CTA only: invite businesses to request a B2B office sample pack or discuss corporate pantry pricing (e.g., "Comment 'PANTRY' or DM us for a B2B office sample pack"). Samples are for businesses only; never offer free samples to consumers and never use the word free.
- NEVER mention any Instagram handle or "follow us" line; LinkedIn has no consumer follow CTA.
- Do NOT include external URLs or website links in the post body (links belong exclusively in the first comment).
- HARD RULE — NO INVENTED ANECDOTES: never write a story, quote, meeting, complaint, request or conversation involving a buyer, retailer, shopkeeper, distributor, co-packer, supplier, customer, café owner, office client, or family member (mother, father, dadi, nani, grandmother, cousin). Do not invent a city, a person, a quote in quotation marks, or a past event such as "we scrapped the print queue". Only use a personal or third-party story the founder has confirmed in writing; otherwise teach the point with checkable product, label and process facts.
- Strict truthfulness: No unverified retail anecdotes, no fabricated co-packer disputes, no knocking competitors, no health claims, no invented prices, stock, reviews, metrics, or urgency.
- Never write a hundred-percent claim (no "100" followed by a percent sign), fresh, lab tested, single-origin, bean/beans (except the brand name Purity Beans), or "factory in Punjab" ("factory rates" is fine).
- Name Purity Beans at least once in the body or brand_bridge.
- Hashtags: Maximum 3 relevant hashtags.

Return a single JSON object matching this schema:
{{
  "angle": "{angle[0]}",
  "hook": "1-2 lines with genuine professional tension, max 200 characters. No emojis. Challenges workplace coffee assumptions.",
  "body": "120-200 words. Tight, insightful, beautifully formatted with clean paragraph breaks and bullet points. Focus on B2B office pantry economics, coffee craft, or clean-label truth. Mention Purity Beans.",
  "brand_bridge": "1-2 sentences connecting the insight to Purity Beans — glass jars, honest labels, no fillers. Say pure coffee only about Bold, Purica, Purista or Prima, never about Ultra Blend.",
  "closing_question": "A sharp question inviting founders, HR leaders, and office managers to evaluate their pantry standard.",
  "cta": "Single clear B2B call to action (e.g. Comment 'PANTRY' or DM us for a B2B office sample pack). No external links or social handles.",
  "hashtags": "{HASHTAG_SET}",
  "image_prompt": "Clean executive office pantry counter, glass jar of Purity Beans coffee, ceramic cup, premium minimalist workplace aesthetic, 1200x628."
}}"""


def build(angle: tuple, avoid: str, day: int = 0) -> str:
    """Native prompt plus this piece's obstacle lessons and measured post outcomes."""
    from content_generator.prompts.piece_craft import lessons_block
    prompt = _build_base(angle, avoid, day)
    extra = lessons_block("linkedin_post")
    return prompt + ("\n\n" + extra if extra else "")
