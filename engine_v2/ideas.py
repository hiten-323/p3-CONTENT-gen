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
     "Bold is pure instant Robusta. Prima is pure premium Arabica. "
     "The bean on the label is the first choice to make."),
    ("Freeze-dried is a process, not a promise.",
     "Purista is freeze-dried gourmet Robusta and Purica is freeze-dried "
     "gourmet Arabica. Process plus bean tells you what is in the jar."),
    ("Three jars, three jobs on the shelf.",
     "Bold is pure instant Robusta, Purista is freeze-dried gourmet Robusta, "
     "and Purica is freeze-dried gourmet Arabica. Bean first, process second."),
    ("A label should answer before the first sip.",
     "Ultra Blend says 80% Arabica and 20% chicory on the front. "
     "Transparency belongs where the decision happens."),
    ("Strong cup or smooth cup is a bean question.",
     "Bold and Purista are Robusta. Prima and Purica are Arabica. "
     "Start with the bean, then choose the process."),
    ("Chicory is not hidden when the ratio is printed.",
     "Ultra Blend is 80% Arabica and 20% chicory. "
     "Knowing the blend is better than guessing it."),
    ("Gourmet on a jar should still explain itself.",
     "Purista is freeze-dried gourmet Robusta. Purica is freeze-dried "
     "gourmet Arabica. The useful words are bean and process."),
    ("One core idea, five native versions.",
     "Purity Beans by Pure Pantry Provisions is sold via p3online.in. "
     "The same honest label should read clearly on every platform."),
    ("Distributors and retailers, the door is open.",
     "Distributor and retailer enquiries are invited by DM. "
     "Ask about the five Purity Beans jars and their labels."),
    ("Affiliate maths, stated simply.",
     "Affiliates earn 10% and friends save 10% with an affiliate code. "
     "Simple terms, stated up front."),
    ("Prima is the premium Arabica jar.",
     "Prima is pure premium Arabica. Purica is freeze-dried gourmet Arabica. "
     "Two Arabica jars, separated by process."),
    ("Bold means Robusta, without the fog.",
     "Bold is pure instant Robusta. Purista is freeze-dried gourmet Robusta. "
     "Same bean family, different process."),
    ("Check the front of the jar first.",
     "Ultra Blend prints 80% Arabica and 20% chicory. "
     "A front-label ratio is a design decision we stand by."),
)


def fallback_idea(day: date, history_hooks: list[str] | None = None) -> Idea | None:
    """Deterministic by date; skips hooks too similar to recent history."""
    history = history_hooks or []
    start = day.toordinal() % len(_BANK)
    for offset in range(len(_BANK)):
        idx = (start + offset) % len(_BANK)
        hook, body = _BANK[idx]
        if any(hook_similarity(hook, past) >= DEDUP_SIMILARITY for past in history):
            continue
        return Idea(idea_id=f"fallback-{idx:02d}", hook=hook, body=body)
    return None
