"""Single brand/verified-facts reference for generator and reviewer.

The enforceable allowlist lives in facts.py (VERIFIED_FACTS + SKU_MRP);
config/verified_facts.json is the owner-facing mirror. This module is
the one place both sides read from, so copy generation and the safety
reviewer can never drift onto different fact sets. Missing/unreadable
mirror -> facts.py alone, never invented facts.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import facts

VERIFIED_FACTS_PATH = Path("config/verified_facts.json")


def brand_facts(path: Path = VERIFIED_FACTS_PATH) -> dict:
    mirror: dict = {}
    try:
        mirror = json.loads(Path(path).read_text())
    except Exception:
        mirror = {}
    return {
        "enforced": list(facts.VERIFIED_FACTS),
        "sku_mrp": {sku: dict(packs) for sku, packs in facts.SKU_MRP.items()},
        "mirror_confirmed": list(mirror.get("confirmed", [])),
        "mirror_unconfirmed_omit": list(mirror.get("unconfirmed_omit", [])),
        "max_words": facts.MAX_WORDS,
        "max_hashtags": facts.MAX_HASHTAGS,
    }


def review_text(text: str) -> list[facts.Violation]:
    """Reviewer entrypoint: same gate the generator's output must pass."""
    return facts.validate_text(text)
