"""
Competitor & Meta Ad Library intelligence module.

Combines:
  1. Runtime entries in ``output/learning/competitors.json`` (or ``COMPETITOR_DATA_PATH``)
     from manual logs, pasted/exported Meta Ad Library snapshots, or the
     optional official Graph API (``META_AD_LIBRARY_TOKEN``).
  2. A curated baseline bank of proven, long-running Indian coffee Meta Ad
     Library hook mechanisms (Sleepy Owl, Country Bean, Rage Coffee, Blue Tokai,
     Bevzilla) pre-scrubbed for Purity Beans brand-truth compliance.

All prompt output strips competitor brand names and banned wording so daily
Reels, Stories, Carousels, and Posts adapt only the winning structural hook
and visual pacing without knocking competitors or failing copy gates.
"""
from __future__ import annotations

import json
import logging
import os
import re
from typing import Any

from content_generator.core.ist_dates import today_ist

logger = logging.getLogger(__name__)

# Tracked Indian coffee competitors (used for tagging/scrubbing, never echoed into copy)
TRACKED_COMPETITORS = [
    "Nescafe India",
    "Bru Coffee",
    "Continental Coffee",
    "Rage Coffee",
    "Blue Tokai",
    "Sleepy Owl",
    "Third Wave Coffee",
    "Country Bean",
    "Bevzilla",
]

_COMPETITOR_NAMES_RE = re.compile(
    r"\b(?:"
    r"nescaf[eé](?:\s+india)?|nestl[eé]|bru(?:\s+coffee)?|"
    r"continental(?:\s+coffee)?|rage(?:\s+coffee)?|blue\s+tokai|"
    r"sleepy\s+owl|third\s+wave(?:\s+coffee)?|country\s+bean|"
    r"bevzilla|davidoff|lavazza|starbucks"
    r")\b",
    re.I,
)
_BANNED_COPY_RE: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b100\s*(?:%|percent\b|per\s*cent\b)", re.I), "pure"),
    (re.compile(r"\bfresh(?:ly|ness)?\b", re.I), "clean"),
    (re.compile(r"\blab[\s-]?tested\b", re.I), "verified"),
    (re.compile(r"\bzero[\s-]+acidity\b", re.I), "smooth"),
    (re.compile(r"\bsingle[\s-]+origin\b", re.I), "curated"),
    (re.compile(r"\bsmall[\s-]+batch(?:es)?\b", re.I), "carefully crafted"),
    (re.compile(r"\borganic\b", re.I), "clean"),
    (re.compile(r"\bfree[\s-]+(?:samples?|trial[\s-]+sachets?)\b", re.I), "starter packs"),
    (re.compile(r"\bgiveaways?\b", re.I), "bundles"),
    (re.compile(r"(?<!purity )\bcoffee[\s-]+beans?\b|(?<!purity )\bbeans?\b", re.I), "coffee"),
)

