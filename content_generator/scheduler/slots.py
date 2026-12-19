"""
Time-slot publishing — different content at its algorithm-optimal time.

The engine's own platform knowledge says:
  - Feed posts / carousels: 7-9 AM IST (commute + morning coffee scroll)
  - Reels: 7-10 PM IST (evening leisure scroll = highest watch time)

So instead of publishing everything at 06:00 IST, the day is split:

  SLOT       UTC cron    IST     WHAT HAPPENS
  generate   43 0 * * *  06:13   Full pipeline: insights, revenue, generate,
                                 editorial, images, LinkedIn/YouTube (blog off by default).
                                 Instagram + Facebook HELD for their windows.
  morning    23 4 * * *  09:53   IG carousel + feed post + Story + growth_reel
                                 + FB mirror (owner-chosen time)
  evening    23 16 * * * 21:53   IG reel_1 + FB mirror (owner-chosen time)

Two reels a day, spread across the day (owner, 2 Nov 2026): growth_reel in
the morning, reel_1 in the evening, reel_2 never. See core/reel_schedule.

Content + images are committed to the repo by the generate run, so the
later stateless CI runs can load and publish them.

Controlled by ENABLE_TIMED_SLOTS=true (set in the workflow). When unset,
legacy behavior (publish everything at 06:00) is preserved.
"""
from __future__ import annotations
import datetime
import glob as _glob
import json
import logging
import os

logger = logging.getLogger(__name__)


def slots_enabled() -> bool:
    return os.getenv("ENABLE_TIMED_SLOTS", "false").lower() == "true"


def get_current_slot(now_utc: datetime.datetime = None) -> str:
    """
    Determine the slot from the current UTC hour.

    Boundaries are derived from core/slot_registry rather than hardcoded here.
    They were hardcoded, and after the crons moved to 04:30/16:30 UTC the old
    "< 2 / < 12 / else" thresholds no longer matched the schedule they were
    meant to describe — a manual dispatch could resolve to a different slot
    than the same time on a cron would.

    Only reached on manual dispatch; scheduled runs set FORCE_SLOT.
    """
    from content_generator.core.slot_registry import SLOTS_BY_ID, slot_from_utc_hour

    forced = os.getenv("FORCE_SLOT")
    if forced in SLOTS_BY_ID:
        logger.info("[slots] Current slot forced by FORCE_SLOT env: %s", forced)
        return forced

    now_utc = now_utc or datetime.datetime.now(datetime.timezone.utc)
    slot = slot_from_utc_hour(now_utc.hour)
    logger.info("[slots] No FORCE_SLOT — derived %s from %02d:00 UTC",
                slot, now_utc.hour)
    return slot


def _load_slot_content(on_date: datetime.date) -> dict | None:
    """Load the content JSON for the IST day this slot is responsible for."""
    date_str = on_date.isoformat()
    path = os.path.join("output", f"content_{date_str}.json")
    if not os.path.exists(path):
        logger.error("[slots] No content file for %s — generate run missing?", path)
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            content = json.load(f)
        from content_generator.core.draft_purge import purge_banned_drafts
        purge_banned_drafts(content)
        from content_generator.scheduler.publish_recovery import normalize_handle
        normalize_handle(content)
        return content
    except Exception as e:
        logger.error("[slots] Could not read content file: %s", e)
        return None


def _load_todays_content() -> dict | None:
    """Load the content JSON saved by this morning's generate run."""
    from content_generator.core.ist_dates import today_ist
    return _load_slot_content(today_ist())


def _find_reel_thumbnail(date_str: str | None = None) -> str | None:
    """Find the reel thumbnail for the content day, not the wall-clock day."""
    from content_generator.core.ist_dates import today_ist
    creative_dir = os.getenv("CREATIVE_OUTPUT_DIR", os.path.join("output", "creative"))
    date_str = date_str or today_ist().isoformat()
    for pattern in (f"reel_1_thumb_*_{date_str}.jpg", f"reel_1*{date_str}.jpg",
                    f"reel_hook_*_{date_str}.jpg"):
        matches = sorted(_glob.glob(os.path.join(creative_dir, pattern)))
        if matches:
            return matches[0]
    return None


def _select_slot_reel(approved: dict, slot: str, skip: set | None = None,
                      only: str = "") -> tuple[str, dict] | None:
    """The one reel this slot owns (core/reel_schedule), if approved and not yet live.

    No substitution: the evening slot never publishes growth_reel or reel_2,
    and the morning slot never publishes reel_1. ``only`` must name the slot's
    own reel, otherwise nothing is selected.
    """
    from content_generator.core.reel_schedule import reel_for_slot
    name = reel_for_slot(slot)
    if not name or not isinstance(approved, dict):
        return None
    if only and only != name:
        return None
    if name in (skip or set()):
        return None
    piece = approved.get(name)
    if isinstance(piece, dict) and piece:
        return name, piece
    return None


def _select_evening_reel(approved: dict, skip: set | None = None, only: str = "") -> tuple[str, dict] | None:
    """Evening reel: reel_1 only. growth_reel moved to the morning; reel_2 is retired."""
    return _select_slot_reel(approved, "evening", skip, only)


def _reel_records(on_date) -> list[dict]:
    from content_generator.scheduler.retry_unposted import records_for_date
    return records_for_date(on_date.isoformat())


def _evening_assets_posted(on_date) -> set[str]:
    """Reels already live for this content day, in any slot. A legacy evening row with no asset is reel_1."""
    from content_generator.core.reel_schedule import posted_reels
    from content_generator.publisher.publishing_ledger import POSTED_STATES
    return set(posted_reels(_reel_records(on_date), POSTED_STATES))


