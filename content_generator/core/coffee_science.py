"""Sourced coffee-science content pillar (owner, Hiten, 8 Dec 2026).

General coffee-science posts are allowed: caffeine and alertness, caffeine
timing and sleep, antioxidants in coffee. Rules enforced here:

  * Every science statement must cite a credible source (peer-reviewed study,
    EFSA, FDA, a university). The source goes in the caption, never on screen.
  * No health claim about a Purity Beans product, and no disease, weight-loss,
    detox or medical claim, even when a source is named.
  * The pillar rotates in on fixed weekdays (default Tuesday and Friday, i.e.
    twice a week) on ONE asset (default the Instagram feed post), so product
    posts on the other assets and days are untouched.

The pillar is derived from the pack date and the asset label, so it survives
regeneration and is the same at generation, editorial and publish time. The
existing product-health-claim holds (viral_gate honesty screen, claim_verifier,
product_truth) are not changed; this module only adds checks.
"""
from __future__ import annotations

import datetime as _dt
import logging
import os
import re

logger = logging.getLogger(__name__)

PILLAR = "coffee_science"
HOLD_PREFIX = "coffee science"
DEFAULT_WEEKDAYS = "tue,fri"
DEFAULT_ASSETS = "instagram_post"
_WEEKDAY_NAMES = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}

# Curated, verified sources. Each topic lists the facts the copy may state and
# the exact citation line for the caption. No percentages (unsupported-statistic
# screen and the blanket percent ban), no disease wording.
TOPICS: list[dict] = [
    {
        "id": "caffeine_alertness",
        "topic": "Caffeine and alertness",
        "facts": [
            "EFSA's panel concluded that a cause and effect relationship has been established between the consumption of caffeine and increased alertness, in healthy adults at doses of at least 75 mg.",
        ],
        "citation": "Source: EFSA NDA Panel, Scientific Opinion on caffeine and increased alertness and attention, EFSA Journal 2011;9(4):2054.",
        "match": [r"\bEFSA\b", r"\b2054\b"],
    },
    {
        "id": "caffeine_sleep",
        "topic": "Caffeine timing and sleep",
        "facts": [
            "In a randomised, placebo-controlled study, a moderate dose of caffeine taken 6 hours before bedtime still disturbed sleep compared with placebo.",
            "The authors concluded this supports sleep-hygiene advice to avoid substantial caffeine for at least 6 hours before bed.",
        ],
        "citation": "Source: Drake C, Roehrs T, Shambroom J, Roth T. Caffeine effects on sleep taken 0, 3, or 6 hours before going to bed. J Clin Sleep Med. 2013;9(11):1195-1200.",
        "match": [r"\bDrake\b", r"\bJ(?:ournal of)? Clin(?:ical)? Sleep Med"],
    },
    {
        "id": "coffee_antioxidants",
        "topic": "Antioxidants in coffee",
        "facts": [
            "In a Norwegian dietary study, coffee was the single greatest contributor to total antioxidant intake, ahead of fruits, tea, wine, cereals and vegetables.",
        ],
        "citation": "Source: Svilaas A, Sakhi AK, Andersen LF, et al. Intakes of antioxidants in coffee, wine, and vegetables are correlated with plasma carotenoids in humans. J Nutr. 2004;134(3):562-567.",
        "match": [r"\bSvilaas\b", r"\bJ(?:ournal of)? Nutr"],
    },
]

