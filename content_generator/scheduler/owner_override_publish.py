"""Owner-override publisher: publish named, already-generated pieces once.

Run by `.github/workflows/owner-override-publish.yml` (workflow_dispatch only).
With empty ``OWNER_OVERRIDE_TARGETS`` this does nothing and exits 0.

For each named label (reel_1, growth_reel, growth_reel_fb, instagram_post, carousel,
facebook_post, linkedin_post, yt_short, evening_yt_short) it publishes the STORED
piece for the given content date through the normal publisher and ledger path.
Only the viral-side holds are skipped (see content_generator/core/owner_override).
Nothing is regenerated or rewritten. The only edit is adding the pipeline's own
dated UTM tags to store links that carry none (the product-truth gate requires
them). Every publish is stamped ``owner_override`` + the approving message in the
ledger, publish_log.json and published_posts.json.

Env: OWNER_OVERRIDE_TARGETS, OWNER_OVERRIDE_DATE, OWNER_OVERRIDE_APPROVAL,
     OWNER_OVERRIDE_PACK_REF (optional engine-state commit to read the pack from).
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import os
import re
import subprocess
import sys

from content_generator.core import owner_override

log = logging.getLogger("owner_override_publish")

_HEX = re.compile(r"^[0-9a-f]{7,40}$")
_TRAIL = ".,;:!?"


def load_pack(date: str, pack_ref: str = "") -> dict:
    """The stored pack for `date`. With pack_ref, read it from that engine-state commit."""
    if pack_ref:
        ref = pack_ref.strip().lower()
        if not _HEX.match(ref):
            raise ValueError("pack_ref must be a hex commit id")
        shown = None
        for fetch in (["fetch", "--no-tags", "--depth=300", "origin", "engine-state"],
                      ["fetch", "--no-tags", "--depth=1", "origin", ref]):
            subprocess.run(["git", *fetch], check=False, capture_output=True, text=True, timeout=240)
            shown = subprocess.run(["git", "show", f"{ref}:output/content_{date}.json"],
                                   capture_output=True, text=True, timeout=60)
            if shown.returncode == 0:
                break
        if not shown or shown.returncode != 0:
            raise FileNotFoundError(f"pack output/content_{date}.json not found at {ref}")
        content = json.loads(shown.stdout)
    else:
        path = os.path.join("output", f"content_{date}.json")
        with open(path, encoding="utf-8") as fh:
            content = json.load(fh)
    if not isinstance(content, dict):
        raise ValueError("pack is not a JSON object")
    if str(content.get("date") or "")[:10] not in ("", date):
        raise ValueError(f"pack date {content.get('date')} != {date}")
    # Same in-memory hygiene the recovery loader applies to stored packs.
    from content_generator.core.draft_purge import purge_banned_drafts
    from content_generator.scheduler.publish_recovery import normalize_handle
    purge_banned_drafts(content)
    normalize_handle(content)
    return content


def add_dated_utm(piece, label: str, date: str) -> int:
    """Add the pipeline's own dated UTM tags to store links that carry none. Returns links changed."""
    from content_generator.core import utm
    platform = {"linkedin_post": "linkedin", "yt_short": "youtube", "evening_yt_short": "youtube",
                "reel_1": "instagram", "growth_reel": "instagram", "instagram_post": "instagram",
                "carousel": "instagram", "facebook_post": "facebook",
                "growth_reel_fb": "facebook"}.get(label, "social")
    changed = 0

    def fix(text: str) -> str:
        nonlocal changed

        def sub(match):
            nonlocal changed
            raw = match.group(0)
            url = raw.rstrip(_TRAIL)
            tail = raw[len(url):]
            tagged = utm.tag_url(url, utm.source_for(platform), medium="organic_social",
                                 campaign=utm.dated_campaign(platform, date=date))
            if tagged != url:
                changed += 1
            return tagged + tail
        return utm.STORE_LINK.sub(sub, text)

    def walk(node):
        if isinstance(node, dict):
            for key, val in node.items():
                node[key] = walk(val)
        elif isinstance(node, list):
            for i, val in enumerate(node):
                node[i] = walk(val)
        elif isinstance(node, str):
            return fix(node)
        return node

    walk(piece)
    return changed


def _day(content: dict) -> int:
    try:
        return int(content.get("day_number") or 0)
    except (TypeError, ValueError):
        return 0


def _row(res: dict) -> dict:
    res = res if isinstance(res, dict) else {}
    return {
        "success": bool(res.get("success")),
        "skipped": bool(res.get("skipped")),
        "error": str(res.get("error") or "")[:400],
        "id": str(res.get("media_id") or res.get("post_id") or res.get("video_id") or res.get("id") or ""),
        "permalink": str(res.get("permalink") or res.get("url") or ""),
        "ledger_status": str(res.get("ledger_status") or ""),
    }


