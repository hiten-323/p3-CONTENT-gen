"""
The publish result contract — what a run must prove before it may report success.

WHY THIS EXISTS

The workflow's check was "did we publish to at least one platform", read from a
`published_platforms` list. Two things were wrong with it:

  1. run_publish_slot() never returned that key. It returns the publisher's own
     dict, so on the morning and evening slots — the runs that actually post to
     Instagram — the key was always absent and the check exited 0 with a
     warning. Those slots have never been verified.

  2. "Something published" is not the same as "what was supposed to publish did".
     Instagram is the publish slot's obligation. Facebook mirrors that post.
     An expired Facebook token is logged and reported, and it does not turn
     a successful Instagram publish into a failed run.

So a run now declares what it EXPECTED to publish and what actually happened,
per platform, and the workflow compares the two. A missing contract is a hard
failure: a run that cannot say what it did has not demonstrated that it did
anything.

DELIBERATELY DISTINCT STATES

    skipped   an explicit, allow-listed decision not to publish -> green
    held      unexpected hold (stale file, empty gate, ...)  -> RED
    published Instagram (and any other fatal platform) succeeded -> green
    partial   a fatal expected platform failed               -> RED
    missing   no contract at all                             -> RED

Facebook is a mirror. When Instagram published, a Facebook failure is a
warning on an otherwise green publish. When Instagram itself failed, the
run stays red.

A hold is green only for an explicit allow-list (already published today,
founder dry-run). Every other hold used to exit 0, so morning and evening
could publish nothing and still look successful.
"""
from __future__ import annotations
import datetime
import logging
import os

logger = logging.getLogger(__name__)

CONTRACT_VERSION = "1.0.0"

# What each slot is responsible for. Defined once in core/slot_registry, which
# is also where the schedule lives — a slot's time and its obligations are the
# same decision and drifted apart when they were stated separately.
from content_generator.core.slot_registry import (   # noqa: E402
    SLOTS_BY_ID, expected_platforms,
)

SLOT_EXPECTATIONS: dict[str, list[str]] = {
    sid: list(s.get("expects", [])) for sid, s in SLOTS_BY_ID.items()
}

# A slot may finish without posting and still be green only for these.
# Match is a case-insensitive substring of the contract reason.
LEGIT_HOLDS = (
    "already_ran",
    "already_published",
    "already published",
    "auto_publish_disabled",
    "auto_publish=false",
    # Two reels a day, spread across the day (owner, 2 Nov 2026). These are
    # deliberate schedule holds; retry-unposted still owns the slot's reel.
    "reel_retired",
    "daily_reel_cap",
    "reel_gap",
    # Autonomous mode (owner, 19 Dec 2026): one piece per platform per day.
    # The evening slot is a deliberate skip, Instagram/Facebook are held by
    # the generate run for their timed morning slot, and a platform that has
    # already used its one daily piece is capped. All three are the safety
    # system working, not a silent failure -- but they are still reported
    # (as warnings / a held status), never as published.
    "autonomous_one_idea_per_day",
    "one_idea_per_day",
    "held_for_timed_slot",
    "daily_cap",
    "daily_post_cap",
    "max_daily_posts",
)

# Threads/YouTube are auth-held by owner decision (expired Threads token,
# YouTube auth failure, 19 Dec 2026): held and reported, not forced and not
# a reason to turn an otherwise-good run red. This exemption is deliberately
# narrow -- it applies only to these platforms and only to credential/auth
# errors. An auth failure on Instagram/Facebook/LinkedIn, or any non-auth
# error anywhere, still fails the run.
AUTH_HELD_PLATFORMS = ("threads", "youtube")
AUTH_HOLD_MARKERS = (
    "platform_unhealthy:auth_failed",
    "platform_unhealthy:not_configured",
    "credential_block",
    "auth_failed",
    "not_configured",
    "expired_access_token",
    "http 401",
    "http 403",
    "401 unauthorized",
    "403 forbidden",
)


# Quality-gate holds: nothing passed the 8.0 gate yet. The bar is not lowered;
# the slot stays green (with a warning) because retry-unposted.yml regenerates
# and publishes the missing piece every 30 minutes. Failing the run here only
# blocked later steps (state push) without getting anything posted.
GATE_HOLDS = (
    "canonical_validation_failed",
)


def hold_is_gate_retry(reason: str) -> bool:
    """True when a hold is the quality gate blocking; retry-unposted picks it up."""
    text = (reason or "").strip().lower()
    return any(token in text for token in GATE_HOLDS)


def hold_is_expected(reason: str) -> bool:
    """True when a hold/skip is an intentional non-publish, not a silent failure."""
    text = (reason or "").strip().lower()
    return any(token in text for token in LEGIT_HOLDS)


def platform_hold_is_non_failing(platform: str, result: dict) -> bool:
    """True when one expected platform's non-publish is intentional.

    Covers the deliberate holds in LEGIT_HOLDS (timed-slot hold, autonomous
    one-idea-per-day, daily cap) on any platform, plus credential/auth
    holds on the owner-held Threads/YouTube only. Everything else -- a
    container error, a generation failure, an Instagram auth failure --
    remains a real, run-failing miss.
    """
    result = result or {}
    error = str(result.get("error") or result.get("reason") or "")
    if hold_is_expected(error):
        return True
    if str(platform or "").strip().lower() in AUTH_HELD_PLATFORMS:
        text = error.strip().lower()
        return any(token in text for token in AUTH_HOLD_MARKERS)
    return False


def autonomous_slot_expectations() -> dict[str, list[str]]:
    """Slot obligations under autonomous mode: the evening slot owes nothing."""
    return {sid: expected_platforms(sid, autonomous=True) for sid in SLOTS_BY_ID}