# Credible-source families. A "Source:" line must name one of these.
_CREDIBLE = re.compile(
    r"\bEFSA\b|European Food Safety Authority|\bFDA\b|U\.S\. Food and Drug Administration|"
    r"\bWHO\b|World Health Organization|\bNIH\b|National Institutes of Health|"
    r"\bPubMed\b|\buniversit(?:y|ies)\b|\bcollege\b|\binstitute\b|"
    r"\bpeer[- ]reviewed\b|\bjournal\b|\bJ\b\.? ?(?:Clin|Nutr)\b|"
    r"\b(?:Sleep|Nutrients|BMJ|Lancet|Nature|Cochrane)\b|"
    r"\b(?:Drake|Svilaas|Clark|Gardiner|Nehlig|Smith)\b.{0,40}\b(?:19|20)\d{2}\b",
    re.I,
)
_SOURCE_LINE = re.compile(r"^\s*(?:sources?|references?|study|citation)\s*[:\-–]\s*(.+)$", re.I | re.M)
_URL = re.compile(r"(?:https?://|www\.)\S+|\b[a-z0-9-]+\.(?:com|in|org|gov|edu)/\S*", re.I)

_SCIENCE_TERMS = re.compile(
    r"\b(?:caffeine|antioxidants?|polyphenols?|chlorogenic|alertness|alert|"
    r"sleep|circadian|half[- ]life|study|studies|research(?:ers)?|scientists?|"
    r"EFSA|FDA)\b",
    re.I,
)
_PRODUCT = re.compile(
    r"\b(?:purity\s+beans|purica|purista|ultra\s+blend|bold|prima|gourmet\s+duo|"
    r"variety\s+box|our\s+(?:coffee|jar|jars|instant\s+coffee|blend))\b",
    re.I,
)
# Outcome / benefit language that becomes a product health claim next to a SKU.
_OUTCOME = re.compile(
    r"\b(?:health(?:y|ier)?|benefits?|alertness|alert|focus|sleep|antioxidants?|"
    r"boost\w*|energy|metaboli\w*|immun\w*|detox\w*|weight|fat|cure\w*|treat\w*|"
    r"prevent\w*|protect\w*|disease\w*|cancer|diabet\w*|cholesterol|blood\s+pressure|"
    r"heart|longevity|medic\w*|doctor\w*)\b",
    re.I,
)
# Always prohibited, sourced or not.
_PROHIBITED = [
    (re.compile(r"\b(?:cure|cures|cured|treat|treats|heal|heals)\b", re.I), "medical claim"),
    (re.compile(r"\b(?:disease|cancer|diabet\w*|cholesterol|blood\s+pressure|heart\s+disease)\b", re.I),
     "disease claim"),
    (re.compile(r"\b(?:weight[\s-]+loss|lose\s+weight|losing\s+weight|burn(?:s|ing)?\s+fat|fat[\s-]+burning)\b", re.I),
     "weight-loss claim"),
    (re.compile(r"\bdetox\w*\b", re.I), "detox claim"),
    (re.compile(r"\b(?:medic(?:al|ine)|clinically\s+proven|doctor[- ]recommended|doctors?\s+recommend)\b", re.I),
     "medical claim"),
    (re.compile(r"\b(?:boosts?\s+(?:immunity|metabolism)|immunity)\b", re.I), "health claim"),
]
_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")

# Fields that are rendered on the image / video.
_ONSCREEN_KEYS = ("image_hook", "on_screen", "overlay", "overlay_text", "hook_text_overlay",
                  "image_text", "headline_overlay", "subtext")
# Caption-side fields where the citation belongs.
_CAPTION_KEYS = ("caption", "body", "description", "text", "content")


def _enabled() -> bool:
    return os.getenv("COFFEE_SCIENCE_PILLAR", "1").strip().lower() not in ("0", "false", "off", "no")


def science_weekdays() -> set[int]:
    raw = os.getenv("COFFEE_SCIENCE_WEEKDAYS", DEFAULT_WEEKDAYS)
    out = set()
    for tok in re.split(r"[,\s]+", raw.lower()):
        if tok[:3] in _WEEKDAY_NAMES:
            out.add(_WEEKDAY_NAMES[tok[:3]])
    return out


def carrier_assets() -> set[str]:
    raw = os.getenv("COFFEE_SCIENCE_ASSETS", DEFAULT_ASSETS)
    return {t.strip() for t in raw.split(",") if t.strip()}


