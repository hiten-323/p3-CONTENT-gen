"""Deterministic verified-facts-only fallback idea bank.

Used only when the old engine's daily pack/idea is absent or unusable.
No LLM, no network, no anecdotes, no prices beyond the allowlist in
facts.py (this bank states no prices at all).
"""
from __future__ import annotations

from datetime import date

from .core import Idea, hook_similarity, DEDUP_SIMILARITY

_BANK: tuple[tuple[str, str], ...] = (
    ("Read the chicory percentage before you judge the jar.",
     "Ultra Blend is 80% Arabica and 20% chicory, stated plainly. "
     "A clear ratio helps you choose with open eyes."),
    ("Robusta or Arabica: pick by the cup you want.",
     "Bold is pure instant agglomerated coffee. Its ingredient is Robusta. "
     "Prima is pure premium Arabica. "
     "The coffee type on the label is the first choice to make."),
    ("Freeze-dried is a process, not a promise.",
     "Purista is freeze-dried gourmet Robusta and Purica is freeze-dried "
     "gourmet Arabica. Process plus coffee type tells you what is in the jar."),
    ("Three jars, three jobs on the shelf.",
     "Bold is pure instant agglomerated coffee, and its ingredient is Robusta. "
     "Purista is freeze-dried gourmet Robusta, "
     "and Purica is freeze-dried gourmet Arabica. Coffee type first, process second."),
    ("A label should answer before the first sip.",
     "Ultra Blend says 80% Arabica and 20% chicory on the front. "
     "Transparency belongs where the decision happens."),
    ("Strong cup or smooth cup starts with Robusta or Arabica.",
     "Bold is pure instant agglomerated coffee, and its ingredient is Robusta. "
     "Purista is Robusta. Prima and Purica are Arabica. "
     "Start with Robusta or Arabica, then choose the process."),
    ("Chicory is not hidden when the ratio is printed.",
     "Ultra Blend is 80% Arabica and 20% chicory. "
     "Knowing the blend is better than guessing it."),
    ("Gourmet on a jar should still explain itself.",
     "Purista is freeze-dried gourmet Robusta. Purica is freeze-dried "
     "gourmet Arabica. The useful words are coffee type and process."),
    ("The label should name the coffee and the process.",
     "Bold is pure instant agglomerated coffee. Its ingredient is Robusta. "
     "Purica is freeze-dried gourmet Arabica. "
     "Coffee type and process are the details to read."),
    ("Distributors and retailers, the door is open.",
     "Distributor and retailer enquiries are invited by DM. "
     "Ask about the five Purity Beans jars and their labels."),
    ("Affiliate maths, stated simply.",
     "Affiliates earn 10% and friends save 10% with an affiliate code. "
     "Simple terms, stated up front."),
    ("Prima is the premium Arabica jar.",
     "Prima is pure premium Arabica. Purica is freeze-dried gourmet Arabica. "
     "Two Arabica jars, separated by process."),
    ("Bold is agglomerated coffee, without the fog.",
     "Bold is pure instant agglomerated coffee. Its ingredient is Robusta. "
     "Purista is freeze-dried gourmet Robusta. "
     "Same Robusta, different process."),
    ("Check the front of the jar first.",
     "Ultra Blend prints 80% Arabica and 20% chicory. "
     "A front-label ratio is a design decision we stand by."),
    ("Instant coffee does not need guesswork.",
     "Bold is pure instant agglomerated coffee, and its ingredient is Robusta. "
     "Purista is freeze-dried gourmet Robusta. "
     "Both state Robusta and process in plain language."),
    ("Why roast and freeze-dry solve different mornings.",
     "Purica is freeze-dried gourmet Arabica, while Bold is pure instant "
     "agglomerated coffee. Bold's ingredient is Robusta. "
     "Different cups deserve clear labels on p3online.in."),
    ("Two freeze-dried jars, two distinct coffees.",
     "Purista is freeze-dried gourmet Robusta. Purica is freeze-dried gourmet Arabica. "
     "Choosing starts with knowing whether the jar is Robusta or Arabica."),
    ("Not every drinker wants the same strength.",
     "Bold is pure instant agglomerated coffee, and its ingredient is Robusta, "
     "while Ultra Blend balances "
     "80% Arabica with 20% chicory. Both are stated clearly on the jar."),
    ("Transparency beats clever packaging lines.",
     "Purity Beans by Pure Pantry Provisions lists exact composition upfront: "
     "80% Arabica and 20% chicory in Ultra Blend, pure coffee in the single-ingredient jars."),
    ("From office pantries to home counters.",
     "Distributor and retailer enquiries for Purity Beans jars are invited by DM "
     "with full SKU details on p3online.in."),
    ("Pick your coffee by process before price.",
     "Spray-agglomerated or freeze-dried changes how coffee dissolves and tastes. "
     "Purista and Purica use freeze-drying for gourmet Robusta and Arabica."),
    ("Pure Arabica and Robusta never need disguise.",
     "Purica is freeze-dried gourmet Arabica and Purista is freeze-dried gourmet Robusta. "
     "Pure Pantry Provisions keeps every jar ingredient list plain."),
    ("When you want chicory, ask for the split.",
     "Ultra Blend is 80% Arabica and 20% chicory, printed cleanly on the pack "
     "instead of hiding the proportion behind generic blend claims."),
    ("Clean shelves start with five honest SKUs.",
     "Bold, Purista, Purica, Prima, and Ultra Blend each serve a distinct preference "
     "through Purity Beans on p3online.in."),
    ("Share coffee you can actually explain.",
     "Affiliates earn 10% and friends save 10% with an affiliate code across Purity Beans "
     "instant and freeze-dried jars at p3online.in."),
    ("Freeze-dried Robusta for stronger mornings.",
     "Purista is freeze-dried gourmet Robusta from Purity Beans. "
     "Clear Robusta identity with freeze-dried aroma preservation."),
    ("Freeze-dried Arabica without mystery blends.",
     "Purica is freeze-dried gourmet Arabica by Pure Pantry Provisions, "
     "sold direct on p3online.in."),
    ("A plain ingredient line builds repeat buyers.",
     "Pure Pantry Provisions states Ultra Blend's 80% Arabica and 20% chicory split "
     "upfront so households buy the exact cup they expect."),
    ("Stock honest instant jars for your store.",
     "Retailers and regional distributors looking for clearly labelled instant coffee "
     "can reach Purity Beans directly by DM."),
    ("Know when chicory belongs in your mug.",
     "Ultra Blend combines 80% Arabica and 20% chicory with the ratio printed "
     "right on the label for traditional coffee drinkers."),
    ("Five questions answered on one jar back.",
     "Coffee type, freeze-dried vs agglomerated process, blend ratio, and store link "
     "at p3online.in are all visible before checkout."),
    ("Compare Robusta strength against Arabica smoothness.",
     "Purista pairs freeze-drying with Robusta, while Purica pairs freeze-drying "
     "with Arabica across Purity Beans jars."),
)


def all_fallback_ideas(day: date) -> list[Idea]:
    """Deterministic rotated fallback idea list starting at day offset."""
    start = day.toordinal() % len(_BANK)
    out: list[Idea] = []
    for offset in range(len(_BANK)):
        idx = (start + offset) % len(_BANK)
        hook, body = _BANK[idx]
        out.append(Idea(idea_id=f"fallback-{idx:02d}", hook=hook, body=body))
    return out


def fallback_idea(day: date, history_hooks: list[str] | None = None) -> Idea | None:
    """Deterministic by date; skips hooks too similar to recent history."""
    history = history_hooks or []
    for idea in all_fallback_ideas(day):
        if any(hook_similarity(idea.hook, past) >= DEDUP_SIMILARITY for past in history):
            continue
        return idea
    return None
