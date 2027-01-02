"""Weekly honest-review format (owner-approved 2027-01-02).

One fixed day per week (Wednesday) the daily core idea uses the
honest-review format instead of the normal rotation: founder voice, one
strength plus one honest limitation, verified facts and MRPs only from
facts.SKU_MRP, real approved product photos only (media wiring is
unchanged), AI-visual/voice disclosure in the copy, exactly one CTA via
adapters.PLATFORM_CTAS, 3-5 hashtags. All existing safety gates, 30-day
dedup and fail-closed holds apply unchanged.

No fake AI customer testimonial: the review is founder-voice facts only.
facts.validate_text holds first-person trial/testimonial phrasing
("maine try kiya", "I tried it", ...) as invented anecdote.

The reviewed SKU rotates weekly across the five verified packs, so the
same product (and near-identical hook) repeats only after five weeks,
outside the 30-day dedup window. Prices are read from facts.SKU_MRP at
build time, never hardcoded here; if a price is missing the idea is
still returned and the safety gate holds it rather than substituting
another format silently.
"""
from __future__ import annotations

from datetime import date

from . import facts
from .core import Idea

HONEST_REVIEW_WEEKDAY = 2  # Wednesday (Monday=0)
DISCLOSURE = "AI visuals/voice, real photos."
HASHTAGS = "#PurityBeans #HonestReview #CoffeeIndia"

# (SKU, strength sentence, honest-limitation sentence). Packaging and
# process wording follows the owner update of 2026-12-27; every sentence
# must pass facts.validate_text (asserted in tests).
_ROTATION: tuple[tuple[str, str, str], ...] = (
    ("Bold",
     "Bold is pure instant agglomerated Robusta coffee in a glass jar.",
     "Kadak cup pasand hai to aapke liye hai; halki coffee wale ho to "
     "zyada strong lagegi."),
    ("Purista",
     "Purista is freeze-dried gourmet Robusta in a glass jar.",
     "Kadak cup pasand hai to aapke liye hai; halki wale ho to zyada "
     "strong lagegi, sasti instant se mehngi bhi hai."),
    ("Purica",
     "Purica is freeze-dried gourmet Arabica in a premium tin.",
     "Smooth cup pasand hai to aapke liye hai; kadak chahne walon ko "
     "halki lagegi, mehngi bhi hai."),
    ("Prima",
     "Prima is pure premium Arabica in a premium tin.",
     "Smooth cup pasand hai to aapke liye hai; kadak Robusta chahne "
     "walon ko halki lagegi."),
    ("Ultra Blend",
     "Ultra Blend: smooth Coffee Blend, 80% Arabica, 20% chicory, "
     "premium tin.",
     "Chicory wala cup pasand hai to aapke liye hai; single-ingredient "
     "chahne walon ke liye nahi."),
)


def is_honest_review_day(day: date) -> bool:
    return day.weekday() == HONEST_REVIEW_WEEKDAY


def honest_review_idea(day: date) -> Idea | None:
    """Wednesday honest-review idea, or None on other days."""
    if not is_honest_review_day(day):
        return None
    sku, strength, limitation = _ROTATION[(day.toordinal() // 7) % len(_ROTATION)]
    mrp = facts.SKU_MRP.get(sku, {}).get(100)
    price_line = (f"{sku} 100g ka MRP ₹{mrp} hai." if mrp
                  else f"{sku} ki price p3online.in par check karein.")
    hook = f"Honest review: {sku} kiske liye hai, kiske liye nahi?"
    body = ("Founder hoon; kamzori bhi bataunga. "
            f"{strength} {limitation} {price_line} {DISCLOSURE} {HASHTAGS}")
    slug = sku.lower().replace(" ", "-")
    return Idea(idea_id=f"honest-review-{slug}-{day.isoformat()}",
                hook=hook, body=body)