def _as_date(value) -> _dt.date | None:
    if isinstance(value, _dt.datetime):
        return value.date()
    if isinstance(value, _dt.date):
        return value
    s = str(value or "").strip()
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        try:
            return _dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    try:
        from content_generator.core.ist_dates import content_date_iso
        iso = content_date_iso(s)
        return _dt.date.fromisoformat(iso) if iso else None
    except Exception:
        return None


def pack_date(content: dict | None) -> _dt.date | None:
    if not isinstance(content, dict):
        return None
    d = _as_date(content.get("date"))
    if d:
        return d
    try:
        day = content.get("day_number")
        if day not in (None, ""):
            from content_generator.rotation import CONTENT_ENGINE_START_DATE
            return CONTENT_ENGINE_START_DATE + _dt.timedelta(days=int(day))
    except Exception:
        pass
    return None


def is_science_day(on_date) -> bool:
    d = _as_date(on_date)
    return bool(_enabled() and d and d.weekday() in science_weekdays())


def is_science_piece(label: str, on_date=None, piece: dict | None = None, content: dict | None = None) -> bool:
    """True when this asset on this pack date carries the coffee-science pillar."""
    if not _enabled():
        return False
    if str(label or "").strip() not in carrier_assets():
        return False
    # Pre-vetted evergreen / emergency fallback pieces are never science pieces:
    # they are the safety net for days when every LLM provider fails, and holding
    # them for a missing source would silence the fallback (fallback safety suite).
    if isinstance(piece, dict) and "evergreen" in str(piece.get("source") or "").lower():
        return False
    d = _as_date(on_date) or pack_date(content)
    if d is None and isinstance(piece, dict):
        d = pack_date(piece)
    return bool(d and d.weekday() in science_weekdays())


def topic_for(on_date) -> dict:
    """Rotate topics across science days so consecutive pillar posts differ."""
    d = _as_date(on_date) or _dt.date.today()
    weekdays = sorted(science_weekdays()) or [1, 4]
    per_week = len(weekdays)
    idx_in_week = weekdays.index(d.weekday()) if d.weekday() in weekdays else 0
    n = d.isocalendar()[1] + d.year * 53
    return TOPICS[(n * per_week + idx_in_week) % len(TOPICS)]


def prompt_block(label: str, on_date) -> str:
    if not is_science_piece(label, on_date):
        return ""
    t = topic_for(on_date)
    facts = "\n".join(f"  - {f}" for f in t["facts"])
    return (
        "COFFEE-SCIENCE PILLAR (owner-approved general coffee science; this piece only):\n"
        f"- This Instagram feed post is today's coffee-science piece. Topic: {t['topic']}.\n"
        "- Teach the science of coffee in general. Make only these sourced science statements, in your own words:\n"
        f"{facts}\n"
        "- Put this exact citation on its own line in the CAPTION, after the lesson and before the hashtags:\n"
        f"  {t['citation']}\n"
        "- The source goes in the caption only. Never put a source, citation or URL on the image: keep image_hook "
        "free of 'Source:' and links, and do not end the caption with the citation (the last caption line can be "
        "drawn on the image, so let the hashtags be the last line).\n"
        "- No health claim about any Purity Beans product: do not say a Purity Beans jar boosts alertness, helps "
        "sleep, is rich in antioxidants, or has any health benefit. Purity Beans appears only as a soft end card "
        "with a true jar fact (Ultra Blend is 80% Arabica and 20% chicory).\n"
        "- No disease, weight-loss, detox or medical claims, even with a source.\n"
        "- Do not add numbers, percentages or statistics beyond the facts above. Never write banned wording "
        "(fresh, lab tested, single-origin, bean wording, factory in Punjab, fully)."
    )