# Proven Indian coffee Meta Ad Library patterns (offline-safe, pre-vetted).
_BASELINE_AD_PATTERNS: list[dict[str, Any]] = [
    {
        "id": "meta_lib_sleepy_owl_bitterness",
        "competitor": "Sleepy Owl",
        "post_type": "reel",
        "platform": "meta_ad_library",
        "source": "meta_ad_library",
        "days_active": 90,
        "views": 0,
        "offer_angle": "starter discovery box",
        "hook_text": "Tired of harsh, bitter cups at home? Try smooth instant brew in thirty seconds.",
        "mechanism": "Open on the bitterness pain point in seconds 0-2, then show clean micro-granule dissolve and creamy crema.",
    },
    {
        "id": "meta_lib_country_bean_cafe_price",
        "competitor": "Country Bean",
        "post_type": "reel",
        "platform": "meta_ad_library",
        "source": "meta_ad_library",
        "days_active": 75,
        "views": 0,
        "offer_angle": "multi-jar value bundle",
        "hook_text": "Cafe-style iced coffee at home without paying Rs 300 a glass or owning a machine.",
        "mechanism": "Anchor against Rs 300 cafe drink spend using a 30-second cold-shake pour with zero equipment.",
    },
    {
        "id": "meta_lib_sleepy_owl_10s_froth",
        "competitor": "Sleepy Owl",
        "post_type": "reel",
        "platform": "meta_ad_library",
        "source": "meta_ad_library",
        "days_active": 68,
        "views": 0,
        "offer_angle": "combo pairing",
        "hook_text": "Ten-second frothy iced coffee at your kitchen counter with no equipment.",
        "mechanism": "ASMR ice clink + milk pour macro shot proving instant dissolve speed in cold or warm milk.",
    },
    {
        "id": "meta_lib_rage_coffee_workday",
        "competitor": "Rage Coffee",
        "post_type": "reel",
        "platform": "meta_ad_library",
        "source": "meta_ad_library",
        "days_active": 60,
        "views": 0,
        "offer_angle": "first-order welcome",
        "hook_text": "One clean cup to power a twelve-hour desk day with a smooth finish.",
        "mechanism": "Split-screen workday setup highlighting a transparent back label with no hidden fillers.",
    },
    {
        "id": "meta_lib_blue_tokai_bridge",
        "competitor": "Blue Tokai",
        "post_type": "carousel",
        "platform": "meta_ad_library",
        "source": "meta_ad_library",
        "days_active": 52,
        "views": 0,
        "offer_angle": "variety discovery box",
        "hook_text": "Upgrading your morning coffee ritual does not require an espresso machine.",
        "mechanism": "Three-frame educational bridge comparing messy brew steps vs one clean scoop from an airtight glass jar.",
    },
    {
        "id": "meta_lib_country_bean_label_check",
        "competitor": "Country Bean",
        "post_type": "image",
        "platform": "meta_ad_library",
        "source": "meta_ad_library",
        "days_active": 45,
        "views": 0,
        "offer_angle": "glass jar duo",
        "hook_text": "Check the back label before picking your next morning jar.",
        "mechanism": "Close-up of lead-free glass jar and simple ingredient line building immediate buyer trust.",
    },
    {
        "id": "meta_lib_bevzilla_cold_kit",
        "competitor": "Bevzilla",
        "post_type": "reel",
        "platform": "meta_ad_library",
        "source": "meta_ad_library",
        "days_active": 38,
        "views": 0,
        "offer_angle": "duo pack",
        "hook_text": "Skip the cafe queue with a thirty-second chilled glass at home.",
        "mechanism": "Fast POV kitchen transition from glass-jar lid pop to tall chilled glass.",
    },
]


def _data_path() -> str:
    return os.getenv(
        "COMPETITOR_DATA_PATH",
        os.path.join("output", "learning", "competitors.json"),
    )


def _scrub_for_prompt(text: str) -> str:
    """Remove competitor names and founder-banned claims before prompt injection."""
    clean = " ".join(str(text or "").split())
    if not clean:
        return ""
    clean = _COMPETITOR_NAMES_RE.sub("a category brand", clean)
    for pat, repl in _BANNED_COPY_RE:
        clean = pat.sub(repl, clean)
    return " ".join(clean.split())


def _score_entry(entry: dict) -> float:
    """Rank long-running Meta Ad Library winners alongside high-view posts."""
    days = float(entry.get("days_active") or 0)
    views = float(entry.get("views") or 0)
    return days * 1000.0 + views


# ── Storage ───────────────────────────────────────────────────────────────────

def _load() -> list[dict]:
    path = _data_path()
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, list) else []
        except Exception as e:
            logger.warning("[competitors] Load failed: %s", e)
    return []


def _save(data: list[dict]) -> None:
    path = _data_path()
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data[-500:], f, indent=2, ensure_ascii=False)


# ── Public API ────────────────────────────────────────────────────────────────

def record_competitor_post(
    competitor: str,
    post_type: str,             # reel | carousel | post | story | image
    hook_text: str,
    views: int       = 0,
    likes: int       = 0,
    shares: int      = 0,
    saves: int       = 0,
    notes: str       = "",
    platform: str    = "instagram",
    days_active: int = 0,
    offer_angle: str = "",
    mechanism: str   = "",
    source: str      = "manual",
    ad_id: str       = "",
) -> None:
    """
    Log a high-performing competitor post or Meta Ad Library winner.

    Example:
        record_competitor_post(
            "Sleepy Owl", "reel",
            "Tired of bitter instant coffee?",
            platform="meta_ad_library", days_active=65, offer_angle="starter pack"
        )
    """
    data = _load()
    entry = {
        "competitor":  competitor,
        "post_type":   post_type,
        "hook_text":   hook_text,
        "views":       views,
        "likes":       likes,
        "shares":      shares,
        "saves":       saves,
        "notes":       notes,
        "platform":    platform,
        "days_active": days_active,
        "offer_angle": offer_angle,
        "mechanism":   mechanism,
        "source":      source,
        "recorded_at": today_ist().isoformat(),
    }
    if ad_id:
        entry["ad_id"] = ad_id
    data.append(entry)
    _save(data)
    logger.info(
        "[competitors] Logged '%s' from %s (views=%d, days_active=%d)",
        hook_text[:40], competitor, views, days_active,
    )


