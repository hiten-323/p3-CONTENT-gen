"""Self-resuming retry. Each reel, the carousel, and the YouTube Short are separate targets.

Two reels a day, spread across the day (owner, 2 Nov 2026; core/reel_schedule):
growth_reel is a MORNING target (due 10:00-18:00 IST), reel_1 is the EVENING
target (regenerates from 10:00 IST, publishes once the 21:53 slot has passed),
and reel_2 is retired, so it is never due, regenerated or published. A run
never publishes both reels.

A legacy ledger row with no asset still clears single-platform targets and reel_1.
It does not clear carousel or growth_reel. The 8.0 editorial and 9.0 viral gates stay.
Blog stays off unless BLOG_ENABLED.
"""
from __future__ import annotations

import datetime as dt
import logging
import os
import re

log = logging.getLogger(__name__)

# target -> (slot, ledger platforms, labels, earliest IST hour)
from content_generator.core.reel_schedule import (  # noqa: E402
    REEL_PLATFORMS as _REEL_PLATFORMS, REEL_SLOT, reel_window_open,
)
_EVENING_PLATFORMS = _REEL_PLATFORMS
TARGETS = {
    "ig_feed":     ("morning", ("instagram",), ("instagram_post",), 10),
    "carousel":    ("morning", ("instagram",), ("carousel",), 10),
    # "stories" is approved only when story_1 itself clears 8.0/9.0 (see
    # _approved), so a cleared Story publishes even while the feed is held.
    "ig_story":    ("morning", ("instagram_story",), ("carousel", "instagram_post", "stories"), 10),
    "facebook":    ("morning", ("facebook",), ("facebook_post",), 10),
    "reel_1":      (REEL_SLOT["reel_1"], _REEL_PLATFORMS, ("reel_1",), 10),
    "growth_reel": (REEL_SLOT["growth_reel"], _REEL_PLATFORMS, ("growth_reel",), 10),
    "linkedin":    ("generate", ("linkedin",), ("linkedin_post",), 6),
    "youtube":     ("generate", ("youtube",), ("yt_short",), 6),
    "threads":     ("generate", ("threads",), ("threads_post",), 6),
    "blog":        ("generate", ("blog",), ("blog_post",), 6),
    "evening_fb":  ("evening", ("facebook",), ("growth_reel_fb", "reel_1"), 21),
    "evening_youtube": ("evening", ("youtube",), ("evening_yt_short", "yt_short"), 21),
}
PIECE_ASSET = {
    "carousel": "carousel",
    "reel_1": "reel_1",
    "growth_reel": "growth_reel",
    "evening_fb": "growth_reel_fb",
    "evening_youtube": "evening_yt_short",
}
LEGACY_BARE_ASSET = frozenset({"reel_1"})
REEL_TARGETS = ("growth_reel", "reel_1")
# Reels owned by the evening slot: prewarmed before it, backstopped after midnight.
EVENING_REEL_TARGETS = tuple(t for t in REEL_TARGETS if REEL_SLOT.get(t) == "evening")
INSTAGRAM_TARGETS = frozenset({"ig_feed", "carousel", "ig_story", "reel_1", "growth_reel"})
MANDATORY_SLOTS = ("morning", "evening")
# A Story that cleared 8.0/9.0 but did not post stays recoverable after
# midnight IST until this hour (before the next day's generate/morning Story).
STORY_CARRYOVER_UNTIL_IST = int(os.getenv("STORY_CARRYOVER_UNTIL_IST", "6"))
MANDATORY_BUDGET_S = int(os.getenv("MANDATORY_REGEN_BUDGET_S", "2400"))
_RATE = re.compile(r"429|rate.?limit|too many|throttl|quota", re.I)
BASE_BACKOFF_MIN = 30
MAX_BACKOFF_MIN = 240


def _posted_states():
    from content_generator.publisher.publishing_ledger import POSTED_STATES
    return POSTED_STATES


def active_targets() -> dict:
    """TARGETS with blog removed when BLOG_ENABLED is off (Blogs bot owns it)."""
    from content_generator.core.blog_flags import blog_enabled
    from content_generator.core.instagram_pause import instagram_paused
    targets = dict(TARGETS) if blog_enabled() else {k: v for k, v in TARGETS.items() if k != "blog"}
    if instagram_paused():
        # Owner kill switch: Instagram pieces are not due, not retried, and do
        # not keep the self-resume chain alive. Other platforms stay active.
        targets = {k: v for k, v in targets.items() if k not in INSTAGRAM_TARGETS}
    from content_generator.core.threads_pause import threads_paused
    if threads_paused():
        # Threads stays out of retry/regeneration until the owner re-enables it.
        targets.pop("threads", None)
    return targets


def records_for_date(date: str) -> list[dict]:
    from content_generator.publisher import publishing_ledger as pl
    with pl._LOCK:
        data = pl._load()
    return [dict(r, ledger_key=k) for k, r in data["records"].items()
            if str(r.get("content_date", "")).startswith(date)]


def evening_backstop_wait(now_ist: dt.datetime) -> bool:
    """True before 22:15 IST, the old window when the cron alone owned every reel.

    Kept so callers can still name that window. publish_plan does not use it:
    the cron publishes one reel, and deleting reel_1, reel_2, and growth_reel
    from the retry left them unattempted when that cron did not run.
    """
    return now_ist.hour == 22 and now_ist.minute < 15


def _evening_clock() -> tuple[int, int]:
    from content_generator.core.slot_registry import SLOTS_BY_ID
    hour, minute = (int(part) for part in SLOTS_BY_ID["evening"]["ist"].split(":"))
    return hour, minute


def prewarm_targets(missing: list[str], ist_hour: int, ist_minute: int, *,
                    override: bool = False, only: set | None = None) -> set[str]:
    """Reels regenerate before the evening slot. They publish once that slot is due."""
    if override or only is not None:
        return set()
    hour, minute = _evening_clock()
    if (ist_hour, ist_minute) >= (hour, minute):
        return set()
    return {t for t in missing if t in EVENING_REEL_TARGETS}