def _approved(content: dict, label: str):
    """The piece the canonical gates approved for `label` (override active), or (None, reason)."""
    from content_generator.core.editorial_engine import approved_assets
    approved = approved_assets(content)
    if label not in approved:
        return approved, None, (f"{label} did not pass the canonical gate "
                                "(editorial floor, product truth, claims or brand checks)")
    return approved, approved[label], ""


def _publish_instagram_feed(label: str, content: dict, day: int) -> dict:
    """instagram_post or carousel through the same morning feed path the scheduler uses."""
    from content_generator.core.instagram_pause import instagram_paused, paused_result
    approved, piece, why = _approved(content, label)
    if piece is None:
        return {"success": False, "error": why}
    if instagram_paused():
        return paused_result()
    from content_generator.publisher.instagram import _find_carousel_images, is_configured, post_content
    if not is_configured():
        return {"success": False, "error": "instagram_not_configured"}
    filtered = content.copy()
    filtered["carousel"] = approved.get("carousel", {}) if label == "carousel" else {}
    filtered["instagram_post"] = approved.get("instagram_post", {}) if label == "instagram_post" else {}
    imgs = _find_carousel_images(filtered)
    if imgs:
        from content_generator.creative.jar_provenance import verify_creative_suite
        ok, issues = verify_creative_suite(imgs)
        if not ok:
            return {"success": False, "error": "real_jar_unverified — " + "; ".join(issues)}
    from content_generator.publisher.publishing_ledger import publish_with_ledger
    return publish_with_ledger("instagram", filtered, "morning", day,
                               lambda: post_content(filtered, day=day), asset=label)


def _publish_facebook_post(content: dict, day: int) -> dict:
    approved, piece, why = _approved(content, "facebook_post")
    if piece is None:
        return {"success": False, "error": why}
    from content_generator.scheduler import slots
    filtered = content.copy()
    filtered["facebook_post"] = piece
    return slots._mirror_to_facebook(filtered, day, "morning")


def _publish_growth_reel_fb(content: dict, day: int) -> dict:
    approved, piece, why = _approved(content, "growth_reel_fb")
    if piece is None:
        return {"success": False, "error": why}
    from content_generator.scheduler import slots
    out = slots._publish_evening_fb_independent(content, approved, "evening", day, only_asset="growth_reel_fb")
    return out if isinstance(out, dict) else {"success": False, "error": "growth_reel_fb did not clear the publish bar"}


_SHORT_GLOBS = ("short_video_day*_{d}*.mp4", "yt_short_*_{d}*.mp4")


def _isolate_short_files(creative_dir: str, date: str) -> list[tuple[str, str]]:
    """Move every stored Short render for `date` out of the uploader's search path.

    The YouTube uploader picks any ``short_video_day*_<date>.mp4``. Today's file on
    engine-state is the yt_short render, so without this the evening Short would be
    uploaded with another piece's video.
    """
    import glob
    moved = []
    for pattern in _SHORT_GLOBS:
        for path in sorted(glob.glob(os.path.join(creative_dir, pattern.format(d=date)))):
            held = path + ".held_by_override"
            os.replace(path, held)
            moved.append((path, held))
    return moved


def _restore_short_files(moved: list[tuple[str, str]]) -> None:
    for path, held in moved:
        try:
            if os.path.exists(path):
                os.remove(path)  # a render made for the override with the same name
            os.replace(held, path)
        except OSError:
            log.exception("could not restore %s", path)


def _publish_evening_yt_short(content: dict, day: int, date: str) -> dict:
    approved, piece, why = _approved(content, "evening_yt_short")
    if piece is None:
        return {"success": False, "error": why}
    from content_generator.publisher.youtube import find_native_short, is_configured
    if not is_configured():
        return {"success": False, "error": "not_configured"}
    creative_dir = os.getenv("CREATIVE_OUTPUT_DIR", os.path.join("output", "creative"))
    os.makedirs(creative_dir, exist_ok=True)
    moved = _isolate_short_files(creative_dir, str(content.get("date") or date)[:10])
    try:
        from content_generator.creative.short_video import build_short_video
        built = build_short_video(piece, day, on_date=dt.date.fromisoformat(date))
        if not built or not os.path.exists(built):
            return {"success": False, "error": "native_short_not_rendered"}
        import shutil
        canonical = os.path.join(creative_dir, f"short_video_day{day}_{date}.mp4")
        if os.path.abspath(built) != os.path.abspath(canonical):
            shutil.copyfile(built, canonical)
        if os.path.abspath(find_native_short(content) or "") != os.path.abspath(canonical):
            return {"success": False, "error": "native_short_not_rendered"}
        from content_generator.scheduler import slots
        return slots._publish_evening_youtube(content, approved, "evening", day, only_asset="evening_yt_short")
    finally:
        _restore_short_files(moved)


