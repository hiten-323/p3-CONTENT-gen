"""Verified-fact bank and fail-closed text validation for engine_v2.

Only facts recorded here may be stated as fact. Anything else that looks like
a price, an anecdote, or a contradictory product claim is rejected, not
rewritten. Sources: owner-confirmed Ultra Blend ratio (2026-12-19), the
owner MRP/GTIN table (2026-12-20) and the owner packaging update
(2026-12-27), mirrored in config/verified_facts.json.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

SKU_MRP: dict[str, dict[int, int]] = {
    "Ultra Blend": {50: 229, 100: 319},
    "Bold": {50: 249, 100: 349},
    "Prima": {50: 269, 100: 379},
    "Purista": {50: 329, 100: 519},
    "Purica": {50: 349, 100: 599},
}
ALLOWED_PRICES = {mrp for packs in SKU_MRP.values() for mrp in packs.values()}

VERIFIED_FACTS = (
    "Brand: Purity Beans by Pure Pantry Provisions, sold via p3online.in.",
    "Ultra Blend is a smooth, pocket-friendly Coffee Blend: 80% Arabica "
    "and 20% chicory. Never call it pure coffee, chicory-free or an "
    "Arabica Blend, and do not name a process for it.",
    "Bold is pure instant agglomerated coffee. Its ingredient is Robusta. "
    "Prima is pure premium Arabica.",
    "Purista is freeze-dried gourmet Robusta. Purica is freeze-dried "
    "gourmet Arabica.",
    "Packaging (2026-12-27): Ultra Blend, Prima and Purica come in a "
    "premium tin can with a gold lid and a sealed gold foil pouch inside. "
    "The tall tin is 100g and the short tin is 50g.",
    "Packaging (2026-12-27): Bold and Purista stay in lead-free glass "
    "jars. Never call Ultra Blend, Prima or Purica a glass jar, never "
    "call Bold or Purista a tin, and make no blanket all-jars or "
    "all-tins claim for the range.",
    "Creator/affiliate terms (2026-12-27): customers get 15% off with a "
    "creator code; creators earn 10% commission on net delivered orders, "
    "with a 30-day cookie and ₹300 minimum payout.",
    "Distributor and retailer enquiries are invited by DM.",
)

MAX_WORDS = 200
MAX_HASHTAGS = 8

_CONTRADICTIONS = [
    (re.compile(r"70\s*(?:%|/|:)\s*(?:coffee|arabica)?\s*(?:/|and|\+)?\s*30\s*%?\s*chicory", re.I),
     "superseded 70/30 Ultra Blend ratio"),
    (re.compile(r"\b70\s*/\s*30\b"), "superseded 70/30 ratio"),
    (re.compile(r"\b(zero|no|0%|without any)\s+chicory\b", re.I),
     "chicory-free claim contradicts Ultra Blend 80/20"),
    (re.compile(r"chicory[-\s]free", re.I), "chicory-free claim"),
    (re.compile(r"ultra blend[^.,;]{0,60}\b(pure coffee|100%\s*(pure\s*)?coffee)\b", re.I),
     "Ultra Blend called pure coffee"),
    (re.compile(r"\b100%\s*(pure|natural|organic)\b", re.I), "blanket 100% claim"),
    (re.compile(r"\barabica\s+blend\b", re.I),
     "Ultra Blend wording is Coffee Blend, not Arabica Blend"),
    (re.compile(r"\b(all|every|five|5)\b[^.!?\n]{0,40}\b(jars?|tins?)\b", re.I),
     "blanket packaging claim: range is mixed tins and glass jars"),
    (re.compile(r"\bpurity\s+beans\s+(?:glass\s+)?(?:jars?|tins?)\b", re.I),
     "blanket packaging claim: range is mixed tins and glass jars"),
    (re.compile(r"\b(?:jar|tin)\s+details\b", re.I),
     "generic jar/tin details: range is mixed, say pack details"),
]

_BRAND_NAME = re.compile(r"\bpurity\s+beans\b", re.I)
_BEAN_WORD = re.compile(r"\bbeans?\b", re.I)
_BANNED_COPY = [
    (re.compile(r"\b100\s*%", re.I), "banned 100% wording"),
    (re.compile(r"\bfresh(?:ness|ly)?\b", re.I), "banned 'fresh' wording"),
    (re.compile(r"\blab[-\s]?tested\b", re.I), "banned 'lab tested' wording"),
    (re.compile(r"\bsingle[-\s]?origin\b", re.I), "banned 'single-origin' wording"),
    (re.compile(r"factory\s+in\s+punjab", re.I), "banned 'factory in Punjab' wording"),
    (re.compile(r"\bfully\b", re.I), "banned 'fully' wording"),
]

_CLAUSE = re.compile(r"[,;:.!?\n]|\bwhile\b|\bwhereas\b|\bbut\b", re.I)
_PURE_WORD = re.compile(r"\bpure\b(?!\s+pantry)", re.I)
_ULTRA = re.compile(r"ultra\s*blend", re.I)


def _ultra_pure_violation(text: str) -> bool:
    return any(_ULTRA.search(c) and _PURE_WORD.search(c)
               for c in _CLAUSE.split(text))


_SENTENCE = re.compile(r"[^.!?\n]+")
_SKUS = ("ultra blend", "bold", "prima", "purista", "purica")
_FREEZE_OK = {"purista", "purica"}
_AGGLOM_OK = {"bold", "prima"}
_TIN_SKUS = {"ultra blend", "prima", "purica"}
_JAR_SKUS = {"bold", "purista"}
_JAR_WORD = re.compile(r"\b(?:glass\s+)?jars?\b", re.I)
_TIN_WORD = re.compile(r"\btins?\b", re.I)


def _process_violations(text: str) -> list["Violation"]:
    out: list[Violation] = []
    for sentence in _SENTENCE.findall(text):
        low = sentence.lower()
        named = {sku for sku in _SKUS if sku in low}
        if not named:
            continue
        if re.search(r"freeze[-\s]?dr(?:ied|y)", low) and not (named & _FREEZE_OK):
            out.append(Violation("process_mismatch",
                                 "freeze-dried applies only to Purica and Purista"))
        if "agglomerat" in low and not (named & _AGGLOM_OK):
            out.append(Violation("process_mismatch",
                                 "agglomerated applies only to Bold and Prima"))
    return out


def _packaging_violations(text: str) -> list["Violation"]:
    """Mixed packaging truth (2026-12-27), checked per sentence.

    A sentence naming both a tin SKU and a jar SKU may mention both
    formats. A sentence naming only tin SKUs must not say jar, and a
    sentence naming only jar SKUs must not say tin.
    """
    out: list[Violation] = []
    for sentence in _SENTENCE.findall(text):
        low = sentence.lower()
        named = {sku for sku in _SKUS if sku in low}
        tin_named = bool(named & _TIN_SKUS)
        jar_named = bool(named & _JAR_SKUS)
        if tin_named and not jar_named and _JAR_WORD.search(sentence):
            out.append(Violation(
                "packaging_mismatch",
                "Ultra Blend, Prima and Purica are premium tins, not jars"))
        if jar_named and not tin_named and _TIN_WORD.search(sentence):
            out.append(Violation(
                "packaging_mismatch",
                "Bold and Purista are glass jars, not tins"))
    return out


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
    # Fake customer testimonial (owner rule 2026-12-26): the weekly
    # honest review is founder-voice facts only, never an AI customer
    # claiming a personal trial. Real customer words need permission
    # on record, which the engine does not hold, so hold the phrasing.
    (re.compile(r"\bmaine\s+(try|taste)\s+kiya\b", re.I),
     "fake customer testimonial: first-person trial claim"),
    (re.compile(r"\bi\s+(tried|tasted|bought|ordered)\s+(it|this|the coffee)\b", re.I),
     "fake customer testimonial: first-person trial claim"),
    (re.compile(r"\b(customer|user)\s+(review|testimonial)\b", re.I),
     "customer review/testimonial claim without permission on record"),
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
    if _BEAN_WORD.search(_BRAND_NAME.sub(" ", text)):
        out.append(Violation("banned_copy", "bean wording outside the brand name Purity Beans"))
    for pattern, detail in _BANNED_COPY:
        if pattern.search(text):
            out.append(Violation("banned_copy", detail))
    if _ultra_pure_violation(text):
        out.append(Violation("fact_contradiction", "Ultra Blend described as pure"))
    out.extend(_process_violations(text))
    out.extend(_packaging_violations(text))
    for pattern, detail in _ANECDOTES:
        if pattern.search(text):
            out.append(Violation("invented_anecdote", detail))
    for match in _PRICE.finditer(text):
        amount = float(match.group(1).replace(",", ""))
        if amount != int(amount) or int(amount) not in ALLOWED_PRICES:
            out.append(Violation(
                "unverified_price",
                f"price {match.group(0)!r} is not an owner-confirmed MRP"))
    # A price must belong to the SKU (and size, when stated) in its
    # sentence, not merely be some other SKU's MRP.
    for sentence in _SENTENCE.findall(text):
        low = sentence.lower()
        named = [sku for sku in _SKUS if sku in low]
        prices = [int(float(m.group(1).replace(",", "")))
                  for m in _PRICE.finditer(sentence)
                  if float(m.group(1).replace(",", "")) == int(float(m.group(1).replace(",", "")))]
        if len(named) != 1 or not prices:
            continue
        sku_title = named[0].title()
        sizes = [int(x) for x in re.findall(r"\b(50|100)\s*g\b", low)]
        allowed = ({SKU_MRP[sku_title][sizes[0]]} if len(sizes) == 1
                   else set(SKU_MRP[sku_title].values()))
        for amount in prices:
            if amount in ALLOWED_PRICES and amount not in allowed:
                out.append(Violation(
                    "unverified_price",
                    f"price ₹{amount} is not the {sku_title} MRP"
                    + (f" for {sizes[0]}g" if len(sizes) == 1 else "")))
    words = len(text.split())
    if words > MAX_WORDS:
        out.append(Violation("formula_cap", f"{words} words > cap {MAX_WORDS}"))
    tags = len(_HASHTAG.findall(text))
    if tags > MAX_HASHTAGS:
        out.append(Violation("formula_cap", f"{tags} hashtags > cap {MAX_HASHTAGS}"))
    return out