def _feed_assets_to_publish(approved: dict, on_date) -> list[str]:
    """Carousel and the feed post are separate. A bare morning row is the feed post only."""
    from content_generator.publisher.publishing_ledger import POSTED_STATES
    from content_generator.scheduler.retry_unposted import records_for_date
    live = set()
    bare = False
    for record in records_for_date(on_date.isoformat()):
        if record.get("slot") != "morning" or str(record.get("platform") or "").lower() != "instagram":
            continue
        if record.get("status") not in POSTED_STATES:
            continue
        asset = str(record.get("asset") or "").strip()
        if asset:
            live.add(asset)
        else:
            bare = True
    queue = []
    if isinstance(approved.get("carousel"), dict) and approved.get("carousel") and "carousel" not in live:
        queue.append("carousel")
    post = approved.get("instagram_post")
    if isinstance(post, dict) and post and "instagram_post" not in live and not bare:
        queue.append("instagram_post")
    return queue


def _first(piece: dict, *keys: str) -> str:
    """First non-empty value among keys — schemas drift, field names move."""
    for k in keys:
        v = piece.get(k)
        if v is not None and str(v).strip():
            return str(v).strip()
    return ""


def _track(result: dict, content: dict, slot: str, piece: dict) -> None:
    """Register the published media for tomorrow's insights fetch."""
    try:
        if result.get("success") and result.get("media_id"):
            from content_generator.analytics.insights_fetcher import track_published_post

            # The schema field is `hook`. This read `hook_text`/`title`, which
            # exist on neither carousels nor reels, so all 50 tracked posts
            # carried an empty hook and the learning engine had nothing to
            # attribute performance to. Cascade + warn, so a future rename
            # degrades loudly instead of silently emptying the learning log.
            hook = _first(piece, "hook", "chosen_hook", "hook_text", "headline", "title")
            topic = _first(piece, "objective", "angle", "save_mechanic",
                           "hook_archetype", "type")
            # `slot` is the time of day, not a format — it made every record say
            # "morning"/"evening" and made format-level learning impossible.
            # growth_template_id is the structure that should learn from real views.
            fmt = _first(piece, "growth_template_id", "ad_template_id", "type") or slot

            if not hook:
                logger.warning(
                    "[slots] no hook found on %s piece (keys=%s) — this post "
                    "cannot be learned from", slot, sorted(piece.keys())[:12])

            # Log value-vs-product so the 80/20 cap measures what actually
            # published, not what was planned.
            try:
                from content_generator.core.content_balance import (
                    classify_asset, record as record_balance, current_share,
                )
                kind = classify_asset(piece)
                record_balance(f"instagram_{slot}_day{content.get('day_number', 0)}", kind)
                share = current_share()
                logger.info("[slots] published as %s — product share now %.0f%% of last %d",
                            kind, share["share"] * 100, share["n"])
            except Exception as e:
                logger.debug("[slots] content balance logging skipped: %s", e)

            # Classify the attention mechanism at publish time so the learning
            # record can later be grouped by it (ADR-002 Phase 1).
            dims = {}
            try:
                from content_generator.core.scroller_psychology import describe
                dims = describe(piece, content, platform='instagram', fmt=fmt)
            except Exception as e:
                logger.debug("[slots] scroller dimensions unavailable: %s", e)

            track_published_post(
                media_id    = result["media_id"],
                asset_id    = f"instagram_{slot}_day{content.get('day_number', 0)}",
                track       = piece.get("track", "brand"),
                hook        = hook[:120],
                topic       = topic[:120],
                format_used = fmt,
                hashtags    = str(result.get("hashtags_used") or ""),
                kpi_at_creation=piece.get("target_kpi_at_creation", ""),
                policy_version=piece.get("policy_version_at_creation", ""),
                attention_mechanism=dims.get("attention_mechanism") or "",
                scroller_state=dims.get("scroller_state") or "",
                psychology_frame=dims.get("psychology_frame") or "",
                hook_strategy=dims.get("hook_strategy") or "",
                payoff_type=dims.get("payoff_type") or "",
                decision_version=dims.get("decision_version") or "",
            )
    except Exception as e:
        logger.warning("[slots] tracking failed: %s", e)


def _attach_sales_push(result: dict, content: dict, slot: str, day: int) -> None:
    """The campaign story posts on its own contract, including when the feed is held."""
    try:
        from content_generator.campaigns.trial_diwali_push import publish_for_slot
        result["sales_push"] = publish_for_slot(content, slot, day)
    except Exception as e:
        logger.warning("[slots] sales push publish skipped: %s", e)


def _held(slot: str, day: int, content: dict, reason: str) -> dict:
    """
    A deliberate decision NOT to publish, reported as such.

    "Held because nothing passed the gate" and "no contract at all" are
    different states, and the workflow must be able to tell them apart: the
    first is the safety system working, the second is a broken run. Returning a
    bare {"success": False} collapsed them.
    """
    from content_generator.core.publish_contract import build
    logger.warning("[slots] %s slot HELD — %s", slot, reason)
    return build(slot=slot, day=day, expected={}, results={},
                 generation_id=str((content or {}).get("generation_id") or ""),
                 status="held", reason=reason)


def _skipped(slot: str, day: int = 0, reason: str = "") -> dict:
    """
    A deliberate decision that a publish slot is skipped (e.g. dry-run mode or already ran).
    Emits a valid publish contract so CI workflow verification passes cleanly.
    """
    from content_generator.core.publish_contract import build
    logger.info("[slots] %s slot SKIPPED — %s", slot, reason)
    res = build(slot=slot, day=day, expected={}, results={},
                status="skipped", reason=reason)
    res["_skipped"] = True
    return res


def _measure_before_slot(slot: str) -> None:
    """Read due metrics (early/24h/72h/7d) for every platform before this slot posts.

    The generate slot was the only measurement run, so posts were observed once
    a day and the 24h window was routinely missed. Morning and evening slots now
    take a read too, which gives same-day "early" signals. Read-only API calls;
    a failure or timeout here never blocks publishing.
    """
    flag = os.getenv("SLOT_MEASUREMENT", "").strip()
    if flag == "0" or (flag != "1" and os.getenv("PYTEST_CURRENT_TEST")):
        return
    try:
        from content_generator.scheduler.watchdog import run_with_hard_timeout
        from content_generator.scheduler.daily import _do_fetch_insights
        result = run_with_hard_timeout(f"insights_fetch_{slot}", _do_fetch_insights,
                                       timeout_s=int(os.getenv("SLOT_MEASUREMENT_TIMEOUT_S", "150")))
        logger.info("[slots] %s measurement: %s", slot, result)
    except Exception as exc:
        logger.warning("[slots] %s measurement skipped: %s", slot, type(exc).__name__)