def slots_for_targets(todo: list[str], prewarm: set[str], approved: dict) -> set[str]:
    approved = approved or {}
    return {
        TARGETS[t][0] for t in todo
        if t in TARGETS and t not in prewarm and any(label in approved for label in TARGETS[t][2])
    }


def evening_assets_due(todo: list[str], prewarm: set[str]) -> list[str]:
    """The evening slot's own reel (reel_1) when due. growth_reel is a morning target."""
    return [name for name in EVENING_REEL_TARGETS if name in todo and name not in prewarm]


def publish_plan(todo: list[str], approved: dict, ist_hour: int, ist_minute: int, *,
                 override: bool = False, only: set | None = None,
                 missing: list[str] | None = None) -> dict:
    """Slots to run, reels to publish one by one, and targets that are regen-only."""
    prewarm = prewarm_targets(
        list(missing if missing is not None else todo), ist_hour, ist_minute,
        override=override, only=only)
    slots = slots_for_targets(todo, prewarm, approved)
    reels = evening_assets_due(todo, prewarm)
    morning_reel = [k for k, v in REEL_SLOT.items() if v == "morning"][0]
    if "morning" in slots and morning_reel in todo and morning_reel not in prewarm and reels:
        # Never both reels in one run: the morning reel goes now, the evening
        # reel waits for the next retry (the slot gap check also holds it).
        reels = []
    return {"prewarm": prewarm, "slots": slots, "reels": reels}


def _asset_matches(record: dict, target: str) -> bool:
    recorded = str(record.get("asset") or "").strip()
    if target == "ig_feed":
        # A carousel row is not the feed post. A bare legacy row is.
        return recorded in ("", "instagram_post")
    if recorded in REEL_SLOT or recorded == "reel_2":
        # A reel row (e.g. growth_reel in the morning slot) only ever covers its own reel.
        return PIECE_ASSET.get(target) == recorded
    asset = PIECE_ASSET.get(target)
    if not asset:
        return True
    if recorded:
        return recorded == asset
    return target in LEGACY_BARE_ASSET


def _row_covers(record: dict, name: str, slot: str, platforms: tuple) -> bool:
    if record.get("slot") != slot:
        return False
    if str(record.get("platform") or "").lower() not in platforms:
        return False
    if record.get("status") not in _posted_states():
        return False
    return _asset_matches(record, name)


def _target_rows(records: list[dict], target: str) -> list[dict]:
    slot, platforms, _labels, _hour = TARGETS[target]
    return [r for r in records
            if r.get("slot") == slot and str(r.get("platform") or "").lower() in platforms
            and _asset_matches(r, target)]


def linkedin_window_open(now_ist: dt.datetime | None = None) -> bool:
    """LinkedIn optimal B2B window: weekdays (Mon-Fri) 08:00 - 10:30 IST (best Tue-Thu)."""
    if now_ist is None:
        now = dt.datetime.now(dt.timezone.utc)
        now_ist = now + dt.timedelta(hours=5, minutes=30)
    # Callers that pass only an hour (tests, dry runs) skip this check, so the
    # result never depends on the wall clock.
    # Weekday check: Monday is 0, Sunday is 6. Weekdays are 0..4.
    if now_ist.weekday() >= 5:
        return False
    t = now_ist.time()
    return dt.time(8, 0) <= t <= dt.time(10, 30)


def unposted_targets(records: list[dict], now_hour: int, now_ist: dt.datetime | None = None) -> list[str]:
    out = []
    now_minute = now_ist.minute if now_ist is not None and now_ist.hour == now_hour else 0
    for name, (slot, platforms, _labels, hour) in active_targets().items():
        if now_hour < hour:
            continue
        if name in REEL_SLOT and not reel_window_open(name, now_hour, now_minute):
            # growth_reel is not chased past its morning window (never next to reel_1).
            continue
        if name == "linkedin" and now_ist is not None and not linkedin_window_open(now_ist):
            # Restrict LinkedIn retries to optimal weekday B2B window (08:00-10:30 IST)
            continue
        if not any(_row_covers(r, name, slot, platforms) for r in records):
            out.append(name)
    return out


NO_PACK = "no_pack"
CHAIN_FROM_HOUR = 7


def threads_only_auth_block(unresolved: list[str], records: list[dict]) -> bool:
    """True when the only thing still unposted is a Threads credential block.

    Other platforms already had their chance. The block stays in the ledger
    so the next retry tries Threads again, and this job does not go red.
    """
    if list(unresolved) != ["threads"]:
        return False
    from content_generator.publisher.publishing_ledger import threads_auth_block
    rows = _target_rows(records, "threads")
    return bool(rows) and all(threads_auth_block(row) for row in rows)


def target_refuses_retry(records: list[dict], target: str) -> bool:
    """True when every real attempt for this target is past the ledger retry cap,
    or if the target was permanently rejected by a claim, process, or prepublish gate.

    Pre-flight misses do not count, so the self-resume chain can drop this target.
    """
    from content_generator.publisher.publishing_ledger import attempt_budget_exhausted
    rows = _target_rows(records, target)
    if not rows:
        return False
    # If any row was permanently skipped or rejected by a claim/process gate, drop target from retries
    for r in rows:
        status = str(r.get("status") or "").upper()
        err = str(r.get("error") or "").lower()
        if status in ("SKIPPED", "REJECTED"):
            if any(p in err for p in ("process_match", "prepublish_gate", "claim_gate", "banned")):
                return True
        if "process_match_failed" in err:
            return True
    return all(attempt_budget_exhausted(r) for r in rows)


