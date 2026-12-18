"""Verified fact bank guardrail (production, Dec 2026).

Prompts may only state facts from config/verified_facts.json. In particular:
no invented anecdotes/scenes/quotes. Ultra Blend ratio is owner-confirmed
80% Arabica / 20% chicory (2026-12-19); price/yield remain omitted until confirmed.
"""
from __future__ import annotations

import json
import os

_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "config", "verified_facts.json",
)


def load_verified_facts(path: str | None = None) -> dict:
    try:
        with open(path or os.getenv("VERIFIED_FACTS_FILE", _PATH), encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def verified_facts_block() -> str:
    data = load_verified_facts()
    confirmed = [str(x) for x in data.get("confirmed", [])]
    omit = [str(x) for x in data.get("unconfirmed_omit", [])]
    lines = [
        "VERIFIED FACT BANK — the only facts you may state:",
        *[f"- {fact}" for fact in confirmed],
        "NEVER state or imply any of these (unconfirmed — omit entirely):",
        *[f"- {fact}" for fact in omit],
        "- Never invent an anecdote, family/founder scene, customer quote, "
        "batch story, statistic or sourcing claim. If a hook needs a story "
        "that is not in the fact bank, choose a different hook.",
        "- Chicory/label-reading angle: at most once a week across all "
        "platforms. Prefer ritual, craft, taste, gifting and community angles.",
    ]
    return "\n".join(lines)