def run_publish_slot(slot: str, force_retry: bool = False, on_date: datetime.date | None = None,
                     only_asset: str = "") -> dict:
    """
    Execute a publish-only slot (morning or evening).
    Loads the content day for this slot and posts the slot's asset.

    on_date overrides the clock. Recovery passes yesterday when a delayed
    evening cron crossed midnight.
    """
    from content_generator.core.ist_dates import content_date_for_slot
    from content_generator.scheduler.run_lock import RunLock

    slot_date = on_date or content_date_for_slot(slot)

    # Respect the founder policy dry-run switch here too — the publish slots
    # must honor auto_publish=false, not just the generate slot.
    try:
        from content_generator.core.founder_policy import policy
        if not policy().get("auto_publish", True):
            logger.warning("[slots] auto_publish=false — %s slot generates nothing "
                           "and posts nothing (dry run)", slot)
            return _skipped(slot, reason="auto_publish_disabled")
    except Exception as _e:
        # Fail closed: unreadable policy must never publish.
        logger.error("[slots] policy unreadable (%s) — holding (fail closed)", type(_e).__name__)
        return _skipped(slot, reason="policy_unavailable")

    # Autonomous mode: one idea/day publishes in the generate+morning flow;
    # the evening slot is a deliberate no-op (no second reel/short/story).
    try:
        from content_generator.core.autonomous_gate import autonomous_enabled
        if autonomous_enabled() and slot == "evening":
            logger.info("[slots] autonomous one-idea-per-day — evening slot skipped")
            return _skipped(slot, reason="autonomous_one_idea_per_day")
    except Exception:
        return _skipped(slot, reason="policy_unavailable")

    lock = RunLock(lock_path=os.path.join("output", f".running_{slot}"), for_date=slot_date)
    lock.__enter__()
    retrying_completed_slot = bool(lock.already_ran and force_retry)
    if lock.already_ran and not force_retry:
        logger.info("[slots] %s slot already ran today — skipping", slot)
        return _skipped(slot, reason="already_ran")
    if retrying_completed_slot:
        logger.warning("[slots] %s slot retry requested; platform ledger will suppress prior successes", slot)

    # The lock is taken BEFORE the work and marked completed only after it.
    #
    # This used to call lock.__enter__() and never __exit__(), so RunLock's
    # crash-release path was dead code here: a slot that raised left a lock
    # behind that read as a completed run, and because the workflow reports a
    # skipped slot as green, every later slot that day skipped in silence. The
    # lock file is committed to the repo, so that state outlived the container.
    _measure_before_slot(slot)
    try:
        result = _execute_publish_slot(slot, on_date=slot_date, only_asset=only_asset)
    except Exception:
        lock.release()          # crashed — let the next slot attempt proceed
        raise
    # The slot is done only when it actually published something (or its asset
    # is already live). A HOLD used to mark the lock completed, so on 3 Dec a
    # retry-unposted run that HELD the evening reel at 22:43 IST made the real
    # 21:53 evening cron (delayed to 23:49) skip with "already_ran". A held or
    # failed slot releases its lock so the next slot run can try again; the
    # publishing ledger still prevents duplicate posts.
    if slot_finished(result):
        if not retrying_completed_slot:
            lock.mark_completed()
    elif not retrying_completed_slot:
        logger.info("[slots] %s slot did not publish (%s) — lock released, slot stays due",
                    slot, (result or {}).get("reason") or (result or {}).get("status"))
        lock.release()
    return result


_FINISHED_HOLDS = ("already_published", "already published", "auto_publish_disabled",
                   "auto_publish=false", "autonomous_one_idea_per_day")


def slot_finished(result: dict | None) -> bool:
    """True when the slot's own Instagram asset published or is already live.

    A YouTube Short or a Story that published beside a held reel/feed does not
    finish the slot: the reel/feed is still due, so the slot's next scheduled
    run must not be skipped as already_ran.
    """
    if not isinstance(result, dict):
        return False
    platforms = {str(p) for p in (result.get("published_platforms") or [])}
    if "instagram" in platforms:
        return True
    try:
        from content_generator.core.instagram_pause import instagram_paused
        paused = instagram_paused()
    except Exception:
        paused = False
    if paused and str(result.get("status") or "") == "published":
        return True
    reason = str(result.get("reason") or "").lower()
    return any(token in reason for token in _FINISHED_HOLDS)