def regen_cap_reached(content: dict, label: str) -> bool:
    """True once this label has used the ladder's hard ceiling of rounds."""
    from content_generator.core.fallback_ladder import HARD_CEILING
    rounds = content.get("mandatory_regen_rounds") if isinstance(content, dict) else None
    try:
        return int((rounds or {}).get(label) or 0) >= HARD_CEILING
    except (TypeError, ValueError):
        return False


def regen_cap_blocks_target(content: dict, target: str) -> bool:
    """A ladder-exhausted piece at the round ceiling is not due again."""
    if target not in TARGETS or not isinstance(content, dict):
        return False
    label = TARGETS[target][2][0]
    if not regen_cap_reached(content, label):
        return False
    piece = _piece_slot(content, label)[2] or {}
    if piece.get("ladder_exhausted") or piece.get("held"):
        return True
    return str(piece.get("hold_reason") or "").startswith("FALLBACK LADDER")


def label_regen_capped(content: dict, label: str) -> bool:
    if not regen_cap_reached(content, label):
        return False
    piece = _piece_slot(content, label)[2] or {}
    if piece.get("ladder_exhausted") or piece.get("held"):
        return True
    return str(piece.get("hold_reason") or "").startswith("FALLBACK LADDER")


def _piece_stopped(content: dict, label: str) -> bool:
    piece = _piece_slot(content, label)[2] or {}
    if piece.get("ladder_exhausted"):
        return True
    return str(piece.get("hold_reason") or "").startswith("FALLBACK LADDER")


def pending_targets(now_ist: dt.datetime | None = None, records: list[dict] | None = None,
                    pack_exists: bool | None = None, content: dict | None = None) -> list[str]:
    """Due targets plus a missing pack. A dropped cron writes no rows and must stay pending."""
    if now_ist is None:
        now_ist = dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=5, minutes=30)
    if now_ist.hour < CHAIN_FROM_HOUR:
        return []
    date = now_ist.date().isoformat()
    if pack_exists is None:
        from content_generator.scheduler.publish_recovery import _load_content
        loaded, _why = _load_content(date)
        pack_exists = loaded is not None
        if content is None:
            content = loaded
    if not pack_exists:
        return [NO_PACK]
    if records is None:
        records = records_for_date(date)
    due = [t for t in unposted_targets(records, now_ist.hour, now_ist) if not target_refuses_retry(records, t)]
    # reel_1 regenerates from 10:00 but cannot publish before 21:53. Counting it
    # as still due made the chain re-dispatch every few minutes all afternoon
    # (6 Nov: "Still due today: reel_1", then a GitHub 500 on that dispatch
    # paged a recovery failure). The half-hour cron still regenerates it.
    waiting = prewarm_targets(due, now_ist.hour, now_ist.minute)
    due = [t for t in due if t not in waiting]
    if content is not None:
        due = [t for t in due if not regen_cap_blocks_target(content, t)]
    return due


def is_mandatory(target: str) -> bool:
    return TARGETS[target][0] in MANDATORY_SLOTS


def labels_to_regen(todo: list[str], approved: dict | None, records: list[dict] | None) -> list[str]:
    """Mandatory unapproved labels, plus prepublish_gate SKIPPED or FAILED rows."""
    approved, queued = approved or {}, []
    live_assets = set()
    for r in (records or []):
        if r.get("status") in ("VERIFIED_LIVE", "POSTED_LIVE") and r.get("asset"):
            live_assets.add(r.get("asset"))

    for name, (slot, platforms, labs, _hour) in TARGETS.items():
        if name not in todo:
            continue
        labels = [l for l in labs[:1] if l not in live_assets and PIECE_ASSET.get(name) not in live_assets]
        if not labels:
            continue
        mandatory = is_mandatory(name) and not any(label in approved for label in labs)
        gate = any(
            r.get("slot") == slot and str(r.get("platform") or "").lower() in platforms
            and str(r.get("status") or "") in ("SKIPPED", "FAILED")
            and (
                str(r.get("error") or "").startswith("prepublish_gate:")
                or str(r.get("error") or "") in ("product_truth_failed", "process_match_failed")
            )
            for r in records or [])
        if not mandatory and not gate:
            continue
        for label in labels:
            if label not in queued and (mandatory or label not in approved):
                queued.append(label)
    try:
        from content_generator.core.live_piece_guard import live_labels
        # records may belong to today's pack even when `content` is not passed.
        blocked = live_labels(None, records)
        queued = [label for label in queued if label not in blocked]
    except Exception:
        pass
    return queued


def prioritise(todo: list[str]) -> list[str]:
    """Mandatory morning/evening targets first, in TARGETS order."""
    return [t for t in todo if is_mandatory(t)] + [t for t in todo if not is_mandatory(t)]


# Native assets the pre-publish gate requires. Emergency packs omit them;
# a stub is not publishable copy — retry fills it through the unchanged gates.
NATIVE_REGEN_LABELS = ("facebook_post", "threads_post", "yt_short")


def native_regen_stub(content: dict, label: str, regen_round: int | None = None) -> dict:
    stub = {
        "type": label,
        "needs_regen": True,
        "featured_product": content.get("featured_product"),
    }
    if regen_round is not None:
        stub["regen_round"] = regen_round
    return stub


def ensure_native_regen_stubs(content: dict) -> dict:
    """Ensure facebook_post, threads_post, and yt_short exist as regen stubs.

    Does not invent copy. An existing non-empty piece is left untouched.
    """
    if not isinstance(content, dict):
        return content
    for label in NATIVE_REGEN_LABELS:
        val = content.get(label)
        if isinstance(val, dict) and val:
            continue
        content[label] = native_regen_stub(content, label)
    return content


def _piece_slot(content: dict, label: str):
    """Return (key, index, piece). piece is None when the slot is missing or empty."""
    if re.fullmatch(r"reel_\d+", label):
        key, idx = "reels", int(label.split("_")[1]) - 1
        val = content.get(key)
        piece = val[idx] if isinstance(val, list) and 0 <= idx < len(val) and isinstance(val[idx], dict) else None
        return key, idx, piece if piece else None
    val = content.get(label)
    return label, None, val if isinstance(val, dict) and val else None


