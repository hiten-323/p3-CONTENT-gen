"""Deterministic verified-facts-only fallback idea bank.

Used only when the old engine's daily pack/idea is absent or unusable.
No LLM, no network, no anecdotes, no prices beyond the allowlist in
facts.py (this bank states no prices at all). Packaging follows the
owner update of 2026-12-27: Ultra Blend, Prima and Purica in premium
tins with a gold lid; Bold and Purista in lead-free glass jars.
"""
from __future__ import annotations

from datetime import date

from .core import Idea, hook_similarity, DEDUP_SIMILARITY

_BANK: tuple[tuple[str, str], ...] = (
    ("Read the chicory percentage before you judge the tin.",
     "Ultra Blend is a smooth, pocket-friendly Coffee Blend: 80% Arabica "
     "and 20% chicory, stated plainly on its premium tin. "
     "A clear ratio helps you choose with open eyes."),
    ("Robusta or Arabica: pick by the cup you want.",
     "Bold is pure instant agglomerated coffee. Its ingredient is Robusta. "
     "Prima is pure premium Arabica. "
     "The coffee type on the label is the first choice to make."),
    ("Freeze-dried is a process, not a promise.",
     "Purista is freeze-dried gourmet Robusta and Purica is freeze-dried "
     "gourmet Arabica. Process plus coffee type tells you what is in the pack."),
    ("Three packs, three jobs on the shelf.",
     "Bold is pure instant agglomerated coffee, and its ingredient is Robusta. "
     "Purista is freeze-dried gourmet Robusta, "
     "and Purica is freeze-dried gourmet Arabica. Coffee type first, process second."),
    ("A label should answer before the first sip.",
     "Ultra Blend says 80% Arabica and 20% chicory on the front of the tin. "
     "Transparency belongs where the decision happens."),
    ("Strong cup or smooth cup starts with Robusta or Arabica.",
     "Bold is pure instant agglomerated coffee, and its ingredient is Robusta. "
     "Purista is Robusta. Prima and Purica are Arabica. "
     "Start with Robusta or Arabica, then choose the process."),
    ("Chicory is not hidden when the ratio is printed.",
     "Ultra Blend is 80% Arabica and 20% chicory. "
     "Knowing the blend is better than guessing it."),
    ("Gourmet on a pack should still explain itself.",
     "Purista is freeze-dried gourmet Robusta. Purica is freeze-dried "
     "gourmet Arabica. The useful words are coffee type and process."),
    ("The label should name the coffee and the process.",
     "Bold is pure instant agglomerated coffee. Its ingredient is Robusta. "
     "Purica is freeze-dried gourmet Arabica. "
     "Coffee type and process are the details to read."),
    ("Distributors and retailers, the door is open.",
     "Distributor and retailer enquiries are invited by DM. "
     "Ask about the five Purity Beans packs and their labels."),
    ("Affiliate maths, stated simply.",
     "Customers save 15% with a creator code and creators earn 10% "
     "commission on net delivered orders. Simple terms, stated up front."),
    ("Prima is the premium Arabica tin.",
     "Prima is pure premium Arabica in a premium tin with a gold lid. "
     "Purica is freeze-dried gourmet Arabica, also in a premium tin. "
     "Two Arabica tins, separated by process."),
    ("Bold is agglomerated coffee, without the fog.",
     "Bold is pure instant agglomerated coffee. Its ingredient is Robusta. "
     "Purista is freeze-dried gourmet Robusta. "
     "Same Robusta, different process."),
    ("Check the front of the pack first.",
     "Ultra Blend prints 80% Arabica and 20% chicory on its tin. "
     "A front-label ratio is a design decision we stand by."),
    ("Instant coffee does not need guesswork.",
     "Bold is pure instant agglomerated coffee, and its ingredient is Robusta. "
     "Purista is freeze-dried gourmet Robusta. "
     "Both state Robusta and process in plain language."),
    ("Why roast and freeze-dry solve different mornings.",
     "Purica is freeze-dried gourmet Arabica, while Bold is pure instant "
     "agglomerated coffee. Bold's ingredient is Robusta. "
     "Different cups deserve clear labels on p3online.in."),
    ("Two freeze-dried packs, two distinct coffees.",
     "Purista is freeze-dried gourmet Robusta. Purica is freeze-dried gourmet Arabica. "
     "Choosing starts with knowing whether the pack is Robusta or Arabica."),
    ("Not every drinker wants the same strength.",
     "Bold is pure instant agglomerated coffee, and its ingredient is Robusta, "
     "while Ultra Blend balances "
     "80% Arabica with 20% chicory. Both are stated clearly on the pack."),
    ("Transparency beats clever packaging lines.",
     "Purity Beans by Pure Pantry Provisions lists exact composition upfront: "
     "80% Arabica and 20% chicory in Ultra Blend, pure coffee in the "
     "single-ingredient packs."),
    ("From office pantries to home counters.",
     "Distributor and retailer enquiries for Purity Beans packs are invited by DM "
     "with full SKU details on p3online.in."),
    ("Pick your coffee by process before price.",
     "Spray-agglomerated or freeze-dried changes how coffee dissolves and tastes. "
     "Purista and Purica use freeze-drying for gourmet Robusta and Arabica."),
    ("Pure Arabica and Robusta never need disguise.",
     "Purica is freeze-dried gourmet Arabica and Purista is freeze-dried gourmet Robusta. "
     "Pure Pantry Provisions keeps every pack ingredient list plain."),
    ("When you want chicory, ask for the split.",
     "Ultra Blend is 80% Arabica and 20% chicory, printed cleanly on the tin "
     "instead of hiding the proportion behind generic blend claims."),
    ("Clean shelves start with five honest SKUs.",
     "Bold, Purista, Purica, Prima, and Ultra Blend each serve a distinct preference "
     "through Purity Beans on p3online.in."),
    ("Share coffee you can actually explain.",
     "Customers save 15% with a creator code and creators earn 10% "
     "commission on net delivered orders across Purity Beans instant and "
     "freeze-dried packs at p3online.in."),
    ("Freeze-dried Robusta for stronger mornings.",
     "Purista is freeze-dried gourmet Robusta from Purity Beans. "
     "Clear Robusta identity with freeze-dried aroma preservation."),
    ("Freeze-dried Arabica without mystery blends.",
     "Purica is freeze-dried gourmet Arabica by Pure Pantry Provisions, "
     "sold direct on p3online.in."),
    ("A plain ingredient line builds repeat buyers.",
     "Pure Pantry Provisions states Ultra Blend's 80% Arabica and 20% chicory split "
     "upfront so households buy the exact cup they expect."),
    ("Stock honest instant coffee for your store.",
     "Retailers and regional distributors looking for clearly labelled instant coffee "
     "can reach Purity Beans directly by DM."),
    ("Know when chicory belongs in your mug.",
     "Ultra Blend combines 80% Arabica and 20% chicory with the ratio printed "
     "right on the tin label for traditional coffee drinkers."),
    ("Five questions answered on one pack back.",
     "Coffee type, freeze-dried vs agglomerated process, blend ratio, and store link "
     "at p3online.in are all visible before checkout."),
    ("Compare Robusta strength against Arabica smoothness.",
     "Purista pairs freeze-drying with Robusta, while Purica pairs freeze-drying "
     "with Arabica across Purity Beans packs."),
    ("Prima in a premium tin, label first.",
     "Prima is pure premium Arabica in a premium tin can with a gold lid "
     "and a sealed gold foil pouch inside. The tall tin is 100g and the "
     "short tin is 50g."),
    ("Purica in a premium tin, process on the label.",
     "Purica is freeze-dried gourmet Arabica in a premium tin can with a "
     "gold lid and a sealed gold foil pouch inside. The tall tin is 100g "
     "and the short tin is 50g."),
    ("Ultra Blend, smooth and pocket-friendly.",
     "Ultra Blend is a smooth, pocket-friendly Coffee Blend with 80% "
     "Arabica and 20% chicory, in a premium tin can with a gold lid and a "
     "sealed gold foil pouch inside."),
    ("Tins for three, glass jars for two.",
     "Ultra Blend, Prima and Purica come in premium tins with a gold lid. "
     "Bold and Purista stay in lead-free glass jars. The pack matches "
     "the coffee, and the label says which is which."),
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
