
"""
Facebook auto-publisher — posts to Facebook Page via Graph API.

Uses the same Meta App as Instagram (shared access token).

Required secrets:
    FACEBOOK_PAGE_ID           — Your Facebook Page ID
                                 Find: facebook.com/your-page → About → Page ID
                                 Or: Graph API Explorer → /me/accounts → find your page id
    FACEBOOK_PAGE_ACCESS_TOKEN — Long-lived Page Access Token
                                 Same token as INSTAGRAM_ACCESS_TOKEN if your IG is
                                 connected to this Facebook Page.
                                 Or set a separate FACEBOOK_PAGE_ACCESS_TOKEN secret.

What gets posted:
    - LinkedIn post text (repurposed) + carousel image
    - Hashtags adapted for Facebook (fewer, broader)
    - Link to p3online.in/shop (Shopify store)

Token tip:
    If you already set INSTAGRAM_ACCESS_TOKEN and both IG + FB are on the same
    Meta App, you can reuse it: FACEBOOK_PAGE_ACCESS_TOKEN = same value.
"""
from __future__ import annotations
from config.api_versions import META_GRAPH_BASE
import logging
import os

logger = logging.getLogger(__name__)

_GRAPH_API = META_GRAPH_BASE


def is_configured() -> bool:
    return bool(os.getenv("FACEBOOK_PAGE_ID")) and bool(
        os.getenv("FACEBOOK_PAGE_ACCESS_TOKEN") or os.getenv("INSTAGRAM_ACCESS_TOKEN")
    )


def _mask_page_token(token: str) -> str:
    from content_generator.publisher.secret_mask import mask_secret
    mask_secret(token)
    return token


def resolve_page_access_token(page_id: str, candidate_token: str) -> str:
    """
    Ensure the token used for Facebook Page publishing is a Page-scoped Access Token.
    If the supplied candidate_token is a User Access Token with pages_manage_posts,
    exchange it via GET /{page_id}?fields=access_token.
    Falls back to INSTAGRAM_ACCESS_TOKEN if it is already a Page token.
    """
    if not page_id or not candidate_token:
        return candidate_token

    try:
        import requests
        # If candidate_token is already a Page Access Token for this page:
        me_resp = requests.get(
            f"{_GRAPH_API}/me",
            params={"fields": "id"},
            headers={"Authorization": f"Bearer {candidate_token}"},
            timeout=10,
        )
        if me_resp.status_code == 200 and str(me_resp.json().get("id")) == str(page_id):
            logger.info("[facebook] candidate_token is already the verified Page Access Token")
            return _mask_page_token(candidate_token)
    except Exception as exc:
        logger.debug("[facebook] Page /me test failed: %s", exc)

    try:
        import requests
        resp = requests.get(
            f"{_GRAPH_API}/{page_id}",
            params={"fields": "access_token"},
            headers={"Authorization": f"Bearer {candidate_token}"},
            timeout=15,
        )
        if resp.status_code == 200:
            resolved = resp.json().get("access_token")
            if resolved:
                logger.info("[facebook] Resolved Page Access Token from Page query")
                return _mask_page_token(resolved)
    except Exception as exc:
        logger.debug("[facebook] Page token resolution failed: %s", exc)

    try:
        import requests
        resp = requests.get(
            f"{_GRAPH_API}/me/accounts",
            headers={"Authorization": f"Bearer {candidate_token}"},
            timeout=15,
        )
        if resp.status_code == 200:
            for item in resp.json().get("data", []):
                if str(item.get("id")) == str(page_id) and item.get("access_token"):
                    logger.info("[facebook] Resolved Page Access Token from /me/accounts")
                    return _mask_page_token(item["access_token"])
    except Exception as exc:
        logger.debug("[facebook] /me/accounts lookup failed: %s", exc)

    # Only fall back to INSTAGRAM_ACCESS_TOKEN if candidate_token was not explicitly set
    # as FACEBOOK_PAGE_ACCESS_TOKEN
    ig_token = os.getenv("INSTAGRAM_ACCESS_TOKEN", "").strip()
    has_explicit_fb_token = bool(os.getenv("FACEBOOK_PAGE_ACCESS_TOKEN", "").strip())
    if not has_explicit_fb_token and ig_token and ig_token != candidate_token:
        try:
            import requests
            resp = requests.get(
                f"{_GRAPH_API}/{page_id}",
                params={"fields": "access_token"},
                headers={"Authorization": f"Bearer {ig_token}"},
                timeout=15,
            )
            if resp.status_code == 200:
                resolved = resp.json().get("access_token")
                if resolved:
                    logger.info("[facebook] Resolved Page Access Token via INSTAGRAM_ACCESS_TOKEN")
                    return _mask_page_token(resolved)
        except Exception:
            pass

    return _mask_page_token(candidate_token)