def _store_piece(content: dict, key: str, idx: int | None, piece: dict) -> None:
    if idx is None:
        content[key] = piece
        return
    reels = content.get(key)
    if not isinstance(reels, list):
        reels = []
        content[key] = reels
    while len(reels) <= idx:
        reels.append({})
    reels[idx] = piece


def mark_fresh(content: dict, labels) -> list[str]:
    """Flag saved drafts for from-scratch regeneration on a new angle.

    The ladder treats needs_regen as 'build a brand-new piece' (no copying the
    held draft). The round counter rotates angle/template/provider seeds.
    A missing slot is seeded with a stub so targeted regen can create it.
    """
    marked = []
    rounds = content.setdefault("mandatory_regen_rounds", {})
    try:
        from content_generator.core.live_piece_guard import live_labels
        blocked = live_labels(content)
    except Exception:
        blocked = set()
    for label in labels:
        if label in blocked:
            log.info("[retry] skipping regen of already-published %s", label)
            continue
        key, idx, piece = _piece_slot(content, label)
        rounds[label] = int(rounds.get(label) or 0) + 1
        if not isinstance(piece, dict) or not piece:
            _store_piece(content, key, idx, native_regen_stub(content, label, rounds[label]))
        else:
            from content_generator.core.publish_bar import clear_ladder_hold
            clear_ladder_hold(piece)
            piece["needs_regen"] = True
            piece["regen_round"] = rounds[label]
            piece.pop("editorial_review", None)
            piece.pop("editorial_score", None)
            piece.pop("viral_potential", None)
        marked.append(label)
    return marked




def repair_unposted_story_prices(content: dict) -> bool:
    """Run Story price-truth repair on a pack that already cleared 8.0/9.0.

    retry-unposted maps ig_story to carousel/instagram_post labels, so a
    Story held only on an invented ₹ figure (including ₹3,000) was never
    re-validated after #193. This path repairs and re-checks brand + gates
    without lowering them.
    """
    if not isinstance(content, dict):
        return False
    stories = content.get("stories") if isinstance(content.get("stories"), dict) else {}
    piece = stories.get("story_1") if isinstance(stories.get("story_1"), dict) else None
    if not piece:
        return False
    from content_generator.core.brand_validator import repair_cleared_story_price_hold
    if not repair_cleared_story_price_hold(piece):
        return False
    log.warning("[retry] ig_story unverified price repaired; 8.0/9.0 gates still clear")
    return True


def recover_blocked_stories(content: dict, todo: list[str]) -> bool:
    """Replace a claim-blocked Instagram Story so the next publish can succeed.

    Reel targets are not rewritten. The process-match check is unchanged: the
    replacement has to pass it. A Story that already carries an editorial or
    viral score is left in place so an unscored line cannot skip the shared
    8.0 editorial / 9.0 viral bar.
    """
    if "ig_story" not in (todo or []) or not isinstance(content, dict):
        return False
    from content_generator.publisher.story_copy import recover_claim_blocked_story

    installed = recover_claim_blocked_story(content, int(content.get("day_number") or 0))
    if not installed:
        return False
    log.warning(
        "[retry] ig_story claim block replaced from %s headline=%r",
        installed.get("source"), installed.get("headline"),
    )
    return True


