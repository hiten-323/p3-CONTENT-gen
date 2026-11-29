"""LinkedIn post prompt — high-authority, educational, brand-aware asset."""
from content_generator.prompts.brand import brand_block
from content_generator.rotation import WEBSITE_URL, LINKEDIN_SEO_KEYWORDS

# Best practice: <= 3 relevant tags
HASHTAG_SET = "#OfficeCoffee #WorkplaceWellness #PurityBeans"


def build(angle: tuple, avoid: str, day: int = 0) -> str:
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
   - Real cost-per-cup: ₹8–12 per cup of freeze-dried pure coffee or premium chicory blend vs stale vending machine syrup or ₹250 café takeout runs.
   - Pantry hygiene & presentation: Clean glass jars on an office counter vs torn instant powder sachets and messy machines.
2. Coffee Science & Workplace Focus:
   - Dehydration physics: Freeze-drying (-40°C sublimation preserving volatile aromatics & natural oils) vs high-heat spray-drying (burning beans at 200°C and masking with artificial flavours).
   - Extraction thermodynamics: Why boiling 100°C water scorches tannins, and why 80°C–85°C releases natural sweetness without added sugar.
   - Adenosine science: Delaying morning caffeine 60–90 min prevents the dreaded 2 PM office crash.
3. Clean-Label Transparency & Honest Pantry Standards:
   - Label literacy: What bean, process and ratio on a jar tell a buyer, and why Ultra Blend's honest 70/30 coffee/chicory milk blend and pure freeze-dried jars (Purica/Purista) each have a distinct place.
   - No hidden additives, no caramel color, no artificial aroma compounds.
4. Executive Routine & Corporate Gifting:
   - Elevated office desk rituals and tasteful corporate hampers featuring lead-free glass jars.

CONTENT CONSTRAINTS & COMPLIANCE:
- Hook MUST be 1–2 lines, maximum 200 characters before "...see more" with genuine professional tension or contrarian insight.
- Body length MUST be 120–200 words. Keep it tight, punchy, mobile-readable with bullet points.
- Single B2B CTA only: invite decision-makers to request an office sample pack or discuss corporate pantry pricing (e.g., "Comment 'PANTRY' or DM for an office sample pack").
- NEVER mention "@purepantryprovisions" (that is an Instagram handle).
- Do NOT include external URLs or website links in the post body (links belong exclusively in the first comment).
- Strict truthfulness: No unverified retail anecdotes, no fabricated co-packer disputes, no knocking competitors, no health cures.
- Hashtags: Maximum 3 relevant hashtags.

Return a single JSON object matching this schema:
{{
  "angle": "{angle[0]}",
  "hook": "1-2 lines with genuine professional tension, max 200 characters. No emojis. Challenges workplace coffee assumptions.",
  "body": "120-200 words. Tight, insightful, beautifully formatted with clean paragraph breaks and bullet points. Focus on B2B office pantry economics, coffee science, or clean-label truth.",
  "brand_bridge": "1-2 sentences connecting the insight to Purity Beans — glass jars, honest labels, zero artificial enhancers.",
  "closing_question": "A sharp question inviting founders, HR leaders, and office managers to evaluate their pantry standard.",
  "cta": "Single clear B2B call to action (e.g. Comment 'PANTRY' or DM for an office sample pack). No external links or social handles.",
  "hashtags": "{HASHTAG_SET}",
  "image_prompt": "Clean executive office pantry counter, glass jar of Purity Beans coffee, ceramic cup, premium minimalist workplace aesthetic, 1200x628."
}}"""