def _execute_publish_slot(slot: str, on_date: datetime.date | None = None, only_asset: str = "") -> dict:
    """The slot's actual work. The lock lifecycle belongs to run_publish_slot."""
    # MISSING CONTENT IS A HOLD, NEVER A GENERATION.
    #
    # This used to call run_full_pipeline() when today's file was absent, so a
    # publish slot could generate its own content and post it minutes later —
    # skipping the whole generate-slot pipeline (research, editorial review,
    # image composition) and, when the LLMs were down, publishing an emergency
    # fallback the founder never saw. It also broke correlation: the asset
    # published at 22:00 was not the asset the 06:00 run produced and recorded.
    #
    # A publish slot publishes what generation already produced and validated.
    # If that does not exist, the honest outcome is to publish nothing.
    from content_generator.core.ist_dates import content_date_for_slot, content_matches_today
    slot_date = on_date or content_date_for_slot(slot)
    content = _load_slot_content(slot_date)
    if not content:
        return _held(slot, 0, {}, "no_content_for_today — the generate slot "
                                  "produced nothing; publish slots never generate")

    # Correlation: the loaded file must be the content day this slot owns.
    # A delayed 22:00 IST evening cron often starts after midnight; that run
    # still belongs to yesterday's file, not a file generate has not written.
    fresh, why = content_matches_today(content, today=slot_date)
    if content.get("date") and not fresh:
        # stale_content: why names the file date and today's IST date.
        return _held(slot, content.get("day_number", 0), content, why)

    day = content.get("day_number", 0)

    # Approval gate (fail closed). Autonomous mode: automated safety gate,
    # one piece per platform. Otherwise: only owner-approved exact pieces.
    try:
        from content_generator.core.autonomous_gate import autonomous_enabled, filter_to_autonomous
        if autonomous_enabled():
            from content_generator.core.editorial_engine import approved_assets
            content, _kept, _holds = filter_to_autonomous(content, set(approved_assets(content)))
            if not _kept:
                return _held(slot, day, content, "autonomous_gate_held")
        else:
            from content_generator.core.approval_gate import filter_to_owner_approved
            content, _owner_approved = filter_to_owner_approved(content)
            if not _owner_approved:
                return _held(slot, day, content, "owner_approval_required")
    except Exception:
        return _held(slot, day, content, "owner_approval_required")

    if slot == "morning":
        # Carousel / feed post + Instagram Story — 10:00 IST (owner-chosen)
        from content_generator.core.editorial_engine import approved_assets
        approved = approved_assets(content)
        early_growth_reel = None

        def _hold_feed(reason: str) -> dict:
            # A held feed does not hold the morning reel, the sales story, or
            # any other asset that cleared the 8.0/9.0 bar on its own (3 Dec:
            # a repaired 8.7/9.12 Story never posted because the carousel was held).
            independent = {}
            if only_asset in ("", "stories"):
                independent = publish_cleared_independents(content, approved, slot, day)
            if only_asset != "stories":
                logger.info("[slots] morning growth_reel (feed held): %s",
                            early_growth_reel if early_growth_reel is not None
                            else _morning_reel(content, day, slot_date, only_asset))
            held = _held(slot, day, content, reason)
            if independent:
                held["independent"] = independent
                live = [name for name, r in independent.items()
                        if isinstance(r, dict) and r.get("success") and not r.get("skipped")]
                if live:
                    logger.info("[slots] morning feed held (%s) but published independently: %s",
                                reason, live)
            _attach_sales_push(held, content, slot, day)
            return held

        if only_asset == "stories":
            # Recovery of a cleared Story only (e.g. carried across midnight IST).
            return _hold_feed("story_only_recovery")

        if only_asset == "growth_reel":
            # Nightly 13 Dec: retry-unposted gives an approved growth_reel its chance
            # before regenerating other targets. Only the morning reel runs here.
            gr = _morning_reel(content, day, slot_date, only_asset)
            logger.info("[slots] morning growth_reel (only_asset): %s", gr)
            return {"slot": slot, "status": "growth_reel_only", "growth_reel": gr}

        # Nightly 13 Dec: publish the morning reel BEFORE the feed / Facebook /
        # Story work, which can take longer than the time left in its window
        # (13 Dec: growth_reel reached at 22:20 IST, window closed 21:53 IST).
        early_growth_reel = None
        if not only_asset:
            early_growth_reel = _morning_reel(content, day, slot_date, "")
            logger.info("[slots] morning growth_reel (before feed): %s", early_growth_reel)

        if "carousel" not in approved and "instagram_post" not in approved:
            return _hold_feed("canonical_validation_failed")

        feed_queue = _feed_assets_to_publish(approved, slot_date)
        from content_generator.core.instagram_pause import instagram_paused
        ig_paused = instagram_paused()
        if ig_paused:
            logger.warning("[slots] Instagram PAUSED (owner kill switch) — morning feed/carousel/story "
                           "not published; Facebook mirror still runs")
            feed_queue = []
        # Hand the publisher ONLY gate-approved objects. A rejected asset is
        # absent by construction, not by downstream cooperation.
        from content_generator.publisher.instagram import _find_carousel_images, post_content, post_story
        preview = content.copy()
        preview["carousel"] = approved.get("carousel", {})
        preview["instagram_post"] = approved.get("instagram_post", {})
        imgs = _find_carousel_images(preview)
        if imgs:
            from content_generator.creative.jar_provenance import verify_creative_suite
            ok, issues = verify_creative_suite(imgs)
            if not ok:
                return _hold_feed(f"real_jar_unverified — {'; '.join(issues)}")

        from content_generator.publisher.publishing_ledger import publish_with_ledger
        result = {"success": True, "skipped": True, "error": ""}
        piece = {}
        for asset_name in feed_queue:
            filtered_content = content.copy()
            filtered_content["carousel"] = approved.get("carousel", {}) if asset_name == "carousel" else {}
            filtered_content["instagram_post"] = approved.get("instagram_post", {}) if asset_name == "instagram_post" else {}
            result = publish_with_ledger(
                "instagram", filtered_content, slot, day,
                lambda c=filtered_content: post_content(c, day=day),
                asset=asset_name,
            )
            piece = approved.get(asset_name) or {}
            _track(result, content, slot, piece)
        if not feed_queue:
            piece = approved.get("carousel") or approved.get("instagram_post") or {}
        fb_result = _mirror_to_facebook(content, day, slot)
        # Instagram Story (image, 24h) — separate method, same slot
        try:
            if ig_paused:
                raise _InstagramPaused()
            from content_generator.publisher.publishing_ledger import publish_with_ledger
            story_res = publish_with_ledger("instagram_story", content, slot, day,
                                            lambda: post_story(content, day=day))
            logger.info("[slots] instagram story: %s", story_res.get("success"))
            result["story"] = story_res
        except _InstagramPaused:
            logger.warning("[slots] instagram story: PAUSED (owner kill switch)")
        except Exception as e:
            logger.warning("[slots] instagram story failed: %s", e)
        # growth_reel — the day's first reel (two reels a day, owner 2 Nov 2026).
        # Its own ledger row and retry target; it never holds the feed contract.
        result["growth_reel"] = early_growth_reel if early_growth_reel is not None \
            else _morning_reel(content, day, slot_date, only_asset)
        logger.info("[slots] morning growth_reel: %s", result["growth_reel"])
        logger.info("[slots] morning publish: %s", result.get("success"))
        _attach_sales_push(result, content, slot, day)
        asset = feed_queue[0] if feed_queue else ("carousel" if "carousel" in approved else "instagram_post")
        if ig_paused:
            return _contract(slot, day, content, {"facebook": fb_result}, {"facebook": [asset]})
        return _contract(slot, day, content, {"instagram": result, "facebook": fb_result},
                         {"instagram": [asset], "facebook": [asset]})

    if slot == "evening":
        # Evening growth triad (Instagram, Facebook, YouTube Shorts) — 21:53 IST.
        # reel_1 for Instagram, dedicated growth_reel_fb for Facebook, evening_yt_short for YouTube Shorts.
        from content_generator.core.editorial_engine import approved_assets
        approved = approved_assets(content)
        out = _publish_slot_reel(slot, day, content, approved, slot_date, only_asset)
        # A held evening Reel must not skip a passing YouTube Short. 20-27 Nov
        # produced zero YouTube ledger rows because this path returned the
        # reel contract before the Short was attempted.
        yt_result = _publish_evening_youtube(content, approved, slot, day, only_asset)
        if out.get("contract"):
            # A held reel_1 must not hold a Facebook piece that cleared the
            # 8.0/9.0 bar on its own (same rule as the Short above).
            fb_independent = _publish_evening_fb_independent(content, approved, slot, day, only_asset)
            contract = _attach_youtube_to_contract(out["contract"], yt_result, approved, slot, day, content)
            if fb_independent is not None and isinstance(contract, dict):
                contract.setdefault("independent", {})["facebook"] = fb_independent
            return contract
        chosen, result, fb_result, ig_paused = out["chosen"], out["result"], out["fb_result"], out["ig_paused"]
        _attach_sales_push(result, content, slot, day)

        contract_results = {"facebook": fb_result}
        expected_assets = {"facebook": ["growth_reel_fb" if "growth_reel_fb" in approved else chosen]}
        if not ig_paused:
            contract_results["instagram"] = result
            expected_assets["instagram"] = [chosen]
        if yt_result.get("success") and not yt_result.get("skipped"):
            contract_results["youtube"] = yt_result
            expected_assets["youtube"] = ["evening_yt_short" if "evening_yt_short" in approved else "yt_short"]
        elif yt_result.get("success") is False and not yt_result.get("skipped"):
            contract_results["youtube"] = yt_result
            expected_assets["youtube"] = ["evening_yt_short" if "evening_yt_short" in approved else "yt_short"]

        return _contract(slot, day, content, contract_results, expected_assets)

    return {"slot": slot, "success": False, "error": f"unknown_slot_{slot}"}


