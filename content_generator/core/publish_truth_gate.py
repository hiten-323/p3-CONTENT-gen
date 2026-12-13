"""Final truth check on the exact text a publish step is about to post.

Nightly review 8 Dec 2026: growth_reel_fb was REJECTED by brand validation at
15:53 UTC ("Shopify price truth: price ₹369 is not a live Shopify price"), yet
the evening Facebook row 2026-12-08|evening|facebook went VERIFIED_LIVE at
17:18 UTC from the retry-unposted evening slot. The Facebook mirror path
(slots._mirror_to_facebook -> facebook.post_content(message_override=...))
checked only the quality bar on the mirror piece and product truth on the
override text, and the ledger snapshot it recorded was the slot's mapped
label (growth_reel_fb), not the text it sent.

This module is called inside publishing_ledger.publish_with_ledger, the one
wrapper every slot and every path (daily slots, retry-unposted,
publish-recovery, owner override, generate dispatcher) uses, immediately
before the platform call. It checks:
  * the exact outbound text the caller hands over (posted_text), and
  * the posted_snapshot piece that the ledger will record for this post.
Any Shopify price-truth or product-truth finding is a hard block. It never
touches the viral score: VIRAL_SCORE_ADVISORY_FOR_PUBLISH stays as it is.
"""
from __future__ import annotations

import logging
import re

logger = logging.getLogger(__name__)

BLOCK_PREFIX = "prepublish_gate:posted_text_truth_failed"


def _truth_findings(text: str, featured: str) -> list[str]:
    from content_generator.core.product_truth import product_truth_findings
    from content_generator.core.price_truth import price_findings
    out: list[str] = []
    for hit in product_truth_findings(text, featured=featured) or []:
        reason = str(hit.get("reason") if isinstance(hit, dict) else hit)
        if reason and reason not in out:
            out.append(reason)
    for issue in price_findings(text) or []:
        reason = "Shopify price truth: " + str(issue)
        if reason not in out and str(issue) not in " ".join(out):
            out.append(reason)
    return out


# Nightly 9 Dec 2026 live-copy slips (reel_1 and its Facebook copy).
_ORIGINS = (r"chikmagalur|chikkamagaluru|coorg|kodagu|araku|wayanad|nilgiris?|bababudan|sakleshpur|"
            r"malabar|ethiopia\w*|yirgacheffe|colombia\w*|brazil\w*|kenya\w*|sumatra\w*|guatemala\w*|"
            r"costa\s?rica\w*|vietnam\w*|java|kona")
_ORIGIN_TAG = re.compile(r"#\w*(?:" + _ORIGINS + r")\w*", re.I)
# Region claims about our jars: Indian estates only, so a sourced coffee-science line
# about where Arabica first grew is not blocked. Any origin hashtag is blocked.
_IN_ORIGINS = r"chikmagalur|chikkamagaluru|coorg|kodagu|araku|wayanad|nilgiris?|bababudan|sakleshpur|malabar"
_ORIGIN_CLAIM = re.compile(r"\b(?:from|grown in|sourced from|origin(?:ally)?(?: from)?|estates? (?:of|in))\s+(?:the\s+)?(?:"
                           + _IN_ORIGINS + r")\b|\b(?:" + _IN_ORIGINS + r")\s+(?:coffee|arabica|robusta|estates?|origin)\b", re.I)
_PRODUCTION_NOTE = re.compile(
    r"(?im)^\s*[\[(]?\s*(?:audio|sfx|sound(?:\s+design)?|vo|voice[\s-]?over|music|ambient|b[\s-]?roll|"
    r"shot|scene\s*\d*|frame\s*\d*|on[\s-]?screen(?:\s+text)?|visual(?:\s+direction)?|loop\s+note|"
    r"production\s+note|director'?s?\s+note|camera)\s*[:\]\)\-–—]")
_VIDEO_ASK = re.compile(r"\b(?:save|watch|replay|rewatch|share)\s+(?:this|the)\s+(?:reel|video|clip|short)\b"
                        r"|\bwatch\s+(?:till|until|to)\s+the\s+end\b|\bwatch\s+(?:it\s+)?again\b", re.I)
_IG_UTM = re.compile(r"utm_source=instagram\b", re.I)
_REEL_ASSETS = ("reel_1", "reel_2", "growth_reel", "growth_reel_fb")


def live_copy_issues(text: str, platform: str, asset: str = "", *, static: bool = False) -> list[str]:
    """Slips on the exact outbound text: origin claims, production notes, video asks
    on a still, and an Instagram tracking link on Facebook."""
    t = str(text or "")
    out: list[str] = []
    if _ORIGIN_TAG.search(t) or _ORIGIN_CLAIM.search(t):
        hit = (_ORIGIN_TAG.search(t) or _ORIGIN_CLAIM.search(t)).group(0)
        out.append(f"origin claim we cannot back ({hit}); no origin hashtags or region claims")
    m = _PRODUCTION_NOTE.search(t)
    if m:
        out.append(f"audio/production note leaked into the caption ({m.group(0).strip()})")
    plat = str(platform or "").lower()
    if static and _VIDEO_ASK.search(t):
        out.append(f"video wording on a still image ({_VIDEO_ASK.search(t).group(0)})")
    if plat.startswith("facebook") and _IG_UTM.search(t):
        out.append("Facebook caption carries an Instagram tracking link (utm_source=instagram)")
    from content_generator.core.knock_hashtags import knock_hashtags
    knocks = knock_hashtags(t)
    if knocks:
        out.append("hashtag knocks chicory or the category (" + ", ".join(knocks[:4]) + "); "
                   "Ultra Blend is 80% Arabica and 20% chicory and we never attack chicory")
    return out