def import_ad_library_entries(
    entries: list[dict],
    *,
    replace_by_ad_id: bool = True,
) -> int:
    """Import/upsert Meta Ad Library ad objects into output/competitors.json."""
    if not entries:
        return 0
    existing = _load()
    by_ad_id = {
        str(item["ad_id"]): idx
        for idx, item in enumerate(existing)
        if item.get("ad_id")
    }
    by_sig = {
        (str(item.get("competitor", "")).strip().lower(), str(item.get("hook_text", "")).strip().lower()): idx
        for idx, item in enumerate(existing)
    }

    added = 0
    today = today_ist().isoformat()
    for raw in entries:
        if not isinstance(raw, dict):
            continue
        hook = str(raw.get("hook_text") or raw.get("body") or "").strip()
        competitor = str(raw.get("competitor") or raw.get("page_name") or "").strip()
        if not hook or not competitor:
            continue
        record = {
            "ad_id":       str(raw.get("ad_id") or raw.get("id") or ""),
            "competitor":  competitor,
            "post_type":   str(raw.get("post_type") or raw.get("format") or "reel").lower(),
            "hook_text":   hook[:220],
            "views":       int(raw.get("views") or 0),
            "likes":       int(raw.get("likes") or 0),
            "shares":      int(raw.get("shares") or 0),
            "saves":       int(raw.get("saves") or 0),
            "days_active": int(raw.get("days_active") or 0),
            "offer_angle": str(raw.get("offer_angle") or ""),
            "mechanism":   str(raw.get("mechanism") or raw.get("notes") or ""),
            "notes":       str(raw.get("notes") or ""),
            "platform":    str(raw.get("platform") or "meta_ad_library"),
            "source":      str(raw.get("source") or "meta_ad_library"),
            "recorded_at": str(raw.get("recorded_at") or today),
        }
        ad_id = record["ad_id"]
        sig = (competitor.lower(), hook.lower())
        if ad_id and ad_id in by_ad_id:
            if replace_by_ad_id:
                existing[by_ad_id[ad_id]] = record
                added += 1
        elif sig in by_sig:
            existing[by_sig[sig]] = record
            added += 1
        else:
            existing.append(record)
            if ad_id:
                by_ad_id[ad_id] = len(existing) - 1
            by_sig[sig] = len(existing) - 1
            added += 1

    if added:
        _save(existing)
    return added


def fetch_meta_ad_library(
    brands: list[str] | None = None,
    *,
    country: str = "IN",
    limit_per_brand: int = 5,
) -> list[dict]:
    """
    Optional official Meta Ad Library Graph API fetch (requires ``META_AD_LIBRARY_TOKEN``).
    Never scrapes gated HTML or bypasses anti-bot challenges; degrades cleanly offline.
    """
    token = (os.getenv("META_AD_LIBRARY_TOKEN") or "").strip()
    if not token:
        return []
    try:
        import requests
    except ImportError:
        return []

    targets = brands or ["Sleepy Owl", "Country Bean", "Rage Coffee", "Blue Tokai", "Bevzilla"]
    today = today_ist()
    collected: list[dict] = []
    for brand in targets:
        try:
            resp = requests.get(
                "https://graph.facebook.com/v19.0/ads_archive",
                params={
                    "access_token": token,
                    "search_terms": brand,
                    "ad_reached_countries": json.dumps([country]),
                    "ad_active_status": "ACTIVE",
                    "ad_type": "ALL",
                    "fields": "id,page_name,ad_creation_time,ad_creative_bodies,ad_creative_link_titles",
                    "limit": limit_per_brand,
                },
                timeout=10,
            )
            if resp.status_code != 200:
                logger.debug("[competitors] Meta Ad Library API %s -> HTTP %s", brand, resp.status_code)
                continue
            for item in resp.json().get("data", []):
                bodies = item.get("ad_creative_bodies") or []
                titles = item.get("ad_creative_link_titles") or []
                hook = (bodies[0] if bodies else "") or (titles[0] if titles else "")
                if not hook.strip():
                    continue
                days_active = 0
                created = str(item.get("ad_creation_time") or "")[:10]
                if created:
                    try:
                        import datetime as _dt
                        days_active = max(0, (today - _dt.date.fromisoformat(created)).days)
                    except ValueError:
                        pass
                collected.append({
                    "ad_id": str(item.get("id") or ""),
                    "competitor": str(item.get("page_name") or brand),
                    "post_type": "reel",
                    "hook_text": hook.strip().splitlines()[0][:200],
                    "days_active": days_active,
                    "platform": "meta_ad_library",
                    "source": "meta_ad_library_api",
                })
        except Exception as exc:
            logger.debug("[competitors] Meta Ad Library fetch error for %s: %s", brand, exc)
    return collected