def cleared_story(content: dict) -> dict | None:
    """The generated story_1 when it already clears the shared 8.0/9.0 bar.

    Runs the Story price-truth repair first (#193/#195), never a gate change.
    """
    if not isinstance(content, dict):
        return None
    stories = content.get("stories") if isinstance(content.get("stories"), dict) else {}
    piece = stories.get("story_1") if isinstance(stories.get("story_1"), dict) else None
    if not piece:
        return None
    try:
        from content_generator.core.brand_validator import repair_cleared_story_price_hold
        repair_cleared_story_price_hold(piece)
    except Exception as exc:
        logger.debug("[slots] story price repair skipped: %s", exc)
    from content_generator.core.publish_bar import clears_quality_bar
    if piece.get("held") or not clears_quality_bar(piece):
        return None
    return piece


def publish_cleared_independents(content: dict, approved: dict, slot: str, day: int) -> dict:
    """Publish each morning asset that cleared the gates on its own.

    Only assets that already clear 8.0 editorial / 9.0 viral are attempted, so
    a held asset never writes a prepublish SKIPPED/FAILED row here. Every
    publisher still runs its own prepublish gate.
    """
    out: dict = {}
    from content_generator.core.instagram_pause import instagram_paused
    if cleared_story(content) is not None and not instagram_paused():
        try:
            from content_generator.publisher.instagram import post_story
            from content_generator.publisher.publishing_ledger import publish_with_ledger
            out["instagram_story"] = publish_with_ledger(
                "instagram_story", content, slot, day, lambda: post_story(content, day=day))
            logger.info("[slots] independent instagram story: %s", out["instagram_story"].get("success"))
        except Exception as exc:
            logger.warning("[slots] independent instagram story failed: %s", exc)
            out["instagram_story"] = {"success": False, "error": str(exc)[:200]}
    fb_piece = (approved or {}).get("facebook_post")
    if isinstance(fb_piece, dict) and fb_piece:
        from content_generator.core.publish_bar import clears_quality_bar
        if clears_quality_bar(fb_piece):
            out["facebook"] = _mirror_to_facebook(content, day, slot)
    return out


def _morning_reel(content: dict, day: int, slot_date, only_asset: str = "") -> dict:
    """growth_reel in the morning slot. Never holds or fails the feed contract.

    Video only: the image/Story fallbacks belong to the evening reel, and a
    morning Story row would read as the day's Instagram Story to the ledger.
    """
    from content_generator.core.reel_schedule import GROWTH_REEL_CUTOFF_IST, reel_for_slot
    name = reel_for_slot("morning")
    if not name or (only_asset and only_asset != name):
        return {"skipped": True, "reason": "not_this_reel"}
    from content_generator.core.instagram_pause import instagram_paused
    if instagram_paused():
        logger.warning("[slots] Instagram PAUSED (owner kill switch) — morning %s not published", name)
        return {"skipped": True, "reason": "instagram_paused"}
    from content_generator.core.ist_dates import today_ist
    now_ist = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=5, minutes=30)
    if slot_date != today_ist() or (now_ist.hour, now_ist.minute) >= GROWTH_REEL_CUTOFF_IST:
        logger.info("[slots] morning reel %s not posted: window closed for %s", name, slot_date)
        return {"skipped": True, "reason": "morning_reel_window_closed"}
    try:
        from content_generator.core.editorial_engine import approved_assets
        out = _publish_slot_reel("morning", day, content, approved_assets(content), slot_date,
                                 only_asset, allow_image_fallback=False, mirror_facebook=False)
    except Exception as e:
        logger.warning("[slots] morning reel failed: %s", e)
        return {"success": False, "error": str(e)[:200]}
    if out.get("contract"):
        c = out["contract"]
        return {"success": False, "held": True, "reason": c.get("reason") or c.get("status")}
    res = out["result"] or {}
    res["asset"] = out["chosen"]
    return res


