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
