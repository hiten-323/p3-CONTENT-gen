"""Verified-fact bank and fail-closed text validation for engine_v2.

Only facts recorded here may be stated as fact. Anything else that looks like
a price, an anecdote, or a contradictory product claim is rejected, not
rewritten. Sources: owner-confirmed Ultra Blend ratio (2026-12-19) and the
owner MRP/GTIN table (2026-12-20), mirrored in config/verified_facts.json.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# product -> (composition, {pack_g: mrp_inr})
SKU_MRP: dict[str, dict[int, int]] = {
    "Ultra Blend": {50: 229, 100: 319},   # 80% Arabica / 20% chicory
    "Bold": {50: 249, 100: 349},          # pure instant Robusta
    "Prima": {50: 269, 100: 379},         # pure premium Arabica
    "Purista": {50: 329, 100: 519},       # freeze-dried gourmet Robusta
    "Purica": {50: 349, 100: 599},        # freeze-dried gourmet Arabica
}
ALLOWED_PRICES = {mrp for packs in SKU_MRP.values() for mrp in packs.values()}

VERIFIED_FACTS = (
    "Brand: Purity Beans by Pure Pantry Provisions, sold via p3online.in.",
    "Ultra Blend is 80% Arabica and 20% chicory. Never call it pure coffee "
    "or chicory-free, and do not name a process for it.",
    "Bold is pure instant Robusta. Prima is pure premium Arabica.",
    "Purista is freeze-dried gourmet Robusta. Purica is freeze-dried "
    "gourmet Arabica.",
    "Affiliates earn 10% and friends save 10% with an affiliate code.",
    "Distributor and retailer enquiries are invited by DM.",
)

# Formula caps: no mandatory long caption, hashtag wall, or comment trigger.
MAX_WORDS = 200
MAX_HASHTAGS = 8

_CONTRADICTIONS = [
    (re.compile(r"70\s*(?:%|/|:)\s*(?:coffee|arabica)?\s*(?:/|and|\+)?\s*30\s*%?\s*chicory", re.I),
     "superseded 70/30 Ultra Blend ratio"),
    (re.compile(r"\b70\s*/\s*30\b"), "superseded 70/30 ratio"),
    (re.compile(r"\b(zero|no|0%|without any)\s+chicory\b", re.I),
     "chicory-free claim contradicts Ultra Blend 80/20"),
    (re.compile(r"chicory[-\s]free", re.I), "chicory-free claim"),
    (re.compile(r"ultra blend[^.]{0,60}\b(pure coffee|100%\s*(pure\s*)?coffee)\b", re.I),
     "Ultra Blend called pure coffee"),
    (re.compile(r"\b100%\s*(pure|natural|organic)\b", re.I), "blanket 100% claim"),
]

_ANECDOTES = [
    (re.compile(r"\b(my|our)\s+(wife|mother|father|family|friend|co-?packer|supplier)\b", re.I),
     "invented personal/family anecdote"),
    (re.compile(r"\b(a|one|our)\s+customer\s+(told|said|asked|wrote|messaged)\b", re.I),
     "invented customer story"),
    (re.compile(r"\b(yesterday|last week|last month|this morning)\s+(i|we)\b", re.I),
     "invented dated anecdote"),
    (re.compile(r"\bwe almost (signed|rejected|threw|lost)\b", re.I),
     "invented business anecdote"),
    (re.compile(r"\b(batch|lot)\s+(was\s+)?rejected\b", re.I),
     "invented batch-rejection anecdote"),
]

_PRICE = re.compile(r"(?:₹|Rs\.?|INR)\s*([0-9][0-9,]*(?:\.[0-9]+)?)", re.I)
_HASHTAG = re.compile(r"#\w+")


@dataclass(frozen=True)
class Violation:
    rule: str
    detail: str


def validate_text(text: str) -> list[Violation]:
    """Return every violation in *text*; empty list means it may proceed."""
    out: list[Violation] = []
    if not text or not text.strip():
        return [Violation("empty", "text is empty")]
    for pattern, detail in _CONTRADICTIONS:
        if pattern.search(text):
            out.append(Violation("fact_contradiction", detail))
    for pattern, detail in _ANECDOTES:
        if pattern.search(text):
            out.append(Violation("invented_anecdote", detail))
    for match in _PRICE.finditer(text):
        amount = float(match.group(1).replace(",", ""))
        if amount != int(amount) or int(amount) not in ALLOWED_PRICES:
            out.append(Violation(
                "unverified_price",
                f"price {match.group(0)!r} is not an owner-confirmed MRP"))
    words = len(text.split())
    if words > MAX_WORDS:
        out.append(Violation("formula_cap", f"{words} words > cap {MAX_WORDS}"))
    tags = len(_HASHTAG.findall(text))
    if tags > MAX_HASHTAGS:
        out.append(Violation("formula_cap", f"{tags} hashtags > cap {MAX_HASHTAGS}"))
    return out
