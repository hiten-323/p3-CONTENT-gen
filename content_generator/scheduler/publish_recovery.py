"""Retry due, explicitly retryable publishing failures without duplicating prior successes."""
from __future__ import annotations

import datetime
import json
import logging
import os
import re
import sys
from pathlib import Path

from content_generator.core.ist_dates import content_matches_today
from content_generator.publisher.publishing_ledger import due_retry_groups, records_for_today

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)


def _load_content(date_iso: str) -> tuple[dict | None, str]:
    path = Path("output") / f"content_{date_iso}.json"
    if not path.exists():
        return None, f"missing content file {path}"
    try:
        content = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return None, f"content file cannot be parsed: {exc}"
    fresh, why = content_matches_today(content, today=datetime.date.fromisoformat(date_iso))
    if not fresh:
        return None, why
    from content_generator.core.draft_purge import purge_banned_drafts
    purge_banned_drafts(content)
    normalize_handle(content)
    return content, ""


_OLD_HANDLE = re.compile(r"@puritybeans\b", re.I)
_ROOT_CTA = re.compile(r"so you never drink (?:roasted root|fake coffee) again", re.I)


def normalize_handle(obj):
    """Rewrite the retired @puritybeans handle (and its anti-chicory CTA tail)
    in already-saved drafts, so the growth gate's wrong_handle hard fail can clear."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            obj[k] = normalize_handle(v)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            obj[i] = normalize_handle(v)
    elif isinstance(obj, str):
        out = _ROOT_CTA.sub("for one buying check you can save", obj)
        return _OLD_HANDLE.sub(lambda m: "@PUREPANTRYPROVISIONS" if m.group(0).isupper() else "@purepantryprovisions", out)
    return obj


def outcome_fails_recovery(platform: str, outcome: dict) -> bool:
    """True when this platform result should fail the recovery job.

    Intentional holds must not fail recovery: Instagram/Facebook held for
    their timed slot, the autonomous one-idea-per-day / daily-cap holds, and
    the owner-held Threads/YouTube credential/auth blocks (already alerted
    and ledgered; held and reported, never forced). A real failure -- a
    generation error, an unexpected platform error, an Instagram auth
    failure -- still fails, so recovery stays fail-closed where it matters.
    """
    if not isinstance(outcome, dict):
        return False
    if outcome.get("success") or outcome.get("skipped") or outcome.get("held"):
        return False
    from content_generator.core.publish_contract import platform_hold_is_non_failing
    if platform_hold_is_non_failing(platform, outcome):
        log.warning("%s intentional/auth hold stays reported, not failed: %s",
                    platform, outcome.get("error"))
        return False
    from content_generator.publisher.publishing_ledger import threads_auth_block
    if threads_auth_block({"platform": platform, "status": "FAILED", "error": outcome.get("error") or ""}):
        log.warning("Threads credential block stays retryable: %s", outcome.get("error"))
        return False
    return True


def main() -> int:
    from content_generator.core.publishing_pause import publishing_paused
    if publishing_paused():
        log.warning("Publishing paused by config/publishing_pause.json; no recovery publishing")
        return 0
    groups = due_retry_groups()
    if not groups:
        today_records = records_for_today()
        counts = {}
        for record in today_records:
            status = str(record.get("status", "UNKNOWN"))
            counts[status] = counts.get(status, 0) + 1
        log.info("No due retries. Ledger states: %s", counts)
        return 0

    failures = []
    for item in groups:
        slot = item["slot"]
        date = item["content_date"]
        if slot == "evening":
            # Autonomous mode owes nothing in the evening (one piece per
            # platform per day, published generate+morning). A stale evening
            # ledger row is reported here, not retried and not failed.
            try:
                from content_generator.core.autonomous_gate import autonomous_enabled
                if autonomous_enabled():
                    log.warning("Evening slot %s held in autonomous mode "
                                "(autonomous_one_idea_per_day); nothing due, "
                                "not a recovery failure", date)
                    continue
            except Exception as exc:
                log.error("Autonomous check failed (%s); treating evening "
                          "retry as due (fail closed)", type(exc).__name__)
        content, why = _load_content(date)
        if content is None:
            log.error("Refusing retry for %s %s: %s", date, slot, why)
            failures.append(f"{date} {slot}: {why}")
            continue
        day = int(content.get("day_number") or 0)
        log.warning("Retrying due failed platform(s) for slot=%s date=%s", slot, date)
        if slot == "generate":
            from content_generator.publisher.dispatcher import publish_all
            result = publish_all(content, day_number=day)
            for platform, outcome in result.items():
                if platform in ("summary", "published_platforms", "timestamp") or not isinstance(outcome, dict):
                    continue
                if outcome_fails_recovery(platform, outcome):
                    failures.append(f"{platform}: {outcome.get('error') or 'not published'}")
            log.info("Generate-slot recovery: %s", result.get("summary", "completed"))
        elif slot in ("morning", "evening"):
            from content_generator.scheduler.slots import run_publish_slot
            from content_generator.core.publish_contract import evaluate, format_report
            result = run_publish_slot(slot, force_retry=True, on_date=datetime.date.fromisoformat(date))
            log.info("Slot recovery result:\n%s", format_report(result))
            verdict = evaluate(result)
            if not verdict.get("ok"):
                failures.append(f"{slot}: {verdict.get('detail', verdict.get('status'))}")
        else:
            log.error("Unknown ledger slot %s; skipping", slot)
            failures.append(f"{slot}: unknown slot")

    if failures:
        message = "PURITY BEANS PUBLISH RECOVERY INCOMPLETE\n" + "\n".join(failures)
        log.error("RECOVERY INCOMPLETE: %s", "; ".join(failures))
        try:
            from content_generator.scheduler.watchdog import alert_failure
            alert_failure(message)
        except Exception as exc:
            log.error("Failure alert could not be delivered: %s", exc)
        return 1
    log.info("Due publishing retries completed. Ledger remains authoritative; unverified and ambiguous outcomes are not reported as verified live.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
