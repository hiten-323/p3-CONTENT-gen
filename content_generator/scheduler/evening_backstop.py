"""Evening-slot backstop decision (nightly 17 Dec 2026).

On 17 Dec no daily.yml run came from the '23 16 * * *' (21:53 IST) evening cron,
and on 16 Dec it arrived about 6.75 h late, so reel_1, evening_yt_short and the
evening Facebook reel never ran. retry-unposted asks this module, after
22:05 IST, whether an evening run has started today; if none has, it dispatches
daily.yml with slot=evening.

CLI (used by the retry-unposted workflow step, which holds GH_TOKEN):
    python -m content_generator.scheduler.evening_backstop --check
prints EVENING_BACKSTOP:dispatch or EVENING_BACKSTOP:skip:<reason>.
It never publishes by itself and never changes a gate.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import os
import sys
import urllib.request

log = logging.getLogger(__name__)

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
EVENING_CRON = "23 16 * * *"
BACKSTOP_AFTER_IST = (22, 5)
BACKSTOP_UNTIL_IST_HOUR = 24  # same IST day only; after midnight the carry-over handles it


def _parse(ts) -> dt.datetime | None:
    try:
        t = dt.datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)


def evening_run_started(runs: list[dict], day_ist: dt.date) -> bool:
    """True when a daily.yml evening run for this IST day exists (any status).

    A run counts when it was created on `day_ist` (IST) at/after 21:53 IST, or
    when it was dispatched with slot=evening. Run titles of a dispatch include
    the inputs only when the workflow sets run-name, so the time rule is the
    main signal: the generate/morning crons start in the morning.
    """
    for run in runs or []:
        created = _parse(run.get("created_at") or run.get("createdAt") or run.get("run_started_at"))
        if created is None:
            continue
        local = created.astimezone(IST)
        if local.date() != day_ist:
            continue
        title = str(run.get("display_title") or run.get("displayTitle") or "").lower()
        if "evening" in title and str(run.get("event") or "") == "workflow_dispatch":
            return True
        if (local.hour, local.minute) >= (21, 53):
            return True
    return False


def decide(now_ist: dt.datetime, runs: list[dict], evening_targets_pending: bool = True) -> str:
    """'dispatch' or 'skip:<reason>'."""
    if (now_ist.hour, now_ist.minute) < BACKSTOP_AFTER_IST:
        return "skip:before_2205_ist"
    if not evening_targets_pending:
        return "skip:evening_targets_done"
    if evening_run_started(runs, now_ist.date()):
        return "skip:evening_run_started"
    active = [r for r in runs or [] if str(r.get("status") or "") in ("queued", "in_progress", "waiting", "pending")]
    if active:
        return "skip:daily_run_active"
    return "dispatch"


def list_daily_runs(repo: str, token: str) -> list[dict]:
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/actions/workflows/daily.yml/runs?per_page=30",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                 "User-Agent": "PurityBeans/1.0"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return list(json.loads(r.read()).get("workflow_runs") or [])


def dispatch_evening(repo: str, token: str) -> bool:
    body = json.dumps({"ref": "main", "inputs": {"slot": "evening", "force_run": "false"}}).encode()
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/actions/workflows/daily.yml/dispatches",
        data=body, method="POST",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                 "Content-Type": "application/json", "User-Agent": "PurityBeans/1.0"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.status in (200, 201, 204)


def _evening_pending() -> bool:
    try:
        from content_generator.scheduler import retry_unposted as ru
        date = dt.datetime.now(IST).date().isoformat()
        records = ru.records_for_date(date)
        missing = ru.unposted_targets(records, 23)
        return any(t in missing for t in ("reel_1", "evening_fb", "evening_youtube"))
    except Exception as exc:
        log.warning("evening pending probe failed (%s); assuming pending", exc)
        return True


def check(now_ist: dt.datetime | None = None) -> str:
    now_ist = now_ist or dt.datetime.now(IST)
    if (now_ist.hour, now_ist.minute) < BACKSTOP_AFTER_IST:
        return "skip:before_2205_ist"
    repo = os.getenv("GITHUB_REPOSITORY", "").strip()
    token = (os.getenv("GH_TOKEN") or os.getenv("GITHUB_TOKEN") or "").strip()
    if not repo or not token:
        return "skip:no_actions_token"
    try:
        runs = list_daily_runs(repo, token)
    except Exception as exc:
        return f"skip:cannot_list_runs:{type(exc).__name__}"
    return decide(now_ist, runs, _evening_pending())


def maybe_dispatch(now_ist: dt.datetime | None = None) -> str:
    """Called from retry_unposted.main. Dispatches slot=evening only when due."""
    verdict = check(now_ist)
    if verdict != "dispatch":
        return verdict
    repo = os.getenv("GITHUB_REPOSITORY", "").strip()
    token = (os.getenv("GH_TOKEN") or os.getenv("GITHUB_TOKEN") or "").strip()
    try:
        ok = dispatch_evening(repo, token)
    except Exception as exc:
        return f"dispatch_failed:{type(exc).__name__}"
    return "dispatched" if ok else "dispatch_failed"


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if "--check" in argv:
        print("EVENING_BACKSTOP:" + check())
        return 0
    print("EVENING_BACKSTOP:" + maybe_dispatch())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