def _is_static(platform: str, asset: str, content) -> bool:
    plat = str(platform or "").lower()
    label = str(asset or "")
    if isinstance(content, dict) and content.get("_static_post"):
        return True
    # A reel asset published through the image endpoint is a still.
    return plat == "instagram" and label in _REEL_ASSETS


def anecdote_knock_issues(text: str) -> list[str]:
    """Anecdote and competitor-knock findings (core/anecdote_knock), every platform."""
    from content_generator.core.anecdote_knock import findings
    return list(dict.fromkeys(str(f.get("reason") or "") for f in findings(text) if f.get("reason")))


def snapshot_piece_text(content: dict, platform: str, asset: str = "", slot: str = "") -> tuple[str, str]:
    """(label, text) of the piece publish_with_ledger will store as posted_snapshot."""
    from content_generator.core.live_piece_guard import snapshot_from_content
    from content_generator.core.product_truth import piece_copy_text
    snap = snapshot_from_content(content, platform, asset, slot)
    if not snap or not isinstance(snap.get("piece"), dict):
        return "", ""
    return str(snap.get("label") or ""), piece_copy_text(snap["piece"])


def check(content: dict, platform: str, slot: str, asset: str = "",
          posted_text: str | None = None) -> dict:
    """{"allowed": bool, "issues": [...], "checked": [...]}. Exceptions fail closed."""
    checked: list[str] = []
    issues: list[str] = []
    try:
        from content_generator.core.product_truth import featured_product_name
        featured = featured_product_name(content) if isinstance(content, dict) else ""
        if posted_text is not None and str(posted_text).strip():
            checked.append("posted_text")
            issues += [f"posted text: {r}" for r in _truth_findings(str(posted_text), featured)]
            issues += [f"posted text: {r}" for r in anecdote_knock_issues(str(posted_text))]
            issues += [f"posted text: {r}" for r in live_copy_issues(
                str(posted_text), platform, asset, static=_is_static(platform, asset, content))]
        # When the caller hands over the exact outbound text, that text is what
        # goes live; the slot-mapped snapshot piece may be a different piece
        # (8 Dec evening Facebook: snapshot label growth_reel_fb, sent text was
        # the reel_1 mirror). Without an outbound text, the snapshot piece is
        # the best available record of what is posted.
        if posted_text is None or not str(posted_text).strip():
            label, snap_text = snapshot_piece_text(content, platform, asset, slot)
            if snap_text.strip():
                checked.append(f"posted_snapshot:{label}")
                issues += [f"posted_snapshot {label}: {r}" for r in _truth_findings(snap_text, featured)]
                issues += [f"posted_snapshot {label}: {r}" for r in anecdote_knock_issues(snap_text)]
        # Nightly 13 Dec: always check the saved copy of the piece this call
        # records as posted_snapshot, even when the caller handed over the
        # outbound text (a caption can drop the hook / frames / script that the
        # saved piece keeps, and the snapshot is the durable record of the post).
        else:
            label, snap_text = snapshot_piece_text(content, platform, asset, slot)
            if snap_text.strip():
                checked.append(f"posted_snapshot:{label}")
                issues += [f"posted_snapshot {label}: {r}" for r in anecdote_knock_issues(snap_text)]
                issues += [f"posted_snapshot {label}: {r}" for r in live_copy_issues(
                    snap_text, platform, label or asset, static=_is_static(platform, label or asset, content))]
    except Exception as exc:
        logger.exception("[publish-truth] check failed closed for %s/%s", platform, slot)
        return {"allowed": False, "issues": [f"truth_check_error:{type(exc).__name__}"], "checked": checked}
    try:
        issues += _coffee_science_issues(content, platform, asset, slot, posted_text, checked)
    except Exception as exc:
        logger.exception("[publish-truth] coffee-science check failed closed for %s/%s", platform, slot)
        issues.append(f"coffee science: check error ({type(exc).__name__}) — failing closed")
    # de-duplicate while keeping order
    issues = list(dict.fromkeys(issues))
    return {"allowed": not issues, "issues": issues, "checked": checked}


def _coffee_science_issues(content: dict, platform: str, asset: str, slot: str,
                           posted_text: str | None, checked: list[str]) -> list[str]:
    """Sourced coffee-science pillar at publish time, on every path.

    The piece is the posted_snapshot piece this call records (the mirror's
    source piece when the caller named it). A piece is science when it is the
    pillar's carrier asset (default instagram_post) on a pillar weekday
    (default Tue/Fri). The exact outbound text is checked with it.
    """
    from content_generator.core import coffee_science
    from content_generator.core.live_piece_guard import snapshot_from_content
    if not isinstance(content, dict):
        return []
    snap = snapshot_from_content(content, platform, asset, slot) or {}
    label = str(snap.get("label") or asset or "")
    piece = snap.get("piece") if isinstance(snap.get("piece"), dict) else None
    if piece is None and label:
        cand = content.get(label)
        piece = cand if isinstance(cand, dict) else None
    if not coffee_science.is_science_piece(label, content=content, piece=piece):
        return []
    checked.append(f"coffee_science:{label}")
    base = dict(piece or {})
    return coffee_science.findings(base, label, content=content, posted_text=posted_text)