def _publish_slot_reel(slot: str, day: int, content: dict, approved: dict, slot_date,
                       only_asset: str = "", *, allow_image_fallback: bool = True,
                       mirror_facebook: bool = True) -> dict:
    """Publish the slot's own reel. Returns {"contract": held} or the publish results."""
    from content_generator.publisher.instagram import (
        _post_single_image, _assemble_caption, is_configured, _post_reel_direct_binary,
        prepare_feed_image, post_local_story,
    )
    from content_generator.core.instagram_pause import instagram_paused, paused_result
    ig_paused = instagram_paused()
    if ig_paused:
        logger.warning("[slots] Instagram PAUSED (owner kill switch) — %s reel not published; "
                       "Facebook mirror still runs", slot)
    elif not is_configured():
        return {"contract": _held(slot, day, content, "instagram_not_configured")}

    # Publish the OBJECT the canonical gate approved — never look the asset
    # up again separately. Each slot owns exactly one reel (core/reel_schedule):
    # growth_reel in the morning, reel_1 in the evening. reel_2 is retired and
    # no reel substitutes for another, so the day never carries more than two.
    from content_generator.core.reel_schedule import reel_for_slot
    live = _evening_assets_posted(slot_date)
    if reel_for_slot(slot) in live and (not only_asset or only_asset == reel_for_slot(slot)):
        return {"contract": _held(slot, day, content, f"already_published — {reel_for_slot(slot)} is live")}
    picked = _select_slot_reel(approved, slot, live, only=only_asset)
    if not picked:
        logger.error("[slots] %s slot: its reel did not pass the canonical gate or is already "
                     "live (approved=%s)", slot, sorted(approved))
        return {"contract": _held(slot, day, content, "canonical_validation_failed")}
    chosen, reel = picked
    if not ig_paused:
        from content_generator.core.reel_schedule import reel_block_reason
        from content_generator.publisher.publishing_ledger import POSTED_STATES
        why = reel_block_reason(chosen, _reel_records(slot_date), POSTED_STATES)
        if why:
            return {"contract": _held(slot, day, content, why)}
    logger.info("[slots] %s slot publishing gate-approved asset: %s", slot, chosen)
    from content_generator.core.publish_bar import quality_block, reason_code
    reel_block = quality_block(reel, chosen)
    if reel_block:
        return {"contract": _held(slot, day, content, reason_code(reel_block) + " — " + reel_block)}
    from content_generator.publisher.reels_format import sanitize_reel
    from content_generator.core.ist_dates import today_ist as _today_ist
    reel = sanitize_reel(reel, date=_today_ist().isoformat())
    body = str(reel.get("caption") or reel.get("hook_text") or reel.get("chosen_hook") or reel.get("hook") or "").strip()
    cta  = str(reel.get("cta") or "").strip()
    if cta and cta.lower() not in body.lower():
        body = f"{body}\n\n{cta}"
    caption = _assemble_caption(body, reel, day)

    # 1. Try an actual REEL VIDEO — HERO video first (founder-produced,
    #    the format that actually spreads), else the free motion reel.
    result = None
    try:
        if ig_paused:
            raise _InstagramPaused()
        # Founder hero videos stay in the prime evening slot.
        hero = _find_hero_video() if slot == "evening" else None
        if hero:
            video_path, is_hero = hero, True
            logger.info("[slots] using HERO video: %s", os.path.basename(hero))
        else:
            from content_generator.creative.reel_video import build_reel_video
            video_path, is_hero = build_reel_video(reel, day, label=chosen, on_date=slot_date), False
        if video_path:
            logger.info("[slots] publishing reel via Meta resumable upload")
            from content_generator.publisher.publishing_ledger import publish_with_ledger
            result = publish_with_ledger(
                "instagram_video", content, slot, day,
                lambda: _post_reel_direct_binary(video_path, caption),
                asset=chosen,
            )
            if result.get("success"):
                logger.info("[slots] %s published %s as %s REEL VIDEO", slot, chosen,
                            "HERO" if is_hero else "motion")
                if is_hero:
                    _mark_hero_posted(video_path)
            else:
                logger.warning("[slots] reel video not published (%s) — falling back to image",
                               result.get("error"))
    except _InstagramPaused:
        result = None
    except Exception as e:
        logger.warning("[slots] reel video path failed (%s) — falling back to image", e)

    # 2. Fallback image. Reel thumbnails are 1080x1920 (9:16). Instagram
    #    feed posts must be between 4:5 and 1.91:1, so a raw thumbnail is
    #    rendered to 4:5. If that render fails, it goes out as a Story
    #    instead of a feed image the API will reject.
    if (not result or not result.get("success")) and not allow_image_fallback:
        if ig_paused:
            result = paused_result()
        result = result or {"success": False, "error": "reel_video_not_built"}
        fb_result = {"success": True, "skipped": True, "error": ""}
    elif not result or not result.get("success"):
        image = _find_reel_thumbnail(slot_date.isoformat())
        if not image:
            return {"contract": _held(slot, day, content, "no_image")}
        # Nightly 9 Dec: a still never says "Save this reel" / "watch".
        caption = still_safe_text(caption)

        from content_generator.creative.jar_provenance import verify_jar_provenance
        prov = verify_jar_provenance(image)
        if not prov.get("verified"):
            return {"contract": _held(slot, day, content, f"real_jar_unverified — {prov.get('reason')}")}

        feed = prepare_feed_image(image)
        if feed:
            from content_generator.creative.rendered_asset_qa import audit_rendered_images
            visual = audit_rendered_images([feed])
            if not visual.get("ok"):
                return {"contract": _held(
                    slot, day, content,
                    "visual_qa_failed — " + "; ".join(visual.get("issues") or ["broken_render"]),
                )}
            # Nightly 9 Dec (run 48349442787): the video scored 3.0 and was held, then
            # this static image went live with no 8.0 check. It must clear the gate.
            from content_generator.creative import static_gate as _sg
            static_hold = _sg.hold(feed, label=chosen)
            if static_hold:
                return {"contract": _held(slot, day, content,
                                          "visual_gate_failed — " + static_hold["error"])}
            from content_generator.publisher.publishing_ledger import publish_with_ledger
            result = paused_result() if ig_paused else publish_with_ledger(
                "instagram", content, slot, day,
                lambda: _post_single_image(feed, caption), asset=chosen)
            fb_result = _mirror_to_facebook(
                content, day, slot, image=feed, message=caption,
                mirror_piece=reel, mirror_label=chosen,
            )
        else:
            logger.warning("[slots] reel thumbnail is not a feed aspect — posting as Story")
            from content_generator.publisher.publishing_ledger import publish_with_ledger
            result = paused_result() if ig_paused else publish_with_ledger(
                "instagram_story", content, slot, day,
                lambda: post_local_story(image), asset=chosen)
            fb_result = _mirror_to_facebook(
                content, day, slot, message=caption,
                mirror_piece=reel, mirror_label=chosen,
            )
    elif mirror_facebook:
        fb_growth = approved.get("growth_reel_fb") if isinstance(approved, dict) else None
        if fb_growth and isinstance(fb_growth, dict):
            fb_body = str(fb_growth.get("caption") or fb_growth.get("body") or caption).strip()
            fb_question = str(fb_growth.get("community_question") or "").strip()
            if fb_question and fb_question not in fb_body:
                fb_body = f"{fb_body}\n\n{fb_question}"
            fb_result = _mirror_to_facebook(
                content, day, slot, message=fb_body,
                mirror_piece=fb_growth, mirror_label="growth_reel_fb",
                video_path=video_path if 'video_path' in locals() else None,
            )
        else:
            fb_result = _mirror_to_facebook(
                content, day, slot, message=caption,
                mirror_piece=reel, mirror_label=chosen,
                video_path=video_path if 'video_path' in locals() else None,
            )
    else:
        fb_result = {"success": True, "skipped": True, "error": ""}

    result["hashtags_used"] = " ".join(w for w in caption.split() if w.startswith("#"))
    _track(result, content, slot, reel)
    logger.info("[slots] %s reel publish (%s): %s", slot, chosen, result.get("success"))
    return {"chosen": chosen, "result": result, "fb_result": fb_result, "ig_paused": ig_paused}


