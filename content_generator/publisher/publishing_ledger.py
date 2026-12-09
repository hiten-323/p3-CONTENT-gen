"""Durable per-platform publishing ledger and duplicate-safe retry wrapper.

A successful API response is recorded as PUBLISHED_UNVERIFIED unless the adapter
explicitly confirms read-back. Ambiguous timeouts are never blindly retried.
"""
from __future__ import annotations

import datetime as dt
import logging
import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Callable

_PATH = Path(os.getenv("PUBLISH_LEDGER_PATH", os.path.join(os.getenv("LEARNING_DIR", "output/learning"), "publishing_ledger.json")))
_LOCK = threading.RLock()
_MAX_ATTEMPTS = int(os.getenv("PUBLISH_MAX_ATTEMPTS", "3"))
_STALE_PUBLISHING_MINUTES = int(os.getenv("PUBLISH_STALE_MINUTES", "30"))


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _iso(value: dt.datetime | None = None) -> str:
    return (value or _now()).isoformat(timespec="seconds")


def _load() -> dict:
    if not _PATH.exists():
        return {"version": 1, "records": {}}
    try:
        raw = _PATH.read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, ValueError, TypeError) as exc:
        raise ValueError(f"Cannot safely read publishing ledger {_PATH}: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("records"), dict):
        raise ValueError(f"Invalid publishing ledger schema in {_PATH}")
    return data


def _save(data: dict) -> None:
    if not isinstance(data, dict) or not isinstance(data.get("records"), dict):
        raise ValueError("Cannot persist invalid publishing ledger structure: missing dict records")
    _PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=_PATH.name + ".", suffix=".tmp", dir=str(_PATH.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        with open(temp, "r", encoding="utf-8") as check_stream:
            parsed = json.load(check_stream)
            if not isinstance(parsed, dict) or not isinstance(parsed.get("records"), dict):
                raise ValueError("Temporary ledger content validation failed before replace")
        os.replace(temp, _PATH)
    finally:
        try:
            if os.path.exists(temp):
                os.unlink(temp)
        except OSError:
            pass


def _identity(content: dict, platform: str, slot: str, day_number: int) -> tuple[str, dict]:
    from content_generator.core.ist_dates import today_ist
    meta = (content.get("_asset_metadata") or [{}])[0] if isinstance(content, dict) else {}
    content_id = str(meta.get("content_id") or content.get("generation_id") or f"day-{day_number}")
    raw_date = str(content.get("date") or today_ist().isoformat()) if isinstance(content, dict) else today_ist().isoformat()
    try:
        from content_generator.core.ist_dates import content_matches_today
        fresh, _ = content_matches_today(content)
        content_date = today_ist().isoformat() if fresh else raw_date
    except Exception:
        content_date = raw_date
    asset = str(content.get("_publish_asset") or "").strip() if isinstance(content, dict) else ""
    parts = [content_date, slot, platform.lower(), content_id]
    if asset:
        parts.append(asset)
    key = "|".join(parts)
    return key, {
        "content_date": content_date, "content_id": content_id, "platform": platform.lower(),
        "slot": slot, "day_number": day_number, "asset": asset,
    }


def _due(record: dict, now: dt.datetime) -> bool:
    value = record.get("next_retry_at")
    if not value:
        # A FAILED record with no scheduled retry time (e.g. a pre-publish
        # gate hold) must stay retryable; otherwise it is stuck in
        # "retry_backoff" forever and the piece is never regenerated.
        return True
    try:
        return dt.datetime.fromisoformat(value.replace("Z", "+00:00")) <= now
    except (ValueError, TypeError):
        return False


# Local misses: the platform API was never called, so they cannot duplicate a
# post and must not burn the publish-attempt budget. Counting them (Oct 20
# morning IG `no_images`) made retry-unposted refuse the only recovery path.
_PREFLIGHT_MISSES = ("no_images", "no_video", "no_content")


_TRUTH_HOLD_ERRORS = {"product_truth_failed", "process_match_failed"}


def _gate_hold_error(error: str) -> bool:
    err = str(error or "").strip().lower()
    return err.startswith("prepublish_gate:") or err in _TRUTH_HOLD_ERRORS


def _preflight_miss(record: dict) -> bool:
    err = str((record or {}).get("error") or "").strip().lower()
    if _gate_hold_error(err):
        return True
    return err.split(":", 1)[0].strip() in _PREFLIGHT_MISSES


# Threads auth never created a post. The checkpoint is cleared by the account
# owner, so these rows must stay retryable past the normal attempt cap.
_THREADS_AUTH_MARKERS = (
    "credential_block:", "checkpoint", "http 401", "http 403",
    "identity mismatch", "oauth", "not_configured",
    "threads publishing credentials unavailable",
)


def threads_auth_block(record: dict) -> bool:
    """True when a Threads row failed on credentials, not on the post itself."""
    if str((record or {}).get("platform") or "").lower() != "threads":
        return False
    if (record or {}).get("credential_block") is True:
        return True
    err = str((record or {}).get("error") or "").lower()
    return any(token in err for token in _THREADS_AUTH_MARKERS)


def attempt_budget_exhausted(record: dict) -> bool:
    """True when another automatic publish of this row would be a duplicate risk."""
    if str((record or {}).get("status") or "") != "FAILED":
        return False
    if _preflight_miss(record) or threads_auth_block(record):
        return False
    try:
        attempts = int((record or {}).get("attempt_count") or 0)
    except (TypeError, ValueError):
        attempts = 0
    return attempts >= _MAX_ATTEMPTS


def record_credential_block(platform: str, reason: str, slot: str = "generate") -> dict:
    """Ledger one auth block. attempt_count stays 0 so retries keep trying it.

    A later verified publish for the same day and slot removes the row. Writing
    another block after that post is a no-op so recovery does not spin forever.
    """
    from content_generator.core.ist_dates import today_ist
    platform = str(platform or "").strip().lower()
    slot = str(slot or "").strip() or "generate"
    reason = " ".join(str(reason or "").split())
    error = reason if reason.lower().startswith("credential_block:") else f"credential_block: {reason}"
    error = error[:1000]
    content_date = today_ist().isoformat()
    key = "|".join((content_date, slot, platform, "credential_block"))
    now = _iso()
    with _LOCK:
        data = _load()
        posted = any(
            str(row.get("platform") or "").lower() == platform
            and str(row.get("content_date") or "")[:10] == content_date
            and row.get("slot") == slot
            and row.get("status") in POSTED_STATES
            and not row.get("credential_block")
            for row in data["records"].values()
        )
        if posted:
            return {}
        history = list((data["records"].get(key) or {}).get("history") or [])
        history.append({"event": "credential_block", "at": now, "error": error})
        record = {
            "content_date": content_date, "content_id": "credential_block",
            "platform": platform, "slot": slot, "day_number": 0, "asset": "credential_block",
            "status": "FAILED", "attempt_count": 0, "updated_at": now, "last_attempt_at": now,
            "next_retry_at": now, "error": error, "remote_id": "", "url": "",
            "credential_block": True, "published": False, "history": history[-20:],
        }
        data["records"][key] = record
        _save(data)
        return record


def _clear_threads_credential_blocks(data: dict, content_date: str) -> None:
    day = str(content_date or "")[:10]
    drop = [
        key for key, row in data["records"].items()
        if str(row.get("platform") or "").lower() == "threads"
        and str(row.get("content_date") or "")[:10] == day
        and (row.get("credential_block") or str(row.get("asset") or "") == "credential_block")
    ]
    for key in drop:
        data["records"].pop(key, None)


def _recoverable_instagram_account_mismatch(old: dict, platform: str) -> bool:
    """Allow one safe recovery after the configured IG ID was corrected.

    Older failed records may have exhausted their retry budget while the
    publisher was accidentally calling Meta with the Facebook Page ID. Only
    reopen that narrow case when the current job has a distinct Instagram
    professional-account ID, the previous error explicitly names the Page ID,
    and no remote post ID/URL exists (so there is no possible duplicate).
    """
    if str(platform or "").lower() not in ("instagram", "instagram_story"):
        return False
    page_id = str(os.getenv("FACEBOOK_PAGE_ID", "")).strip()
    ig_id = str(os.getenv("INSTAGRAM_ACCOUNT_ID", "")).strip()
    error = str(old.get("error") or "").lower()
    if not page_id or not ig_id or ig_id == page_id:
        return False
    if old.get("remote_id") or old.get("url"):
        return False
    return (
        "unsupported post request" in error
        and "object with id" in error
        and page_id.lower() in error
    )


def begin_attempt(content: dict, platform: str, slot: str, day_number: int) -> dict:
    """Return an attempt ticket, or a skip decision that prevents duplicate posts."""
    with _LOCK:
        data = _load()
        key, identity = _identity(content, platform, slot, day_number)
        old = data["records"].get(key, {})
        status = old.get("status")
        now = _now()
        if status in ("PUBLISHED_UNVERIFIED", "UNCERTAIN") or (status == "FAILED" and (old.get("remote_id") or old.get("url"))):
            from content_generator.publisher.platform_verification import verify_remote_post
            verification = verify_remote_post(platform, old)
            old["verification_method"] = verification.get("method", "")
            old["verification_detail"] = verification.get("detail", "")
            old["last_verification_at"] = _iso(now)
            if verification.get("state") == "found":
                old.update({"status": "VERIFIED_LIVE", "verified_at": _iso(now), "error": "", "next_retry_at": None, "updated_at": _iso(now)})
                data["records"][key] = old
                _save(data)
                return {"allowed": False, "reason": "already_published", "record": old, "key": key}
            if verification.get("state") == "exists_not_public":
                old.update({"status": "PUBLISHED_UNVERIFIED", "error": verification.get("detail", "remote object exists but is not public"), "next_retry_at": None, "updated_at": _iso(now)})
                data["records"][key] = old
                _save(data)
                return {"allowed": False, "reason": "remote_object_exists_not_public", "record": old, "key": key}
            if verification.get("state") == "unknown":
                old.update({"status": "PUBLISHED_UNVERIFIED" if status == "PUBLISHED_UNVERIFIED" else "UNCERTAIN", "error": verification.get("detail", "read-back verification unavailable"), "next_retry_at": _iso(now + dt.timedelta(hours=1)) if status == "PUBLISHED_UNVERIFIED" else None, "updated_at": _iso(now)})
                data["records"][key] = old
                _save(data)
                return {"allowed": False, "reason": "readback_unavailable_no_duplicate", "record": old, "key": key}
            if status in ("PUBLISHED_UNVERIFIED", "UNCERTAIN"):
                old.update({"status": "FAILED", "error": verification.get("detail", "remote object not found on read-back"), "next_retry_at": _iso(now + dt.timedelta(minutes=5)), "updated_at": _iso(now)})
                data["records"][key] = old
                _save(data)
                return {"allowed": False, "reason": "remote_confirmed_missing_wait_for_retry", "record": old, "key": key}
        if status == "FAILED" and (old.get("remote_id") or old.get("url")) and verification.get("state") == "missing":
            # The prior remote ID is confirmed absent. Preserve it in history,
            # but clear it before retry so a new response without an ID cannot
            # accidentally verify against the old, missing object.
            old["remote_id"] = ""
            old["url"] = ""
            old["verification_detail"] = "prior remote object confirmed missing; retry uses a fresh remote identity"
            old["updated_at"] = _iso(now)
            data["records"][key] = old
            _save(data)
        if status == "VERIFIED_LIVE":
            return {"allowed": False, "reason": "already_published", "record": old, "key": key}
        if status == "UNCERTAIN":
            return {"allowed": False, "reason": "ambiguous_result_requires_reconciliation", "record": old, "key": key}
        if status == "PUBLISHING":
            try:
                started = dt.datetime.fromisoformat(str(old.get("updated_at", "")).replace("Z", "+00:00"))
                if now - started < dt.timedelta(minutes=_STALE_PUBLISHING_MINUTES):
                    return {"allowed": False, "reason": "attempt_in_progress", "record": old, "key": key}
            except (ValueError, TypeError):
                return {"allowed": False, "reason": "stale_attempt_requires_reconciliation", "record": old, "key": key}
            # A stale in-flight attempt is ambiguous. Do not send it again blindly.
            old["status"] = "UNCERTAIN"
            old["error"] = "stale PUBLISHING record; remote result must be reconciled before retry"
            old["updated_at"] = _iso(now)
            data["records"][key] = old
            _save(data)
            return {"allowed": False, "reason": "stale_attempt_requires_reconciliation", "record": old, "key": key}
        attempts = int(old.get("attempt_count", 0))
        if status == "FAILED":
            account_id_recovery = _recoverable_instagram_account_mismatch(old, platform)
            if attempt_budget_exhausted(old) and not account_id_recovery:
                return {"allowed": False, "reason": "retry_limit_reached", "record": old, "key": key}
            if not _due(old, now):
                return {"allowed": False, "reason": "retry_backoff", "record": old, "key": key}
        prior_snapshot = json.loads(json.dumps(old)) if old else None
        record = {**identity, **old, **identity}
        record.update({
            "status": "PUBLISHING",
            "attempt_count": attempts + 1,
            "updated_at": _iso(now),
            "last_attempt_at": _iso(now),
            "next_retry_at": None,
            "error": "",
        })
        history = list(record.get("history") or [])
        history.append({"event": "attempt_started", "attempt": attempts + 1, "at": _iso(now)})
        record["history"] = history[-100:]
        data["records"][key] = record
        _save(data)
        return {"allowed": True, "key": key, "record": record, "prior": prior_snapshot}


def abandon_attempt(ticket: dict) -> None:
    """Undo begin_attempt when the publisher is deliberately NOT called.

    The dedupe branch of publish_with_ledger used to leave the row in
    PUBLISHING; 30 minutes later it became UNCERTAIN ("stale attempt") and,
    since an UNCERTAIN row with no remote id can never be read back, the
    target was blocked forever even though no platform call was ever made
    (Oct 18 morning backfill, run 39228725174).
    """
    if not ticket or not ticket.get("allowed") or not ticket.get("key"):
        return
    with _LOCK:
        data = _load()
        key = ticket["key"]
        current = data["records"].get(key) or {}
        if current.get("status") != "PUBLISHING":
            return
        prior = ticket.get("prior")
        if prior:
            data["records"][key] = prior
        else:
            data["records"].pop(key, None)
        _save(data)


def finish_attempt(ticket: dict, result: dict) -> dict:
    """Persist a platform result; ambiguous network outcomes are never auto-resubmitted."""
    if not ticket or not ticket.get("allowed"):
        return {}
    with _LOCK:
        data = _load()
        key = ticket["key"]
        record = data["records"].get(key, ticket.get("record", {}))
        result = result if isinstance(result, dict) else {}
        error = str(result.get("error") or result.get("message") or "")
        success = bool(result.get("success"))
        not_attempted = bool(result.get("skipped") or result.get("held") or result.get("attempted") is False)
        gate_hold = _gate_hold_error(error)
        if gate_hold and not success:
            # The platform was never called. Record a due failure so
            # retry-unposted regenerates the piece. A terminal SKIPPED row
            # (Oct 22 threads product_truth) had no next_retry_at and the
            # generate slot never came back.
            status, next_retry = "FAILED", _iso(_now())
        elif not_attempted and not success:
            # A deliberate hold/skip (e.g. no native Threads copy or no native video)
            # is not a failed delivery and must not enter the automatic retry queue.
            status, next_retry = "SKIPPED", None
        elif success:
            status = "VERIFIED_LIVE" if result.get("verified_live") is True else "PUBLISHED_UNVERIFIED"
            next_retry = None
        else:
            text = error.lower()
            ambiguous = any(token in text for token in ("timeout", "timed out", "connection reset", "connection aborted", "remote end closed", "read error")) or any(f"http {code}" in text for code in range(500, 600))
            permanent = any(token in text for token in ("not_configured", "unauthorized", "expired_access_token", "permission", "prepublish_gate", "no_content", "no_images", "no_video"))
            if ambiguous:
                status, next_retry = "UNCERTAIN", None
            elif permanent or int(record.get("attempt_count", 1)) >= _MAX_ATTEMPTS:
                status, next_retry = "FAILED", None
            else:
                status = "FAILED"
                delay = min(60, 5 * (2 ** (int(record.get("attempt_count", 1)) - 1)))
                next_retry = _iso(_now() + dt.timedelta(minutes=delay))
        record.update({
            "status": status,
            "updated_at": _iso(),
            "error": error[:1000],
            "remote_id": str(result.get("media_id") or result.get("post_id") or result.get("video_id") or result.get("id") or ""),
            "url": str(result.get("permalink") or result.get("url") or ""),
            "verification_method": str(result.get("verification_method") or ("adapter_readback" if status == "VERIFIED_LIVE" else "publish_response" if success else "")),
            "verified_at": _iso() if status == "VERIFIED_LIVE" else None,
            "next_retry_at": next_retry,
            "last_result": {"success": success, "error": error[:1000]},
        })
        if success:
            from content_generator.publisher.platform_verification import verify_remote_post
            verification = verify_remote_post(record.get("platform", ""), record)
            record["verification_method"] = verification.get("method", "")
            record["verification_detail"] = verification.get("detail", "")
            record["last_verification_at"] = _iso()
            if verification.get("state") == "found":
                record.update({"status": "VERIFIED_LIVE", "verified_at": _iso(), "next_retry_at": None, "error": ""})
            elif verification.get("state") == "missing":
                record.update({"status": "PUBLISHED_UNVERIFIED", "next_retry_at": _iso(_now() + dt.timedelta(minutes=5)), "error": "POST accepted but read-back did not find it yet; recheck before any retry"})
            elif verification.get("state") == "exists_not_public":
                record.update({"status": "PUBLISHED_UNVERIFIED", "next_retry_at": None, "error": verification.get("detail", "remote object exists but is not public")})
            else:
                record.update({"status": "PUBLISHED_UNVERIFIED", "next_retry_at": _iso(_now() + dt.timedelta(hours=1)), "error": verification.get("detail", "read-back verification unavailable")})
        snap = result.get("posted_snapshot")
        if isinstance(snap, dict) and snap.get("piece") and record.get("status") in POSTED_STATES:
            record["posted_snapshot"] = snap
        record["published"] = record.get("status") == "VERIFIED_LIVE"
        if success and isinstance(result.get("creative"), dict) and result["creative"]:
            # Hook/format/CTA of what went live, so measured results can be
            # tied back to a pattern in tomorrow's prompt.
            record["creative"] = result["creative"]
        history = list(record.get("history") or [])
        history.append({
            "event": "attempt_finished",
            "attempt": int(record.get("attempt_count", 0)),
            "at": _iso(),
            "status": record.get("status", ""),
            "error": str(record.get("error") or "")[:1000],
            "remote_id": str(record.get("remote_id") or ""),
            "url": str(record.get("url") or ""),
            "verification_method": str(record.get("verification_method") or ""),
        })
        from content_generator.core import owner_override
        stamp = owner_override.audit_for_platform(str(record.get("platform") or "").lower(),
                                                  str(record.get("asset") or ""))
        if stamp:
            # One-shot owner override (core/owner_override): auditable reason + approving message.
            record["owner_override"] = stamp
            history[-1].update({"reason": owner_override.REASON, "approved_by": stamp["approved_by"]})
        record["history"] = history[-100:]
        if success and str(record.get("platform") or "").lower() == "threads":
            _clear_threads_credential_blocks(data, record.get("content_date", ""))
        data["records"][key] = record
        _save(data)
        return record


def publish_with_ledger(platform: str, content: dict, slot: str, day_number: int, publish: Callable[[], dict],
                        asset: str = "") -> dict:
    """Run one publisher with durable duplicate prevention and outcome recording.

    Transient keys on `content` (never persisted by callers; popped here):
      _posted_text     the exact text this call will send (e.g. FB mirror message)
      _snapshot_label  the piece that text came from, recorded as posted_snapshot
    Both feed the final truth check (core/publish_truth_gate) before the
    platform call. Keyword arguments are deliberately unchanged so test doubles
    and existing callers keep working.
    """
    if isinstance(content, dict) and (asset or "_posted_text" in content or "_snapshot_label" in content):
        content = dict(content)
    if asset and isinstance(content, dict):
        content["_publish_asset"] = asset
    ticket = begin_attempt(content, platform, slot, day_number)
    if ticket.get("allowed"):
        _kdate = str(ticket.get("key", "")).split("|")[0]
        named = str((content or {}).get("_publish_asset") or asset or "")
        prior = already_posted_today(platform, slot, ticket.get("key", ""), on_date=_kdate or None, asset=named)
        if prior:
            abandon_attempt(ticket)
            ticket = {"allowed": False, "reason": "already_published", "record": prior, "key": ticket.get("key")}
    if not ticket.get("allowed"):
        logger_message = f"[publish-ledger] {platform} not retried: {ticket.get('reason')}"
        import logging
        logging.getLogger(__name__).warning(logger_message)
        return {
            "success": ticket.get("reason") == "already_published", "attempted": False, "skipped": True,
            "error": "" if ticket.get("reason") == "already_published" else ticket.get("reason", "ledger_skip"),
            "ledger_status": (ticket.get("record") or {}).get("status", ""),
            "post_id": (ticket.get("record") or {}).get("remote_id", ""),
            "media_id": (ticket.get("record") or {}).get("remote_id", ""),
            "video_id": (ticket.get("record") or {}).get("remote_id", ""),
            "permalink": (ticket.get("record") or {}).get("url", ""),
            "url": (ticket.get("record") or {}).get("url", ""),
        }
    from content_generator.publisher import publish_claim
    key_parts = str(ticket.get("key", "")).split("|")
    claim_date = key_parts[0] if key_parts and key_parts[0] else str(content.get("date", ""))[:10]
    ok, claim_ref = publish_claim.acquire(claim_date, slot, platform, asset=named)
    if not ok:
        import logging
        logging.getLogger(__name__).warning("[publish-ledger] %s %s not published: %s", platform, slot, claim_ref)
        released = {"success": claim_ref == "already_published_remote", "attempted": False, "skipped": True,
                    "error": "" if claim_ref == "already_published_remote" else claim_ref}
        finish_attempt(ticket, dict(released, success=False))
        return released
    # Final truth check on the exact outbound text and the posted_snapshot piece
    # (nightly review 8 Dec 2026). Hard block; the viral score is not consulted.
    posted_text = content.pop("_posted_text", None) if isinstance(content, dict) else None
    snapshot_label = str((content.pop("_snapshot_label", "") if isinstance(content, dict) else "") or "")
    truth = _posted_truth_check(content, platform, slot, named, posted_text, snapshot_label)
    if not truth.get("allowed"):
        import logging
        logging.getLogger(__name__).warning(
            "[publish-ledger] %s %s blocked before the platform call: posted-text truth %s",
            platform, slot, truth.get("issues"))
        abandon_attempt(ticket)
        publish_claim.release(claim_ref)
        return {"success": False, "attempted": False, "skipped": True, "held": True,
                "error": "prepublish_gate:posted_text_truth_failed",
                "truth_issues": truth.get("issues") or []}
    try:
        result = publish() or {"success": False, "error": "publisher_returned_no_result"}
    except Exception as exc:
        result = {"success": False, "error": f"{type(exc).__name__}: {exc}"}
    if result.get("success") or result.get("uncertain"):
        try:
            from content_generator.core.live_piece_guard import capture_posted_snapshot
            snap = capture_posted_snapshot(content, platform, asset=snapshot_label or named, slot=slot)
            if snap and posted_text is not None and str(posted_text).strip():
                snap = dict(snap, posted_text=str(posted_text))
            if snap:
                result = dict(result)
                result["posted_snapshot"] = snap
        except Exception as exc:
            logging.getLogger(__name__).debug("[publish-ledger] posted snapshot skipped: %s", exc)
    if not result.get("success") and not result.get("uncertain"):
        publish_claim.release(claim_ref)
    if result.get("success") and "creative" not in result:
        try:
            from content_generator.analytics.creative_meta import creative_summary
            # Nightly 9 Dec: the evening FB mirror of reel_1 was attributed to the
            # facebook_post hook. The summary follows the piece the text came from.
            result["creative"] = creative_summary(content, platform, snapshot_label or named)
        except Exception:
            result["creative"] = {}
    saved = finish_attempt(ticket, result)
    result["ledger_status"] = saved.get("status", "")
    result["ledger_attempt_count"] = saved.get("attempt_count", 0)
    if result.get("success"):
        record_publish_outputs(platform, slot, day_number, named, result, str(ticket.get("key", "")))
    return result


def _posted_truth_check(content: dict, platform: str, slot: str, named: str,
                        posted_text: str | None, snapshot_label: str) -> dict:
    try:
        from content_generator.core.publish_truth_gate import check
        return check(content, platform, slot, asset=snapshot_label or named, posted_text=posted_text)
    except Exception as exc:
        return {"allowed": False, "issues": [f"truth_check_error:{type(exc).__name__}"]}


def publish_log_path() -> Path:
    """output/publish_log.json next to the real ledger; a test ledger keeps its own copy."""
    default = Path(os.getenv("LEARNING_DIR", "output/learning")) / "publishing_ledger.json"
    if _PATH.resolve() == default.resolve():
        return Path(os.getenv("PUBLISH_LOG_PATH", os.path.join("output", "publish_log.json")))
    return _PATH.parent / "publish_log.json"


def record_publish_outputs(platform: str, slot: str, day_number: int, asset: str,
                           result: dict, key: str = "") -> None:
    """Every successful publish also lands in publish_log.json and published_posts.json.

    Only the generate-slot dispatcher wrote publish_log.json, and published_posts
    was filled only at the next run's insights reconciliation, so morning/evening
    and retry publishes never refreshed either file on engine-state. Failures
    here never change the publish outcome.
    """
    log = logging.getLogger(__name__)
    path = publish_log_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            entries = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
        except (OSError, ValueError):
            entries = []
        if not isinstance(entries, list):
            entries = []
        content_date = key.split("|")[0] if key else ""
        from content_generator.core import owner_override
        stamp = owner_override.audit_for_platform(platform, asset or "")
        entries.append({**({"reason": owner_override.REASON, "owner_override": stamp} if stamp else {}),
            "date": content_date or _now().date().isoformat(),
            "day_number": day_number,
            "slot": slot,
            "platform": platform,
            "asset": asset or "",
            "source": "publish_with_ledger",
            "published_at": _iso(),
            "results": {platform: {
                "success": True,
                "media_id": str(result.get("media_id") or result.get("post_id")
                                or result.get("video_id") or result.get("id") or ""),
                "url": str(result.get("permalink") or result.get("url") or ""),
                "ledger_status": str(result.get("ledger_status") or ""),
            }},
        })
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(entries[-300:], indent=2, default=str), encoding="utf-8")
        os.replace(tmp, path)
    except Exception as exc:
        log.warning("[publish-ledger] publish_log write skipped: %s", exc)
    try:
        from content_generator.analytics import platform_learning
        if Path(platform_learning.LEDGER_PATH).resolve() == _PATH.resolve():
            platform_learning.reconcile_verified_publications()
    except Exception as exc:
        log.warning("[publish-ledger] published_posts reconciliation skipped: %s", exc)


POSTED_STATES = ("VERIFIED_LIVE", "PUBLISHED_UNVERIFIED", "UNCERTAIN")


def already_posted_today(platform: str, slot: str, exclude_key: str = "", on_date: str | None = None,
                         asset: str = "") -> dict | None:
    """A post for this (date, slot, platform) under ANY content_id blocks a second one.

    The ledger key includes content_id, so a regenerated pack used to look like
    new work. Dedupe here is by date + slot + platform. UNCERTAIN counts as
    posted: a possible duplicate is worse than a late retry.

    A named asset blocks only that asset. A legacy row with no asset is the
    historical single post: it still blocks reel_1 and the feed post, and it
    does not block a second reel or the carousel.
    """
    # Dedupe against the CONTENT date being published, not the wall-clock
    # day: a backfill of 2026-10-18 was matched against 2026-10-19's live
    # morning posts and silently "skipped as already published".
    try:
        records = records_for_today() if not on_date or on_date == _today_iso() else records_for_content_date(on_date)
        for record in records:
            if record.get("ledger_key") == exclude_key:
                continue
            if (str(record.get("platform", "")).lower() != platform.lower()
                    or record.get("slot") != slot
                    or record.get("status") not in POSTED_STATES):
                continue
            named = str(asset or "").strip()
            recorded = str(record.get("asset") or "").strip()
            if named:
                if recorded and recorded != named:
                    continue
                if not recorded and named not in ("reel_1", "instagram_post"):
                    continue
            return record
    except Exception:
        return None
    return None


def records_for_content_date(date_iso: str) -> list[dict]:
    with _LOCK:
        data = _load()
        return [dict(r, ledger_key=k) for k, r in data["records"].items() if str(r.get("content_date", "")).startswith(str(date_iso)[:10])]


def is_asset_verified_live(date: str, label: str) -> bool:
    """True if this content-pack label already went live for the given date."""
    if not date or not label:
        return False
    try:
        from content_generator.core.live_piece_guard import label_for_record, POSTED_STATES as _states
    except Exception:
        label_for_record = None  # type: ignore[assignment]
        _states = POSTED_STATES
    for row in records_for_content_date(date):
        if not isinstance(row, dict):
            continue
        if str(row.get("status") or "") not in _states:
            continue
        if str(row.get("asset") or "").strip() == label:
            return True
        if label_for_record and label_for_record(row) == label:
            return True
    return False


def records_for_today() -> list[dict]:
    from content_generator.core.ist_dates import today_ist
    with _LOCK:
        data = _load()
        today = today_ist().isoformat()
        return [dict(r, ledger_key=k) for k, r in data["records"].items() if str(r.get("content_date", "")).startswith(today)]


def due_retry_slots() -> list[str]:
    """Slots with due, retryable failures; uncertain outcomes are deliberately excluded."""
    return sorted({item["slot"] for item in due_retry_groups() if item["content_date"] == _today_iso()})


def _today_iso() -> str:
    from content_generator.core.ist_dates import today_ist
    return today_ist().isoformat()


def _retry_window_dates() -> set[str]:
    """Today and yesterday only. Older failures are not retried automatically."""
    from content_generator.core.ist_dates import today_ist
    today = today_ist()
    return {today.isoformat(), (today - dt.timedelta(days=1)).isoformat()}


def due_retry_groups() -> list[dict]:
    """Due retries for today and yesterday, keyed by content day and slot.

    A 22:00 IST evening that starts after midnight records yesterday's content
    date. Limiting recovery to today made that failure invisible.
    """
    now = _now()
    window = _retry_window_dates()
    due = []
    seen = set()
    with _LOCK:
        data = _load()
        records = [
            dict(record, ledger_key=key)
            for key, record in data["records"].items()
            if str(record.get("content_date", ""))[:10] in window
        ]
    for record in records:
        slot = str(record.get("slot") or "")
        content_date = str(record.get("content_date") or "")[:10]
        if not slot or not content_date:
            continue
        failed = (
            record.get("status") == "FAILED"
            and not attempt_budget_exhausted(record)
            and _due(record, now)
        )
        unverified = record.get("status") == "PUBLISHED_UNVERIFIED" and _due(record, now)
        if not (failed or unverified):
            continue
        key = (content_date, slot)
        if key in seen:
            continue
        seen.add(key)
        due.append({"content_date": content_date, "slot": slot})
    return sorted(due, key=lambda item: (item["content_date"], item["slot"]))