def post_content(content: dict, day: int = 0,
                 preferred_image: str | None = None,
                 message_override: str | None = None,
                 mirror_piece: dict | None = None,
                 mirror_label: str | None = None,
                 video_path: str | None = None) -> dict:
    """
    Post today's content to Facebook Page.

    preferred_image/message_override let the slot scheduler mirror the
    Instagram post exactly (same image, same caption, same time).

    Returns:
        {"success": bool, "post_id": str, "url": str, "error": str|None}
    """
    if not is_configured():
        logger.info("[facebook] Not configured — FACEBOOK_PAGE_ID or token missing")
        return {"success": False, "post_id": "", "url": "", "error": "not_configured"}

    if message_override:
        # Evening copies a reel/post that already cleared the bar. The
        # facebook_post object is a different piece and is not a bypass.
        if not isinstance(mirror_piece, dict) or not mirror_piece:
            return {"success": False, "post_id": "", "url": "",
                    "error": "prepublish_gate:mirror_source_missing"}
        from content_generator.core.publish_bar import quality_block, reason_code
        block = quality_block(mirror_piece, mirror_label or "")
        if block:
            code = reason_code(block)
            return {"success": False, "post_id": "", "url": "",
                    "error": "prepublish_gate:" + code, "quality": block}
        from content_generator.core.product_truth import featured_product_name, product_truth_findings
        if product_truth_findings(message_override, featured=featured_product_name(content)):
            return {"success": False, "post_id": "", "url": "",
                    "error": "prepublish_gate:product_truth_failed"}
    else:
        from content_generator.publisher.prepublish_gate import authorize_publish
        gate = authorize_publish(content, "facebook")
        if not gate["allowed"]:
            logger.warning("[facebook] Pre-publish gate blocked content: %s", gate["reason"])
            return {"success": False, "post_id": "", "url": "", "error": "prepublish_gate:" + gate["reason"], "gate": gate}


    page_id = os.getenv("FACEBOOK_PAGE_ID", "")
    raw_token = os.getenv("FACEBOOK_PAGE_ACCESS_TOKEN") or os.getenv("INSTAGRAM_ACCESS_TOKEN", "")
    token = resolve_page_access_token(page_id, raw_token)
    message = _no_knock_tags(message_override) if message_override else _build_message(content)
    link    = os.getenv("WEBSITE_URL", "https://p3online.in").rstrip("/") + "/?utm_source=facebook&utm_medium=post&utm_campaign=202610"
    if not message_override:
        try:
            from content_generator.publisher.product_links import featured_slug, tracked_url, with_product_link
            message = with_product_link(message, content, "facebook", day=day, limit=63206)
            _slug = featured_slug(content, day)
            if _slug:
                link = tracked_url(_slug, "facebook")
        except Exception as e:
            logger.debug("[facebook] product link skipped: %s", e)

    # 1. Video upload if provided (e.g. evening growth_reel mirror)
    target_video = video_path or (mirror_piece.get("video_path") if isinstance(mirror_piece, dict) else None)
    if target_video and os.path.exists(target_video):
        hook_title = str((mirror_piece or {}).get("hook") or (mirror_piece or {}).get("hook_text") or "Pure Coffee")
        result = _post_video_to_page(page_id, token, message, target_video, title=hook_title)
        if result["success"]:
            logger.info("[facebook] Day %d video posted | id=%s", day, result["post_id"])
            return result
        logger.warning("[facebook] Video upload failed (%s); attempting image fallback", result.get("error"))

    # Find an image to attach
    image_path = preferred_image or _find_image(content)
    if image_path and os.path.exists(image_path):
        # Nightly 9 Dec: a static FB image must clear the 8.0 visual gate or the post holds.
        from content_generator.creative import static_gate as _sg
        held = _sg.hold(image_path, label="facebook_post")
        if held:
            return held

    result = _post_to_page(page_id, token, message, link, image_path)

    if result["success"]:
        logger.info("[facebook] Day %d posted | id=%s", day, result["post_id"])
    else:
        # A dead page token must not look like a fatal publish. Instagram is
        # the slot that fails the run; Facebook is a mirror.
        logger.warning("[facebook] Day %d failed: %s", day, result["error"])

    return result