def refresh_meta_ad_library(force: bool = False) -> int:
    """Refresh runtime Meta Ad Library entries when configured with an API token."""
    if not (os.getenv("META_AD_LIBRARY_TOKEN") or "").strip():
        return 0
    if not force:
        today = today_ist().isoformat()
        if any(
            d.get("source") == "meta_ad_library_api" and d.get("recorded_at") == today
            for d in _load()
        ):
            return 0
    fetched = fetch_meta_ad_library()
    return import_ad_library_entries(fetched) if fetched else 0


def _merged_records(include_baseline: bool = True) -> list[dict]:
    stored = _load()
    if not include_baseline:
        return stored
    seen_ids = {str(d["id"]) for d in stored if d.get("id")}
    seen_ad_ids = {str(d["ad_id"]) for d in stored if d.get("ad_id")}
    seen_sigs = {
        (str(d.get("competitor", "")).strip().lower(), str(d.get("hook_text", "")).strip().lower())
        for d in stored
    }
    merged = list(stored)
    for base in _BASELINE_AD_PATTERNS:
        bid = str(base.get("id") or "")
        sig = (base["competitor"].lower(), base["hook_text"].lower())
        if bid and (bid in seen_ids or bid in seen_ad_ids):
            continue
        if sig in seen_sigs:
            continue
        merged.append(dict(base))
    return merged


def get_top_hooks(
    limit: int = 5,
    min_views: int = 0,
    *,
    day_number: int | None = None,
    include_baseline: bool = True,
) -> list[dict]:
    """Return top competitor / Meta Ad Library hooks sorted by longevity + views."""
    data = _merged_records(include_baseline=include_baseline)
    filtered = [d for d in data if int(d.get("views") or 0) >= min_views]
    ranked = sorted(filtered, key=_score_entry, reverse=True)
    if not ranked or limit <= 0:
        return []
    if day_number is None or len(ranked) <= limit:
        return ranked[:limit]
    # Rotate across the top pool daily so creative prompts stay fresh across days.
    pool = ranked[: max(limit * 3, min(len(ranked), 7))]
    start = (abs(int(day_number)) * limit) % len(pool)
    return [pool[(start + idx) % len(pool)] for idx in range(min(limit, len(pool)))]


def format_competitor_context(
    limit: int = 3,
    *,
    day_number: int | None = None,
    include_baseline: bool = True,
) -> str:
    """Format scrubbed Meta Ad Library & competitor patterns for prompt injection."""
    hooks = get_top_hooks(
        limit=limit,
        day_number=day_number,
        include_baseline=include_baseline,
    )
    if not hooks:
        return ""
    lines = [
        "META AD LIBRARY & COMPETITOR WINNERS — adapt the hook structure, pacing, and offer angle into "
        "Purity Beans' verified facts (NEVER name other brands, NEVER knock competitors, do not copy phrasing verbatim):",
    ]
    for h in hooks:
        hook_clean = _scrub_for_prompt(h.get("hook_text", ""))
        if not hook_clean:
            continue
        ptype = str(h.get("post_type") or "reel").upper()
        days = int(h.get("days_active") or 0)
        views = int(h.get("views") or 0)
        if days > 0 and views > 0:
            signal = f"{days}d active ad, {views:,} views"
        elif days > 0:
            signal = f"{days}d active ad"
        else:
            signal = f"{views:,} views on {h.get('platform', 'instagram')}"
        parts = [f"  • [{ptype} | {signal}] Pattern: \"{hook_clean}\""]
        mech = _scrub_for_prompt(h.get("mechanism") or h.get("notes") or "")
        offer = _scrub_for_prompt(h.get("offer_angle") or "")
        if mech:
            parts.append(f"    Mechanism: {mech}")
        if offer:
            parts.append(f"    Offer framing: {offer}")
        lines.extend(parts)
    return "\n".join(lines) if len(lines) > 1 else ""


def get_summary() -> dict:
    """Return a compact summary dict for logging / dashboard use."""
    data = _merged_records(include_baseline=True)
    if not data:
        return {"total_posts_tracked": 0}
    top = get_top_hooks(limit=1)
    return {
        "total_posts_tracked": len(data),
        "competitors_tracked": len({d["competitor"] for d in data}),
        "top_competitor":      top[0]["competitor"] if top else "",
        "top_views":           top[0].get("views", 0) if top else 0,
        "top_days_active":     top[0].get("days_active", 0) if top else 0,
        "top_hook":            _scrub_for_prompt(top[0]["hook_text"])[:60] if top else "",
    }