_HERO_DIR    = os.getenv("HERO_VIDEO_DIR", "hero_videos")
_HERO_POSTED = os.path.join(os.getenv("LEARNING_DIR", os.path.join("output", "learning")),
                            "hero_posted.json")


def _find_hero_video() -> str | None:
    """
    Return the oldest founder-produced hero video not yet posted.
    Drop .mp4/.mov files in hero_videos/ and the prime evening slot uses them
    first (the format that actually spreads) — slideshow is only the fallback.
    """
    if not os.path.isdir(_HERO_DIR):
        return None
    posted = set()
    if os.path.exists(_HERO_POSTED):
        try:
            posted = set(json.load(open(_HERO_POSTED, encoding="utf-8")))
        except Exception:
            posted = set()
    vids = []
    for ext in ("*.mp4", "*.mov", "*.MP4", "*.MOV"):
        vids += _glob.glob(os.path.join(_HERO_DIR, ext))
    fresh = [v for v in vids if os.path.basename(v) not in posted]
    if not fresh:
        return None
    return sorted(fresh, key=os.path.getmtime)[0]   # oldest first


def _mark_hero_posted(path: str) -> None:
    try:
        posted = []
        if os.path.exists(_HERO_POSTED):
            posted = json.load(open(_HERO_POSTED, encoding="utf-8"))
        posted.append(os.path.basename(path))
        os.makedirs(os.path.dirname(_HERO_POSTED), exist_ok=True)
        json.dump(posted[-500:], open(_HERO_POSTED, "w", encoding="utf-8"), indent=2)
    except Exception as e:
        logger.debug("[slots] could not mark hero posted: %s", e)


def facebook_safe_text(text: str, *, static: bool = False) -> str:
    """Nightly 9 Dec: a Facebook copy of an Instagram caption carries Facebook tracking,
    and a still never asks people to save or watch a reel."""
    import re as _re
    out = _re.sub(r"utm_source=instagram\b", "utm_source=facebook", str(text or ""), flags=_re.I)
    if static:
        out = still_safe_text(out)
    from content_generator.core.knock_hashtags import strip_knock_hashtags
    return strip_knock_hashtags(out)


def still_safe_text(text: str) -> str:
    """Rewrite reel/video asks for a static image post ("Save this reel" -> "Save this post")."""
    import re as _re
    out = _re.sub(r"\b(save|share)\s+(this|the)\s+(?:reel|video|clip|short)\b", r"\1 \2 post", str(text or ""),
                  flags=_re.I)
    out = _re.sub(r"\s*\b(?:watch|stay)\s+(?:till|until|to)\s+the\s+end\b[.!]?", "", out, flags=_re.I)
    out = _re.sub(r"\b(?:watch|replay|rewatch)\s+(this|the)\s+(?:reel|video|clip|short)\b", r"Look at \1 post", out,
                  flags=_re.I)
    return out