def _no_knock_tags(text: str) -> str:
    from content_generator.core.knock_hashtags import strip_knock_hashtags
    return strip_knock_hashtags(text)


def _build_message(content: dict) -> str:
    """Build Facebook post text from content."""
    fb = content.get("facebook_post")
    if isinstance(fb, dict):
        parts = [
            str(fb.get("hook") or "").strip(),
            str(fb.get("body") or "").strip(),
            str(fb.get("community_question") or "").strip(),
            str(fb.get("cta") or "").strip(),
            str(fb.get("hashtags") or "").strip(),
        ]
        text = "\n\n".join(p for p in parts if p)
        if text:
            return _no_knock_tags(text[:63206])
    elif isinstance(fb, str) and fb.strip():
        return _no_knock_tags(fb.strip()[:63206])

    # Fail closed: never publish another platform's copy or generic filler.
    return ""


def _find_image(content: dict) -> str | None:
    """Best Facebook image for this content day that has VERIFIED real-jar provenance.

    The old picker returned the first glob hit (reverse-sorted ``*_{date}.jpg``),
    so the evening mirror could grab any dated render (e.g. a ugc/story frame)
    and then fail the provenance check with ``unregistered_image`` even though
    verified images for the day existed (Oct 17 evening). It also missed the
    undated ``facebook_post_day{N}.jpg`` / ``instagram_post_day{N}.jpg`` names
    the renderer actually writes. Walk every candidate in priority order and
    return the first one that passes the unchanged provenance gate.
    """
    import glob as _glob

    creative_dir = os.getenv("CREATIVE_OUTPUT_DIR", os.path.join("output", "creative"))
    from content_generator.core.ist_dates import asset_date
    today = asset_date(content)
    try:
        day = int((content or {}).get("day_number") or 0)
    except (TypeError, ValueError):
        day = 0

    patterns = []
    if day:
        patterns += [
            os.path.join(creative_dir, f"facebook_post_day{day}.jpg"),
            os.path.join(creative_dir, f"facebook_post_day{day}_{today}.jpg"),
            os.path.join(creative_dir, f"instagram_post_day{day}.jpg"),
            os.path.join(creative_dir, f"instagram_post_day{day}_{today}.jpg"),
            os.path.join(creative_dir, f"carousel_slide_1_day{day}_{today}.jpg"),
            os.path.join(creative_dir, f"carousel_slide_1_day{day}.jpg"),
        ]
    patterns += [
        os.path.join(creative_dir, f"facebook_post_*{today}.jpg"),
        os.path.join(creative_dir, f"instagram_post_*{today}.jpg"),
        os.path.join(creative_dir, f"carousel_slide_1_{today}.jpg"),
        os.path.join(creative_dir, f"carousel_cover_{today}.jpg"),
        os.path.join(creative_dir, f"*_{today}.jpg"),
    ]
    from content_generator.creative.jar_provenance import verify_jar_provenance
    seen: set[str] = set()
    first_existing = None
    for pat in patterns:
        for path in sorted(_glob.glob(pat), reverse=True):
            if path in seen:
                continue
            seen.add(path)
            first_existing = first_existing or path
            if verify_jar_provenance(path).get("verified"):
                return path
    if first_existing:
        logger.warning("[facebook] No provenance-verified image for %s; candidates were unverified", today)
    # Returning the unverified candidate keeps the explicit refusal (and its
    # reason) in _post_to_page instead of silently degrading to a link post.
    return first_existing