def stamp(piece: dict, label: str, on_date) -> None:
    """Record the pillar on the piece for audits (the validator never relies on it)."""
    if isinstance(piece, dict) and is_science_piece(label, on_date, piece):
        piece["content_pillar"] = PILLAR
        piece["science_topic"] = topic_for(on_date)["id"]


def _onscreen_texts(piece: dict) -> list[str]:
    out: list[str] = []
    for k in _ONSCREEN_KEYS:
        v = piece.get(k)
        if isinstance(v, str) and v.strip():
            out.append(v)
    for lk in ("slides", "frames", "scenes"):
        for item in piece.get(lk) or []:
            if isinstance(item, dict):
                for k in ("on_screen", "overlay", "text"):
                    v = item.get(k)
                    if isinstance(v, str) and v.strip():
                        out.append(v)
    # The IG feed image draws the last caption line as its subtext.
    cap = str(piece.get("caption") or "")
    lines = [ln for ln in cap.splitlines() if ln.strip() and not _URL.search(ln)]
    if len(lines) > 1:
        out.append(lines[-1])
    return out


def _caption_text(piece: dict) -> str:
    return "\n".join(str(piece.get(k) or "") for k in _CAPTION_KEYS if isinstance(piece.get(k), str))


def source_lines(text: str) -> list[str]:
    return [m.group(1).strip() for m in _SOURCE_LINE.finditer(str(text or ""))]


def findings(piece: dict, label: str, on_date=None, content: dict | None = None,
             posted_text: str | None = None) -> list[str]:
    """Reasons to hold a coffee-science piece. Empty list = passes (or not a science piece)."""
    if not isinstance(piece, dict) or not is_science_piece(label, on_date, piece, content):
        return []
    issues: list[str] = []
    # When the caller hands over the exact outbound text, that text is what goes
    # live, so the citation must be in it (not only in a stored caption).
    if posted_text is not None and str(posted_text).strip():
        caption = str(posted_text)
    else:
        caption = _caption_text(piece)
    from content_generator.core.product_truth import piece_copy_text
    full = piece_copy_text(piece) + ("\n" + str(posted_text) if posted_text else "")

    cited = [s for s in source_lines(caption) if _CREDIBLE.search(s)]
    if not cited:
        any_source = source_lines(caption)
        if any_source:
            issues.append(f"{HOLD_PREFIX}: source line does not name a credible source "
                          "(peer-reviewed study, EFSA, FDA or a university)")
        else:
            issues.append(f"{HOLD_PREFIX}: missing source — add a 'Source:' line in the caption "
                          "citing a peer-reviewed study, EFSA, FDA or a university")
    for s in cited:
        if _URL.search(s):
            issues.append(f"{HOLD_PREFIX}: cite the source by name, not as a URL")
            break

    for text in _onscreen_texts(piece):
        if _SOURCE_LINE.search(text) or re.search(r"\bsources?\s*:", text, re.I):
            issues.append(f"{HOLD_PREFIX}: source on screen — the citation belongs in the caption only")
            break
    for text in _onscreen_texts(piece):
        if _URL.search(text):
            issues.append(f"{HOLD_PREFIX}: URL on screen")
            break

    for sentence in _SENTENCE.split(full):
        s = sentence.strip()
        if not s or _SOURCE_LINE.match(s):
            continue
        for rx, why in _PROHIBITED:
            if rx.search(s):
                issues.append(f"{HOLD_PREFIX}: {why} is not allowed, even with a source: {s[:120]}")
                break
        if _PRODUCT.search(s) and _SCIENCE_TERMS.search(s) and _OUTCOME.search(s):
            issues.append(f"{HOLD_PREFIX}: health claim about a Purity Beans product: {s[:120]}")
    return list(dict.fromkeys(issues))


def hold_reason(piece: dict, label: str, on_date=None, content: dict | None = None,
                posted_text: str | None = None) -> str:
    hits = findings(piece, label, on_date, content, posted_text)
    return hits[0] if hits else ""
