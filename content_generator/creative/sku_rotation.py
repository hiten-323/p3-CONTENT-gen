"""Which jar the day's feed post and carousel show (DCG-26, 8 Dec 2026).

Why: the IG grid was almost all Bold. The copy rotated through the jars, but
the image renderers were never told the day's jar. With no SKU,
approved_photos pooled every cutout and then kept only the ``primary`` one,
which is Bold's, so nearly every studio card showed the Bold jar.

Rules here:
  * rotate across Ultra Blend, Purica, Prima, Purista and Bold;
  * never the same jar on back-to-back days for the feed post / carousel;
  * balance with the publishing ledger (what actually went live);
  * a plan-driven pick is kept when it respects both rules;
  * a jar is eligible only if we hold its official cutout and the catalog
    does not mark it out of stock (no packshot, no post; no stock, no promo).
"""
from __future__ import annotations

import datetime as _dt
import glob
import json
import logging
import os
from collections import Counter

logger = logging.getLogger(__name__)

ROTATION = ("ultra_blend", "purica", "prima", "purista", "bold")
DISPLAY = {"ultra_blend": "Ultra Blend", "purica": "Purica", "prima": "Prima",
           "purista": "Purista", "bold": "Bold"}
FEED_ASSETS = ("instagram_post", "carousel", "facebook_post")
LIVE = ("VERIFIED_LIVE", "PUBLISHED", "PUBLISHED_UNVERIFIED")
BALANCE_WINDOW = 14
_EXTRA_CUTOUTS = {"prima": os.path.join("brand_assets", "approved_photos", "prima", "prima_100g_cutout_front.png")}


def norm(name) -> str | None:
    p = str(name or "").strip().lower().replace("-", "_").replace(" ", "_")
    if not p or p in ("none", "null"):
        return None
    if "ultra" in p:
        return "ultra_blend"
    for s in ROTATION:
        if s in p:
            return s
    return None


def renderable(sku: str) -> bool:
    try:
        from content_generator.creative import premium_cards as pc
        rel = pc.CUTOUTS.get(sku)
        if rel and os.path.isfile(os.path.join(pc._DIR, rel)):
            return True
    except Exception:
        pass
    extra = _EXTRA_CUTOUTS.get(sku)
    return bool(extra and os.path.isfile(extra))


def in_stock(sku: str) -> bool:
    try:
        from content_generator.core.shopify_catalog import get_product
        return (get_product(sku) or {}).get("in_stock", True) is not False
    except Exception:
        return True


def eligible() -> list[str]:
    pool = [s for s in ROTATION if renderable(s) and in_stock(s)]
    return pool or [s for s in ROTATION if renderable(s)] or ["bold"]


def _ledger_path() -> str:
    return os.getenv("PUBLISH_LEDGER_PATH", os.path.join(os.getenv("LEARNING_DIR", "output/learning"),
                                                         "publishing_ledger.json"))


def feed_history(before: str | None = None, *, ledger_path: str | None = None,
                 output_dir: str = "output") -> list[tuple[str, str]]:
    """[(content_date, sku)] for feed posts before ``before`` (ISO date), oldest first.

    Live ledger records win; a day the ledger cannot name falls back to that
    day's content pack ``featured_product``.
    """
    days: dict[str, str] = {}
    if ledger_path is None and os.getenv("SKU_ROTATION_HISTORY", "1") == "0":
        return []  # tests: no dependence on the repo's real run history or the date
    try:
        with open(ledger_path or _ledger_path(), encoding="utf-8") as f:
            records = (json.load(f) or {}).get("records") or {}
    except Exception:
        records = {}
    for rec in records.values():
        if not isinstance(rec, dict) or rec.get("status") not in LIVE:
            continue
        if str(rec.get("asset") or "") not in FEED_ASSETS:
            continue
        date = str(rec.get("content_date") or "")[:10]
        sku = norm((rec.get("creative") or {}).get("product")
                   or (rec.get("posted_snapshot") or {}).get("featured_product"))
        if date and sku and (before is None or date < before):
            days.setdefault(date, sku)
    for path in glob.glob(os.path.join(output_dir, "content_????-??-??.json")):
        date = os.path.basename(path)[8:18]
        if date in days or (before is not None and date >= before):
            continue
        try:
            with open(path, encoding="utf-8") as f:
                sku = norm((json.load(f) or {}).get("featured_product"))
        except Exception:
            sku = None
        if sku:
            days[date] = sku
    return sorted(days.items())


def choose(day_number: int, *, preferred=None, history: list[tuple[str, str]] | None = None,
           pool: list[str] | None = None) -> str:
    """The jar for this day. ``history`` must hold earlier days only."""
    pool = list(pool or eligible())
    history = list(history or [])
    last = history[-1][1] if history else None
    cand = [s for s in pool if s != last] or pool
    counts = Counter(s for _, s in history[-BALANCE_WINDOW:])
    fewest = min(counts.get(s, 0) for s in cand)
    want = norm(preferred)
    # The plan pick stands unless it repeats yesterday or is clearly over-used.
    if want in cand and counts.get(want, 0) <= fewest + 1:
        return want
    offset = int(day_number or 0) % len(ROTATION)
    order = {s: (ROTATION.index(s) - offset) % len(ROTATION) for s in ROTATION}
    return min(cand, key=lambda s: (counts.get(s, 0), order.get(s, 99)))


def featured_for_day(day_number: int, preferred=None, on_date: str | None = None) -> str:
    """Display name of the day's featured jar (what the copy and the image both use)."""
    if on_date is None:
        try:
            from content_generator.core.ist_dates import today_ist
            on_date = today_ist().isoformat()
        except Exception:
            on_date = _dt.date.today().isoformat()
    try:
        sku = choose(day_number, preferred=preferred, history=feed_history(on_date))
    except Exception as exc:
        logger.warning("[sku-rotation] fell back to the plan pick: %s", exc)
        sku = norm(preferred) or "bold"
    if norm(preferred) and sku != norm(preferred):
        logger.info("[sku-rotation] %s -> %s (no back-to-back repeat / ledger balance)", preferred, DISPLAY[sku])
    return DISPLAY.get(sku, str(preferred or "Bold"))


def sku_for_render(day: int, output_dir: str = "output") -> str:
    """Fallback when a renderer is handed no SKU: the day's jar, never a fixed one.

    The day's content pack is the source of truth (the copy names that jar);
    the rotation is used only when no pack is on disk.
    """
    date = (os.getenv("CREATIVE_ASSET_DATE") or "").strip()[:10]
    if not date:
        try:
            from content_generator.core.ist_dates import today_ist
            date = today_ist().isoformat()
        except Exception:
            date = _dt.date.today().isoformat()
    try:
        with open(os.path.join(output_dir, f"content_{date}.json"), encoding="utf-8") as f:
            sku = norm((json.load(f) or {}).get("featured_product"))
        if sku and renderable(sku):
            return sku
    except Exception:
        pass
    return norm(featured_for_day(day, on_date=date)) or eligible()[0]