def backoff_ok(records: list[dict], target: str, now: dt.datetime) -> bool:
    """Exponential backoff on rate limits: 30, 60, 120, 240 min (capped)."""
    fails = [r for r in _target_rows(records, target) if r.get("status") == "FAILED"]
    if not fails:
        return True
    last = max(fails, key=lambda r: str(r.get("updated_at") or ""))
    if not _RATE.search(str(last.get("error") or "")):
        return True
    n = sum(int(r.get("attempt_count") or 1) for r in fails)
    wait = min(MAX_BACKOFF_MIN, BASE_BACKOFF_MIN * (2 ** max(0, n - 1)))
    try:
        ts = dt.datetime.fromisoformat(str(last.get("updated_at")).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return True
    return now >= ts + dt.timedelta(minutes=wait)


TARGET_GATE_PLATFORM = {"ig_feed": "instagram", "facebook": "facebook", "linkedin": "linkedin",
                        "youtube": "youtube", "threads": "threads", "blog": "shopify"}


def _approved(content: dict) -> dict:
    """Editorial-approved assets that ALSO clear the pre-publish gate.

    An asset can be editorially approved and still be held at publish time
    (e.g. growth_engine_regenerate). Counting it as approved meant the ladder
    never regenerated it, so the hold was permanent.
    """
    from content_generator.core.editorial_engine import approved_assets
    approved = dict(approved_assets(content))
    try:
        from content_generator.publisher.prepublish_gate import _PLATFORM_KEYS, authorize_publish
        for platform in set(TARGET_GATE_PLATFORM.values()):
            keys = [k for k in _PLATFORM_KEYS.get(platform, ()) if k in approved]
            if not keys:
                continue
            res = authorize_publish(content, platform)
            if not res.get("allowed"):
                bad = res.get("asset_key") or keys[0]
                log.warning("[retry] %s approved but held by pre-publish gate (%s) — will regenerate",
                            bad, res.get("reason"))
                approved.pop(bad, None)
    except Exception as e:
        # A retry is still a real publish path. If the shared gate cannot
        # authorize it, approve nothing rather than falling back to editorial-only.
        log.error("[retry] pre-publish gate check failed (%s) — refusing all retry publishes", e)
        return {}
    try:
        from content_generator.scheduler.slots import cleared_story
        story = cleared_story(content)
        if story is not None:
            approved["stories"] = story
    except Exception as e:
        log.debug("[retry] cleared-story check skipped: %s", e)
    return approved


def story_carryover_due(date: str, records: list[dict], content: dict | None) -> bool:
    """Yesterday's cleared-but-unposted Story is still due before STORY_CARRYOVER_UNTIL_IST."""
    if "ig_story" not in active_targets() or not isinstance(content, dict):
        return False
    if "ig_story" not in unposted_targets(records, 23) or target_refuses_retry(records, "ig_story"):
        return False
    from content_generator.scheduler.slots import cleared_story
    return cleared_story(content) is not None


def evening_independent_assets(todo: list[str], approved: dict, ist_hour: int, ist_minute: int,
                               *, override: bool = False, only: set | None = None) -> list[str]:
    """Evening Facebook / YouTube pieces that cleared the gates and publish on their own.

    The evening loop used to run only for reel_1, so with reel_1 held a cleared
    growth_reel_fb or evening Short was never attempted by retry-unposted.
    """
    if not (override or only is not None or (ist_hour, ist_minute) >= _evening_clock()):
        return []
    out = []
    if "evening_fb" in todo and "growth_reel_fb" in (approved or {}):
        out.append("growth_reel_fb")
    if "evening_youtube" in todo and any(k in (approved or {}) for k in ("evening_yt_short", "yt_short")):
        out.append("evening_yt_short")
    return out


def _feed_content_for_discovery(content: dict) -> dict:
    """Approved feed copy only, so a rejected carousel is not treated as images on disk."""
    if not isinstance(content, dict) or not (content.get("carousel") or content.get("instagram_post")):
        return content if isinstance(content, dict) else {}
    try:
        from content_generator.core.editorial_engine import approved_assets
        approved = approved_assets(content)
    except Exception as exc:
        log.warning("[retry] feed discovery kept the full pack (%s)", type(exc).__name__)
        return content
    if not isinstance(approved, dict) or not ("carousel" in approved or "instagram_post" in approved):
        return content
    scoped = dict(content)
    scoped["carousel"] = approved.get("carousel") or {}
    scoped["instagram_post"] = approved.get("instagram_post") or {}
    return scoped


def ensure_ig_images(content: dict) -> bool:
    """Render the day's carousel / feed images if none exist on disk, or if the
    ones on disk fail jar provenance.

    Oct 18: the provenance registry had been deleted, so day290's committed
    slides were ``unregistered_image`` and every retry held the morning slot
    forever — files existed, so nothing was ever re-rendered. Re-rendering goes
    through the real-jar compositor, which records fresh provenance; the
    publish-time verification itself is unchanged.
    """
    try:
        from content_generator.publisher.instagram import _find_carousel_images
        imgs = _find_carousel_images(_feed_content_for_discovery(content))
        if imgs:
            from content_generator.creative.jar_provenance import verify_creative_suite
            ok, issues = verify_creative_suite(imgs)
            if ok:
                return True
            log.warning("[retry] on-disk IG images fail provenance (%s) — re-rendering", "; ".join(issues)[:300])
    except Exception:
        pass
    try:
        from content_generator.scheduler.daily import _do_generate_images
        from content_generator.core.ist_dates import asset_date
        _prev = os.environ.get("CREATIVE_ASSET_DATE")
        os.environ["CREATIVE_ASSET_DATE"] = asset_date(content)
        try:
            res = _do_generate_images(content, int(content.get("day_number") or 0))
        finally:
            if _prev is None:
                os.environ.pop("CREATIVE_ASSET_DATE", None)
            else:
                os.environ["CREATIVE_ASSET_DATE"] = _prev
        log.info("[retry] rendered IG images: %s", {k: (len(v) if isinstance(v, list) else bool(v)) for k, v in (res or {}).items()})
        return bool((res or {}).get("carousel") or (res or {}).get("instagram_post"))
    except Exception as e:
        log.error("[retry] IG image render failed: %s", e)
        return False


def ensure_yt_video(content: dict) -> bool:
    """Render the native Short when retry is about to publish YouTube.

    A reel mp4 is not this file. A failed render leaves the publish path to
    fail closed instead of uploading another asset.
    """
    from content_generator.publisher.youtube import find_native_short
    if find_native_short(content):
        return True
    piece = None
    if isinstance(content, dict):
        for key in ("yt_short", "evening_yt_short"):
            cand = content.get(key)
            if isinstance(cand, dict) and cand:
                piece = cand
                break
    if not isinstance(piece, dict) or not piece:
        log.warning("[retry] no yt_short or evening_yt_short piece to render")
        return False
    try:
        from content_generator.core.ist_dates import asset_date
        from content_generator.creative.short_video import build_short_video
        path = build_short_video(
            piece, int(content.get("day_number") or 0), on_date=asset_date(content))
    except Exception:
        log.exception("[retry] native short render failed")
        return False
    if not path:
        log.warning("[retry] native short render returned no file")
        return False
    return bool(find_native_short(content) or path)


def _preserve_live_assets_from_disk(content: dict, date: str) -> None:
    """Ensure any asset already verified live in the ledger or prior content is not overwritten."""
    if not isinstance(content, dict):
        return
    try:
        from content_generator.core.live_piece_guard import restore_live_pieces
        restore_live_pieces(content)
    except Exception as exc:
        log.warning("[retry] live piece restore skipped: %s", exc)
    try:
        from content_generator.core.live_piece_guard import KNOWN_LABELS, extract_piece, place_piece
        from content_generator.publisher.publishing_ledger import is_asset_verified_live
        from content_generator.scheduler.publish_recovery import _load_content
    except Exception as exc:
        log.warning("[retry] live piece disk preserve skipped: %s", exc)
        return
    on_disk, _ = _load_content(date)
    if not isinstance(on_disk, dict):
        return
    snaps = content.get("_posted_snapshots") if isinstance(content.get("_posted_snapshots"), dict) else {}
    for label in KNOWN_LABELS:
        if label in snaps:
            continue
        if not is_asset_verified_live(date, label):
            continue
        disk_piece = extract_piece(on_disk, label)
        if disk_piece:
            place_piece(content, label, disk_piece)


def release_viral_only_holds(content: dict) -> list[str]:
    """Free pieces a saved pack holds ONLY for the 9.0 viral score (advisory flag on).

    Owner instruction 8 Dec 2026: "keep posting daily for all platforms and all
    types". A ladder exhaustion whose sole reason is a viral score under 9.0 no
    longer makes a piece unpublishable; editorial 8.0, the honesty screen and every
    truth gate still apply. Returns the labels released (the caller saves the pack).
    """
    from content_generator.core import viral_advisory
    from content_generator.core.live_piece_guard import KNOWN_LABELS
    if not viral_advisory.enabled() or not isinstance(content, dict):
        return []
    released = []
    for label in KNOWN_LABELS:
        piece = _piece_slot(content, label)[2]
        if piece and viral_advisory.release_stale_holds(piece, label, content.get("day_number")):
            log.warning("[retry] %s was held only by the 9.0 viral score; released on advisory", label)
            released.append(label)
    return released


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        from content_generator.scheduler.daily import _do_fetch_insights
        _do_fetch_insights()
    except Exception as exc:
        logging.getLogger(__name__).warning("retry-unposted pre-flight measurement skipped: %s", exc)
    from content_generator.core.ist_dates import today_ist
    from content_generator.publisher.publishing_ledger import records_for_today
    from content_generator.scheduler.publish_recovery import _load_content

    now = dt.datetime.now(dt.timezone.utc)
    now_ist = now + dt.timedelta(hours=5, minutes=30)
    ist_hour = now_ist.hour
    date = today_ist().isoformat()
    only = None
    override = os.getenv("RETRY_DATE", "").strip()
    if override:
        # Manual backfill of a past day: every slot of that day is due.
        date = dt.date.fromisoformat(override).isoformat()
        ist_hour = 23
    elif ist_hour < 6:
        # Evening backstop across midnight: a dropped 21:53 cron (or a crash)
        # must not lose yesterday's mandatory evening reel.
        y = (dt.date.fromisoformat(date) - dt.timedelta(days=1)).isoformat()
        due = [t for t in EVENING_REEL_TARGETS if t in unposted_targets(records_for_date(y), 23)]
        if ist_hour < STORY_CARRYOVER_UNTIL_IST:
            y_records = records_for_date(y)
            y_content, _y_why = _load_content(y)
            if story_carryover_due(y, y_records, y_content):
                log.warning("Story carry-over: %s cleared Story (8.0/9.0) still unposted; publishing it now.", y)
                due.append("ig_story")
        if due:
            log.warning("Evening backstop: %s still missing %s; publishing them now.", y, due)
            date, ist_hour, only = y, 23, set(due)
    if not override:
        # Nightly 17 Dec: after 22:05 IST, dispatch daily slot=evening when no
        # evening run has started. Needs a token with actions:write in env.
        try:
            from content_generator.scheduler import evening_backstop
            verdict = evening_backstop.maybe_dispatch(now_ist)
            if not verdict.startswith("skip:before"):
                log.warning("[retry] evening backstop: %s", verdict)
        except Exception as exc:
            log.warning("[retry] evening backstop skipped: %s", exc)
    content, why = _load_content(date)
    if content is None:
        log.info("No pack for %s yet (%s); carry-over waits for today's generate.", date, why)
        return 0

    records = records_for_date(date)
    missing = [t for t in unposted_targets(records, ist_hour, now_ist) if not target_refuses_retry(records, t)]
    if only is not None:
        missing = [t for t in missing if t in only]
    # Reel targets stay in `missing` after the evening slot time, including
    # 22:00-22:15. The cron publishes one reel; the others are this retry's.
    minute = now_ist.minute if ist_hour == now_ist.hour else 0
    # A missing mandatory slot is never parked in backoff.
    todo = prioritise([t for t in missing if is_mandatory(t) or backoff_ok(records, t, now)])
    if not todo:
        log.info("Nothing unposted (or all in backoff) for %s.", date)
        return 0
    log.warning("Unposted today: %s", todo)

    # 0a. Nightly 17 Dec: regenerate pieces brand validation rejects (linkedin_post
    # anecdote loop, growth_reel_fb truth/UTM rejections), reasons fed back.
    try:
        if regenerate_brand_rejected(content, records):
            content, _why = _load_content(date)
            if content is None:
                return 0
    except Exception as exc:
        log.warning("[retry] brand-rejection regen skipped: %s", exc)

    # 0. A piece held only by the 9.0 viral score is publishable (advisory flag).
    if release_viral_only_holds(content):
        from content_generator.pipeline.generator import save_content as _save_released
        _save_released(content)

    # 0b. Nightly 13 Dec: an approved growth_reel gets its publish chance BEFORE the
    # regeneration ladder. On 13 Dec it was released on advisory at 21:38 IST, the
    # ladder then spent ~40 minutes on other targets, and the morning slot reached
    # growth_reel at 22:20 IST, after its 21:53 IST window closed. The morning reel
    # path keeps its own window check, ledger idempotency and reel gap rules.
    approved = _approved(content)
    publish_growth_reel_early(content, todo, approved, date, only=only)

    # 1. Ladder-regenerate blocked pieces for those targets (gate unchanged).
    need = []
    for t in todo:
        labels = TARGETS[t][2]
        if not any(l in approved for l in labels):
            need.extend(labels[:1])
    from content_generator.scheduler.daily import _do_editorial
    from content_generator.pipeline.generator import save_content
    import time as _time
    regen_need = labels_to_regen(todo, approved, records)
    deadline = _time.monotonic() + MANDATORY_BUDGET_S
    passes = 0
    while regen_need and passes < 2 and _time.monotonic() < deadline:
        passes += 1
        regen_need = [label for label in regen_need if not label_regen_capped(content, label)]
        if not regen_need:
            break
        log.warning("Gate regen (from scratch, 8.0 editorial / 9.0 viral unchanged): %s", regen_need)
        mark_fresh(content, regen_need)
        _do_editorial(content, only=set(regen_need))
        _preserve_live_assets_from_disk(content, date)
        save_content(content)
        approved = _approved(content)
        regen_need = [
            label for label in regen_need
            if label not in approved and not _piece_stopped(content, label)
        ]
    handled = set(labels_to_regen(todo, {}, records))
    need = [l for l in need if l not in approved and l not in handled]
    if need:
        _do_editorial(content, only=set(need))
        save_content(content)
        approved = _approved(content)

    # A claim-blocked Story otherwise republishes the same story_1 forever.
    # Save before the slot reloads the pack from disk.
    # Price-only holds on an already 8.0/9.0 Story are repaired here — they
    # are not in labels_to_regen (ig_story maps to carousel/feed labels).
    if repair_unposted_story_prices(content) or recover_blocked_stories(content, todo):
        save_content(content)

    # 2. Publish through the normal paths; the ledger dedupes by date+slot+platform+asset.
    failures = []
    plan = publish_plan(
        todo, approved, ist_hour, minute, override=bool(override), only=only, missing=missing)
    prewarm = plan["prewarm"]
    slots = plan["slots"]
    if ("ig_feed" in todo or "carousel" in todo) and "morning" in slots:
        ensure_ig_images(content)
    if "youtube" in todo and "yt_short" in approved and "generate" in slots:
        ensure_yt_video(content)
    os.environ.setdefault("ENABLE_TIMED_SLOTS", "true")
    if "generate" in slots:
        os.environ["FORCE_SLOT"] = "generate"
        from content_generator.publisher.dispatcher import publish_all
        res = publish_all(content, day_number=int(content.get("day_number") or 0))
        log.info("generate-path result: %s", res.get("summary"))
    from content_generator.scheduler.slots import run_publish_slot
    on_date = dt.date.fromisoformat(date)
    for slot in ("morning", "evening"):
        if slot not in slots:
            continue
        os.environ["FORCE_SLOT"] = slot
        if slot == "evening":
            assets = list(plan["reels"]) + [
                a for a in evening_independent_assets(
                    todo, approved, ist_hour, minute, override=bool(override), only=only)
                if a not in plan["reels"]]
            for asset in assets:
                res = run_publish_slot(slot, force_retry=True, on_date=on_date, only_asset=asset)
                log.info("%s %s result: %s", slot, asset, res.get("status"))
            continue
        if only is not None and "ig_story" in only:
            # Carry-over: post only the cleared Story, never yesterday's feed.
            res = run_publish_slot(slot, force_retry=True, on_date=on_date, only_asset="stories")
            log.info("%s story carry-over result: %s", slot, res.get("status"))
            continue
        res = run_publish_slot(slot, force_retry=True, on_date=on_date)
        log.info("%s result: %s", slot, res.get("status"))
    blocked = [t for t in todo if not any(l in approved for l in TARGETS[t][2])]
    # Prewarming a reel before the evening slot is expected; every other target
    # selected for this run must now be present in the authoritative ledger.
    checked_todo = [t for t in todo if t not in prewarm]
    after_records = records_for_date(date)
    remaining = [t for t in checked_todo if t in unposted_targets(after_records, ist_hour)]
    unresolved = sorted(set(blocked + remaining))
    if unresolved:
        if threads_only_auth_block(unresolved, after_records):
            log.warning(
                "Threads credential block is retryable and does not fail this job: %s",
                unresolved,
            )
            return 0
        refused = [t for t in unresolved if target_refuses_retry(after_records, t)]
        retryable = [t for t in unresolved if t not in refused]
        capped = [t for t in retryable if regen_cap_blocks_target(content, t)]
        still_open = [t for t in retryable if t not in capped]
        if retryable and not still_open:
            log.warning(
                "RETRY-UNPOSTED: %s regen cap reached for %s; recovery chain will not re-dispatch.",
                date, capped,
            )
            return 0
        if refused and not retryable:
            msg = (
                f"RETRY-UNPOSTED: {date} will not retry {refused} "
                f"(retry limit reached after a real publish attempt). "
                f"Recovery chain will not re-dispatch."
            )
        else:
            msg = (
                f"RETRY-UNPOSTED: {date} still has targets not published after recovery: "
                f"{unresolved}; next attempt is scheduled by the recovery chain."
            )
        log.error(msg)
        try:
            from content_generator.scheduler.watchdog import alert_failure
            alert_failure(msg)
        except Exception:
            log.exception("[retry] failure alert could not be delivered")
        return 1
    return 0



# Nightly 17 Dec: brand validation rejects a piece (e.g. linkedin_post with an
# unverifiable buyer / co-packer / family anecdote) but the publisher only logs
# "Skipping linkedin_post — held; not attempted" and writes no ledger row, so
# labels_to_regen never queued it. LinkedIn also drops out of todo outside its
# 08:00-10:30 IST window. These labels are regenerated when brand validation
# rejects them, whatever the posting window; publishing still goes through the
# unchanged gates and the normal LinkedIn window.
BRAND_REGEN_LABELS = ("linkedin_post", "growth_reel_fb")
BRAND_REGEN_TARGET = {"linkedin_post": "linkedin", "growth_reel_fb": "evening_fb"}
BRAND_REGEN_MAX_ROUNDS = int(os.getenv("BRAND_REGEN_MAX_ROUNDS", "3"))


def brand_rejection_reasons(label: str, piece: dict) -> list[str]:
    """Brand-validation errors for a saved piece ([] when it passes or cannot be checked)."""
    if not isinstance(piece, dict) or not piece:
        return []
    try:
        from content_generator.core.brand_validator import validate_asset
        ok, errs = validate_asset(label, piece)
    except Exception as exc:
        log.warning("[retry] brand check for %s failed to run: %s", label, exc)
        return []
    if ok:
        return []
    return [str(e) for e in (errs or [])] or ["brand validation rejected the piece"]


def _target_live(records: list[dict], target: str) -> bool:
    slot, platforms, _labels, _hour = TARGETS[target]
    return any(_row_covers(r, target, slot, platforms) for r in records or [])


def brand_rejected_labels(content: dict, records: list[dict]) -> dict[str, list[str]]:
    """{label: rejection reasons} for unposted pieces that brand validation rejects."""
    out: dict[str, list[str]] = {}
    if not isinstance(content, dict):
        return out
    active = active_targets()
    try:
        from content_generator.core.live_piece_guard import live_labels
        live = set(live_labels(content, records))
    except Exception:
        live = set()
    rounds = content.get("brand_regen_rounds") or {}
    for label in BRAND_REGEN_LABELS:
        target = BRAND_REGEN_TARGET[label]
        if target not in active or label in live or _target_live(records, target):
            continue
        if int(rounds.get(label) or 0) >= BRAND_REGEN_MAX_ROUNDS:
            continue
        piece = _piece_slot(content, label)[2]
        reasons = brand_rejection_reasons(label, piece or {})
        if reasons:
            out[label] = reasons
    return out


def regenerate_brand_rejected(content: dict, records: list[dict]) -> list[str]:
    """Regenerate brand-rejected pieces from scratch with the rejection reasons fed back.

    The editorial loop re-runs schema, brand validation, the 8.0 editorial score
    and the viral check on every new draft; nothing here approves or publishes.
    """
    rejected = brand_rejected_labels(content, records)
    if not rejected:
        return []
    if "growth_reel_fb" in rejected and isinstance(content.get("growth_reel_fb"), dict):
        # Deterministic fix first: tag caption/CTA store links with UTM (never on-screen text).
        try:
            from content_generator.scheduler.daily import _inject_brand_into_piece
            _inject_brand_into_piece("growth_reel_fb", content["growth_reel_fb"])
        except Exception as exc:
            log.warning("[retry] growth_reel_fb UTM tagging skipped: %s", exc)
        left = brand_rejection_reasons("growth_reel_fb", content["growth_reel_fb"])
        if not left:
            log.info("[retry] growth_reel_fb brand rejection cleared by UTM tagging; gates re-checked at publish")
            rejected.pop("growth_reel_fb")
            from content_generator.pipeline.generator import save_content as _save_tagged
            _save_tagged(content)
            if not rejected:
                return ["growth_reel_fb"]
        else:
            rejected["growth_reel_fb"] = left
    rounds = content.setdefault("brand_regen_rounds", {})
    notes = content.setdefault("brand_regen_feedback", {})
    for label, reasons in rejected.items():
        rounds[label] = int(rounds.get(label) or 0) + 1
        notes[label] = ("Previous draft REJECTED by brand validation: " + " | ".join(reasons))[:900]
        log.warning("[retry] %s rejected by brand validation; regenerating (round %d/%d) with reasons: %s",
                    label, rounds[label], BRAND_REGEN_MAX_ROUNDS, reasons[:4])
    labels = list(rejected)
    mark_fresh(content, labels)
    for label in labels:
        piece = _piece_slot(content, label)[2]
        if isinstance(piece, dict):
            piece["regen_feedback"] = notes[label]
    from content_generator.scheduler.daily import _do_editorial
    _do_editorial(content, only=set(labels))
    from content_generator.pipeline.generator import save_content
    save_content(content)
    for label in labels:
        piece = _piece_slot(content, label)[2] or {}
        still = brand_rejection_reasons(label, piece)
        if still:
            log.warning("[retry] %s still rejected by brand validation after regen: %s", label, still[:4])
        else:
            log.info("[retry] %s passes brand validation after regen (all gates still apply)", label)
    return labels


def growth_reel_window_open_now(date: str, now_ist: dt.datetime | None = None) -> bool:
    """True while today's growth_reel window is open (never for a past content day)."""
    from content_generator.core.ist_dates import today_ist
    from content_generator.core.reel_schedule import reel_window_open
    if now_ist is None:
        now_ist = dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=5, minutes=30)
    if str(date) != today_ist().isoformat():
        return False
    return reel_window_open("growth_reel", now_ist.hour, now_ist.minute)