def build(slot: str, day: int, expected: dict, results: dict,
          generation_id: str = "", status: str = "", reason: str = "") -> dict:
    """
    Assemble the contract a run reports back.

    expected: {"instagram": ["carousel"], "facebook": ["carousel"]}
    results:  {"instagram": {"status": "published", "asset_id": ..., "remote_id": ...}}
    """
    contract = {
        "contract_version": CONTRACT_VERSION,
        "run_id":        os.getenv("GITHUB_RUN_ID", "") or datetime.datetime.now()
                         .strftime("local_%Y%m%d_%H%M%S"),
        "generation_id": generation_id,
        "slot":          slot,
        "day":           day,
        "expected":      expected or {},
        "results":       results or {},
        "reason":        reason,
    }
    contract["status"] = status or evaluate(contract)["status"]
    # Retained so older readers of the result keep working; the contract above
    # is what the workflow actually checks.
    contract["published_platforms"] = [
        p for p, r in (results or {}).items()
        if str((r or {}).get("status")) == "published"
    ]
    return contract


def evaluate(contract: dict) -> dict:
    """
    Compare expected against actual.
    Returns {"status": ..., "ok": bool, "missing": [...], "detail": str}
    """
    if not isinstance(contract, dict):
        return {"status": "missing", "ok": False, "missing": [],
                "detail": "no publish contract in the run result"}

    # A contract that names expected platforms is judged per platform below,
    # even when build() already stamped it "held": re-evaluating that stamp
    # against the (empty) top-level reason would turn an intentional
    # per-platform hold back into a failure. The shortcut is only for
    # whole-slot skips/holds, which expect nothing.
    if not contract.get("expected") and (
            contract.get("_skipped") or contract.get("skipped")
            or contract.get("status") in ("skipped", "held")):
        status = contract.get("status") if contract.get("status") in ("skipped", "held") else "skipped"
        reason = contract.get("reason") or status
        if hold_is_gate_retry(reason):
            return {"status": status, "ok": True, "missing": [], "retry": True,
                    "warnings": [f"{reason}: queued for retry-unposted (gate unchanged)"],
                    "detail": reason}
        ok = hold_is_expected(reason)
        return {"status": status, "ok": ok, "missing": [], "detail": reason}

    if "expected" not in contract:
        return {"status": "missing", "ok": False, "missing": [],
                "detail": "no publish contract in the run result"}

    expected = contract.get("expected") or {}
    results  = contract.get("results") or {}
    missing  = []
    warnings = []
    instagram_ok = _instagram_published(expected, results)
    published = []
    for platform in expected:
        r = results.get(platform) or {}
        if str(r.get("status")) == "published":
            published.append(platform)
            continue
        line = _platform_line(platform, r)
        if platform_hold_is_non_failing(platform, r):
            # Intentional hold (timed slot / daily cap / owner auth-held
            # Threads-YouTube): reported as a warning, never as published,
            # and it does not turn the run red.
            warnings.append(line)
        elif platform == "facebook" and instagram_ok:
            warnings.append(line)
        else:
            missing.append(line)

    if not expected:
        return {"status": "nothing_expected", "ok": True, "missing": [],
                "warnings": [], "detail": "this slot publishes nothing"}
    if missing:
        return {"status": "partial", "ok": False, "missing": missing,
                "warnings": warnings,
                "detail": "expected but not published: " + "; ".join(missing)}
    if warnings and not published:
        # Nothing published, but every expected platform was intentionally
        # held (e.g. a delayed evening run holding Instagram/Facebook for
        # their timed slot). Green, and honestly labelled held -- not
        # "published", and not a partial failure.
        return {"status": "held", "ok": True, "missing": [],
                "warnings": warnings,
                "detail": "intentional hold, nothing due this slot: " + "; ".join(warnings)}
    if warnings:
        return {"status": "published", "ok": True, "missing": [],
                "warnings": warnings,
                "detail": "published with held/warning platform(s): " + "; ".join(warnings)}
    return {"status": "published", "ok": True, "missing": [], "warnings": [],
            "detail": f"all {len(expected)} expected platform(s) published"}


def _instagram_published(expected: dict, results: dict) -> bool:
    if "instagram" not in (expected or {}):
        return False
    return str((results.get("instagram") or {}).get("status")) == "published"


def _platform_line(platform: str, result: dict) -> str:
    line = f"{platform} ({result.get('status') or 'no result'}"
    if result.get("error"):
        line += f": {result.get('error')}"
    return line + ")"


def format_report(contract: dict) -> str:
    """Human-readable per-platform outcome for the CI log."""
    ev = evaluate(contract)
    lines = [f"slot={contract.get('slot')} day={contract.get('day')} "
             f"run_id={contract.get('run_id')} -> {ev['status'].upper()}"]
    if ev["status"] in ("skipped", "held") and not contract.get("expected"):
        mark = "OK  " if ev["ok"] else "FAIL"
        lines.append(f"  {mark} REASON: {ev['detail']}")
        return "\n".join(lines)
    expected = contract.get("expected") or {}
    results  = contract.get("results") or {}
    instagram_ok = _instagram_published(expected, results)
    for platform in sorted(set(expected) | set(results)):
        if platform not in expected:
            lines.append(f"  {platform.upper():<10} — not expected this slot")
            continue
        r = results.get(platform) or {}
        published = str(r.get("status")) == "published"
        if published:
            mark = "OK  "
        elif platform_hold_is_non_failing(platform, r) or (platform == "facebook" and instagram_ok):
            mark = "WARN"
        else:
            mark = "FAIL"
        detail = r.get("remote_id") or r.get("error") or r.get("status") or "no result"
        lines.append(f"  {platform.upper():<10} {mark} {detail}")
    return "\n".join(lines)