def _publish_text_or_video(label: str, content: dict, day: int, date: str = "") -> dict:
    if label in ("instagram_post", "carousel"):
        return _publish_instagram_feed(label, content, day)
    if label == "facebook_post":
        return _publish_facebook_post(content, day)
    if label == "growth_reel_fb":
        return _publish_growth_reel_fb(content, day)
    if label == "evening_yt_short":
        return _publish_evening_yt_short(content, day, date)
    from content_generator.publisher.publishing_ledger import publish_with_ledger
    if label == "linkedin_post":
        from content_generator.publisher import linkedin
        return publish_with_ledger("linkedin", content, "generate", day,
                                   lambda: linkedin.post_content(content, day=day))
    from content_generator.publisher import youtube
    from content_generator.scheduler.retry_unposted import ensure_yt_video
    if not ensure_yt_video(content):
        return {"success": False, "error": "native_short_not_rendered"}
    return publish_with_ledger("youtube", content, "generate", day,
                               lambda: youtube.post_content(content, day=day))


# The reel each slot owns (core/reel_schedule): growth_reel in the morning, reel_1 in the evening.
_REEL_SLOT = {"reel_1": "evening", "growth_reel": "morning"}


def _publish_reel(content: dict, day: int, date: str, label: str = "reel_1") -> dict:
    from content_generator.scheduler import slots
    approved, piece, why = _approved(content, label)
    if piece is None:
        return {"success": False, "error": why.replace("(editorial floor, product truth, claims or brand checks)",
                                                       "(editorial floor, product truth or claims)")}
    slots._find_hero_video = lambda: None  # publish the stored reel, never a stand-in hero clip
    out = slots._publish_slot_reel(_REEL_SLOT[label], day, content, approved, dt.date.fromisoformat(date),
                                   only_asset=label, allow_image_fallback=False, mirror_facebook=False)
    if isinstance(out, dict) and out.get("contract") is not None:
        held = out["contract"]
        return {"success": False, "skipped": True, "error": "held: " + json.dumps(held, default=str)[:300]}
    res = (out or {}).get("result") if isinstance(out, dict) else None
    return res if isinstance(res, dict) else {"success": False, "error": "no_reel_result"}


def run(targets, date: str, approval: str, pack_ref: str = "") -> dict:
    """Publish `targets` for `date`. Returns {label: row}. Always deactivates on exit."""
    results: dict = {}
    if not targets:
        log.info("owner override: no targets named — nothing to do")
        return results
    content = load_pack(date, pack_ref)
    day = _day(content)
    from content_generator.core.live_piece_guard import live_labels
    from content_generator.publisher.publishing_ledger import records_for_content_date
    owner_override.activate(targets, date, approval)
    try:
        live = live_labels(content, records_for_content_date(date))
        for label in targets:
            piece = content.get(label)
            if not isinstance(piece, dict) or not piece:
                if label == "reel_1" and isinstance(content.get("reels"), list) and content["reels"]:
                    piece = content["reels"][0]
                    content["reel_1"] = piece
                else:
                    results[label] = {"success": False, "error": "no stored piece for this label"}
                    continue
            if label in live:
                results[label] = {"success": False, "skipped": True, "error": "already_live — not posting twice"}
                continue
            blocked = owner_override.waiver_block(piece)
            if blocked:
                results[label] = {"success": False, "error": blocked + " (the override does not waive this)"}
                continue
            tagged = add_dated_utm(piece, label, date)
            if tagged:
                log.warning("owner override: added dated UTM tags to %d link(s) in %s", tagged, label)
            try:
                if label in _REEL_SLOT:
                    res = _publish_reel(content, day, date, label)
                else:
                    res = _publish_text_or_video(label, content, day, date)
            except Exception as exc:  # one piece failing must not stop the others
                log.exception("owner override publish failed for %s", label)
                res = {"success": False, "error": f"{type(exc).__name__}: {exc}"}
            row = _row(res)
            row["utm_links_tagged"] = tagged
            results[label] = row
            log.warning("owner override %s -> %s", label, {k: v for k, v in row.items() if k != "error" or v})
    finally:
        owner_override.deactivate()
    return results


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        targets = owner_override.parse_targets(os.getenv("OWNER_OVERRIDE_TARGETS", ""))
    except ValueError as exc:
        print(f"owner override: {exc}")
        return 2
    if not targets:
        print("owner override: no targets named — nothing to do (default behavior unchanged)")
        return 0
    date = os.getenv("OWNER_OVERRIDE_DATE", "").strip()
    approval = os.getenv("OWNER_OVERRIDE_APPROVAL", "").strip()
    try:
        dt.date.fromisoformat(date)
        results = run(targets, date, approval, os.getenv("OWNER_OVERRIDE_PACK_REF", "").strip())
    except Exception as exc:
        print(f"owner override failed before publishing: {type(exc).__name__}: {exc}")
        return 2
    print("OWNER_OVERRIDE_RESULTS " + json.dumps(results, indent=2, default=str))
    return 0 if all(r.get("success") for r in results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