def publish_growth_reel_early(content: dict, todo: list[str], approved: dict, date: str, *,
                              only: set | None = None) -> dict | None:
    """Publish an approved, unposted growth_reel before regeneration work, while open."""
    if "growth_reel" not in (todo or []) or "growth_reel" not in (approved or {}):
        return None
    if only is not None and "growth_reel" not in only:
        return None
    if not growth_reel_window_open_now(date):
        return None
    try:
        from content_generator.core.instagram_pause import instagram_paused
        if instagram_paused():
            return None
        from content_generator.scheduler.slots import run_publish_slot
        os.environ["FORCE_SLOT"] = "morning"
        res = run_publish_slot("morning", force_retry=True, on_date=dt.date.fromisoformat(date),
                               only_asset="growth_reel")
        log.info("[retry] growth_reel early publish (window open): %s", (res or {}).get("status"))
        return res
    except Exception as exc:
        log.warning("[retry] growth_reel early publish skipped: %s", exc)
        return None


def _cli() -> int:
    import sys
    from content_generator.core.publishing_pause import publishing_paused
    if publishing_paused():
        # Owner pause: nothing is due, nothing is published, the chain stops.
        if "--pending" in sys.argv[1:]:
            print("PENDING:")
        else:
            print("[retry] publishing paused by config/publishing_pause.json; nothing published")
        return 0
    if "--pending" in sys.argv[1:]:
        logging.basicConfig(level=logging.ERROR)
        try:
            pending = pending_targets()
        except Exception as exc:
            logging.getLogger(__name__).error("pending probe failed: %s", exc)
            print("PENDING_ERROR:" + type(exc).__name__)
            return 1
        print("PENDING:" + ",".join(pending))
        return 0
    return main()


if __name__ == "__main__":
    raise SystemExit(_cli())