def _post_video_to_page(
    page_id: str, token: str, message: str,
    video_path: str, title: str = "",
) -> dict:
    """Post high-retention native video (.mp4) to Facebook Page via Graph API /{page_id}/videos."""
    try:
        import requests
    except ImportError:
        return {"success": False, "post_id": "", "url": "", "error": "requests_not_installed"}

    try:
        if not os.path.exists(video_path) or os.path.getsize(video_path) == 0:
            return {"success": False, "post_id": "", "url": "", "error": "video_missing_or_empty"}

        # Enhance message with follower CTA and shop link if missing
        full_message = message
        if "follow" not in full_message.lower():
            full_message = f"{full_message}\n\n👉 Follow @purepantryprovisions for daily honest roasts & coffee truths."
        if "p3online.in" not in full_message:
            full_message = f"{full_message}\n🛒 Shop Purity Beans: https://p3online.in/?utm_source=facebook&utm_medium=video&utm_campaign=202610"

        with open(video_path, "rb") as f:
            resp = requests.post(
                f"{_GRAPH_API}/{page_id}/videos",
                data={
                    "description": full_message,
                    "title": title or "Pure Pantry Provisions — Pure Coffee",
                },
                files={"source": (os.path.basename(video_path), f, "video/mp4")},
                headers={"Authorization": f"Bearer {token}"},
                timeout=180,
            )

        data = resp.json()
        video_id = data.get("id")
        if video_id:
            url = f"https://www.facebook.com/{page_id}/videos/{video_id}"
            logger.info("[facebook] Video published successfully: %s", url)
            return {"success": True, "post_id": str(video_id), "url": url, "error": None}
        else:
            from content_generator.publisher.secret_mask import redact
            err = redact(data.get("error", {}).get("message", "") or "facebook_video_failed", [token])[:200]
            logger.warning("[facebook] Video upload failed: %s", err)
            return {"success": False, "post_id": "", "url": "", "error": err}

    except Exception as e:
        logger.warning("[facebook] Video upload request error: %s", e)
        return {"success": False, "post_id": "", "url": "", "error": str(e)}


def _post_to_page(
    page_id: str, token: str, message: str,
    link: str, image_path: str | None,
) -> dict:
    """Post text + optional image to Facebook Page."""
    try:
        import requests
    except ImportError:
        return {"success": False, "post_id": "", "url": "", "error": "requests_not_installed"}

    try:
        if image_path and os.path.exists(image_path):
            from content_generator.creative.jar_provenance import verify_jar_provenance
            prov = verify_jar_provenance(image_path)
            if not prov.get("verified"):
                logger.error("[facebook] Refusing to post unverified jar image: %s (%s)", image_path, prov.get("reason"))
                return {"success": False, "post_id": "", "url": "", "error": f"real_jar_unverified: {prov.get('reason')}"}

            # Photo post
            with open(image_path, "rb") as f:
                resp = requests.post(
                    f"{_GRAPH_API}/{page_id}/photos",
                    data={"message": message},
                    files={"source": f},
                    headers={"Authorization": f"Bearer {token}"},
                    timeout=60,
                )
        else:
            # Link post (text + link preview)
            resp = requests.post(
                f"{_GRAPH_API}/{page_id}/feed",
                data={"message": message, "link": link},
                headers={"Authorization": f"Bearer {token}"},
                timeout=20,
            )

        data    = resp.json()
        post_id = data.get("post_id") or data.get("id", "")
        if post_id:
            url = f"https://www.facebook.com/{post_id.replace('_', '/posts/')}"
            return {"success": True, "post_id": post_id, "url": url, "error": None}
        else:
            from content_generator.publisher.secret_mask import redact
            err = redact(data.get("error", {}).get("message", "") or "facebook_post_failed", [token])[:200]
            logger.warning("[facebook] Post failed: %s", err)
            return {"success": False, "post_id": "", "url": "", "error": err}

    except Exception as e:
        logger.warning("[facebook] Request error: %s", e)
        return {"success": False, "post_id": "", "url": "", "error": str(e)}


def _today() -> str:
    from content_generator.core.ist_dates import today_ist
    return today_ist().isoformat()