def _mirror_to_facebook(content: dict, day: int, slot: str,
                        image: str | None = None, message: str | None = None,
                        mirror_piece: dict | None = None,
                        mirror_label: str | None = None,
                        video_path: str | None = None) -> dict:
    """
    Facebook copies Instagram's timing: same slot, same image, same text.

    Returns the publisher result. It used to return None and swallow failures
    into a log line, so Facebook could fail on every run and the slot still
    reported success — the exact "one platform silently fails" case.
    """
    try:
        from content_generator.publisher.facebook import post_content as fb_post
        from content_generator.publisher.publishing_ledger import publish_with_ledger
        # The exact text this mirror sends, and the piece it came from, for the
        # final truth check and the recorded posted_snapshot (transient keys).
        if message:
            message = facebook_safe_text(message, static=not video_path)
        mirror_content = content
        if isinstance(content, dict):
            mirror_content = dict(content)
            mirror_content.pop("_posted_text", None)
            mirror_content.pop("_snapshot_label", None)
            if message:
                mirror_content["_posted_text"] = message
            elif not mirror_label and slot == "morning":
                # No override: facebook._build_message posts facebook_post.
                mirror_content["_snapshot_label"] = "facebook_post"
            if mirror_label:
                mirror_content["_snapshot_label"] = mirror_label
        r = publish_with_ledger(
            "facebook", mirror_content, slot, day,
            lambda: fb_post(
                mirror_content, day=day, preferred_image=image, message_override=message,
                mirror_piece=mirror_piece, mirror_label=mirror_label,
                video_path=video_path,
            ),
        ) or {}
        if r.get("success"):
            logger.info("[slots] facebook mirror (%s): published", slot)
        else:
            logger.warning(
                "[slots] facebook mirror failed (%s): %s",
                slot, r.get("error") or "unpublished",
            )
        return r
    except Exception as e:
        logger.warning("[slots] facebook mirror failed (%s): %s", slot, e)
        return {"success": False, "error": str(e)[:200]}


class _InstagramPaused(Exception):
    """Internal: owner kill switch skips an Instagram step (not an error)."""



def _publish_evening_youtube(content: dict, approved: dict, slot, day: int,
                             only_asset: str = "") -> dict:
    """Upload a passing evening or daytime Short. Independent of the IG reel."""
    yt_result = {"success": True, "skipped": True}
    try:
        from content_generator.publisher.youtube import is_configured as yt_ready, post_content as yt_post
        if yt_ready() and (not only_asset or only_asset in ("evening_yt_short", "yt_short")):
            yt_piece = approved.get("evening_yt_short") or approved.get("yt_short")
            if yt_piece:
                logger.info("[slots] publishing evening YouTube Shorts growth reel")
                from content_generator.publisher.publishing_ledger import publish_with_ledger
                yt_content = dict(content)
                yt_asset_name = "evening_yt_short" if "evening_yt_short" in approved else "yt_short"
                yt_content["yt_short"] = yt_piece
                # Keep the evening key so prepublish can authorize either asset.
                if yt_asset_name == "evening_yt_short":
                    yt_content["evening_yt_short"] = yt_piece
                yt_result = publish_with_ledger(
                    "youtube", yt_content, slot, day,
                    lambda: yt_post(yt_content, day=day),
                    asset=yt_asset_name,
                )
    except Exception as yt_exc:
        logger.warning("[slots] evening YouTube Shorts publish skipped or failed: %s", yt_exc)
        yt_result = {"success": False, "error": str(yt_exc)}
    return yt_result


def _publish_evening_fb_independent(content: dict, approved: dict, slot: str, day: int,
                                    only_asset: str = "") -> dict | None:
    """growth_reel_fb on Facebook when it clears the bar while reel_1 is held."""
    if only_asset and only_asset != "growth_reel_fb":
        return None
    fb_growth = (approved or {}).get("growth_reel_fb")
    if not isinstance(fb_growth, dict) or not fb_growth:
        return None
    from content_generator.core.publish_bar import clears_quality_bar
    if not clears_quality_bar(fb_growth):
        return None
    body = str(fb_growth.get("caption") or fb_growth.get("body") or fb_growth.get("hook") or "").strip()
    question = str(fb_growth.get("community_question") or "").strip()
    if question and question not in body:
        body = f"{body}\n\n{question}"
    if not body:
        return None
    logger.info("[slots] evening reel held — publishing cleared growth_reel_fb on Facebook independently")
    return _mirror_to_facebook(content, day, slot, message=body,
                               mirror_piece=fb_growth, mirror_label="growth_reel_fb")


def _attach_youtube_to_contract(contract: dict, yt_result: dict, approved: dict,
                                slot, day: int, content: dict) -> dict:
    """Fold a YouTube attempt into an already-built evening reel contract."""
    if not isinstance(contract, dict):
        return contract
    if yt_result.get("skipped") and yt_result.get("success"):
        return contract
    asset = "evening_yt_short" if "evening_yt_short" in approved else "yt_short"
    results = {"youtube": yt_result}
    expected = {"youtube": [asset]}
    # Rebuild so the contract lists YouTube beside the held/failed reel.
    existing = {}
    expected_full = dict(expected)
    # Prefer original platforms from the contract if present.
    raw = contract.get("results") or contract.get("platforms") or {}
    if isinstance(raw, dict):
        for platform, row in raw.items():
            if platform == "youtube":
                continue
            if isinstance(row, dict):
                existing[platform] = {
                    "success": row.get("status") == "published" or row.get("success") is True,
                    "error": row.get("error") or "",
                    "media_id": row.get("remote_id") or row.get("media_id") or "",
                }
                expected_full[platform] = [row.get("asset_id") or platform]
    existing.update(results)
    expected_full.update(expected)
    return _contract(slot, day, content, existing, expected_full)


def _contract(slot: str, day: int, content: dict,
              results: dict, expected: dict) -> dict:
    """
    The publish result contract this slot reports back (core/publish_contract).

    Every platform the slot is responsible for appears with its own outcome, so
    the workflow can tell "Instagram published, Facebook failed" from "published".
    """
    from content_generator.core.publish_contract import build, format_report
    norm = {}
    for platform, r in (results or {}).items():
        r = r or {}
        norm[platform] = {
            "status":   "published" if r.get("success") else "failed",
            "asset_id": (expected.get(platform) or [""])[0],
            "remote_id": r.get("media_id") or r.get("post_id") or r.get("id") or "",
            "error":    r.get("error") or "",
        }
    c = build(slot=slot, day=day, expected=expected, results=norm,
              generation_id=str(content.get("generation_id") or ""))
    logger.info("[slots] publish contract:\n%s", format_report(c))
    return c
