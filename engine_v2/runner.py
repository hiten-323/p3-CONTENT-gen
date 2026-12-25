"""Daily shadow runner. Builds/validates/compares; cannot publish.

Exit codes: 0 = shadow day recorded (holds included); 2 = fail-closed
(corrupt state, no safe idea, unreadable pause config). Never retries,
never calls old publish paths, holds no publishing credentials.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from . import http_checker, ideas, old_records
from .adapters import PLATFORMS
from .core import Idea, ShadowEngine
from .persistence import StateCorrupt, StateStore
from .report import build_daily_report, compare_shadow

IST = timezone(timedelta(hours=5, minutes=30))
# Threads/YouTube auth-held by owner choice until cutover decision.
PLATFORM_HEALTH = {"threads": "auth_held", "youtube_shorts": "auth_held"}


def _piece_record(piece) -> dict:
    return {"state": piece.state.value, "reason": piece.reason,
            "text": piece.text, "idempotency_key": piece.idempotency_key,
            "url": piece.url, "web_verified": piece.web_verified,
            "app_link_ok": piece.app_link_ok, "history": piece.history}


def run_shadow(day: date, *, repo_root: Path, state_dir: Path,
               old_pack_path: Path | None = None,
               caller_idea: Idea | None = None,
               check_links: bool = True, opener=None,
               env: dict | None = None) -> dict:
    store = StateStore(state_dir)
    state = store.load()                      # StateCorrupt -> fail closed
    iso = day.isoformat()
    if iso in state["days"]:                  # idempotent rerun
        record = state["days"][iso]
        record = {**record, "rerun": "existing_record_returned"}
        return record

    pause_path = repo_root / "config" / "publishing_pause.json"
    pause_config = None
    if pause_path.is_file():
        try:
            pause_config = json.loads(pause_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise StateCorrupt(f"pause config unreadable, failing closed: {exc}")

    pack_data, source_note = old_records.load_old_pack(repo_root, day, old_pack_path)
    old = old_records.extract_records(pack_data)
    history = [(date.fromisoformat(h["day"]), h["hook"])
               for h in state["history"]]
    recent_hooks = [hook for d, hook in history
                    if day - timedelta(days=30) <= d < day]

    idea, idea_source = caller_idea, "caller_supplied"
    if idea is None:
        idea = old_records.extract_idea(pack_data, day)
        idea_source = "old_engine_pack"
    if idea is None:
        idea = ideas.fallback_idea(day, recent_hooks)
        idea_source = "fallback_bank"
    if idea is None:
        raise StateCorrupt("no safe fallback idea (all deduped); failing closed")

    engine = ShadowEngine(history=history)
    pack = engine.build_pack(day, idea, pause_config=pause_config,
                             env=env if env is not None else dict(os.environ),
                             platform_health=PLATFORM_HEALTH)
    engine.publish_pack(pack)                 # shadow holds, never publishes

    link_checks: dict[str, dict] = {}
    for platform in PLATFORMS:
        url = old.get(platform, {}).get("url", "")
        if not url:
            continue
        if check_links:
            result = http_checker.check_link(platform, url, opener=opener)
            link_checks[platform] = {
                "url": url, "status": result.status,
                "final_url": result.final_url,
                "http_status": result.http_status,
                "detail": result.detail, "app_link": result.app_link}
        else:
            link_checks[platform] = {
                "url": url, "status": "not_checked",
                "app_link": "app_link_unverified"}

    comparison = compare_shadow(old, pack)
    for platform, row in comparison["platforms"].items():
        row["old_reason"] = old.get(platform, {}).get("reason", "")
        row["old_url"] = old.get(platform, {}).get("url", "")

    record = {
        "day": iso,
        "idea": {"idea_id": idea.idea_id, "hook": idea.hook, "body": idea.body},
        "idea_source": idea_source,
        "old_pack_source": source_note,
        "pack_hold": pack.pack_hold,
        "pieces": {p: _piece_record(pack.pieces[p]) for p in PLATFORMS},
        "old_records": old,
        "comparison": comparison,
        "link_checks": link_checks,
        "shadow_day_counts": True,
    }
    report = _render_report(record, pack)
    record["report"] = f"reports/{iso}.md"
    state["days"][iso] = record
    if not pack.pack_hold:
        state["history"] = [h for h in state["history"] if h["day"] != iso]
        state["history"].append(
            {"day": iso, "hook": idea.hook, "idea_id": idea.idea_id})
        state["history"].sort(key=lambda h: h["day"])
    store.save(state)
    store.write_report(iso, report)
    return record


def _render_report(record: dict, pack) -> str:
    lines = [f"# Engine v2 shadow report - {record['day']}", "",
             f"Idea source: {record['idea_source']} "
             f"({record['old_pack_source']})", "",
             "```", build_daily_report(pack), "```", "",
             "## Shadow vs old"]
    comp = record["comparison"]
    lines.append(f"Agreement: {comp['agree']}/{comp['total']} platforms")
    for platform in PLATFORMS:
        row = comp["platforms"][platform]
        mark = "agree" if row["agree"] else "DISAGREE"
        lines.append(f"- {platform}: old={row['old']} shadow={row['shadow']} "
                     f"({mark}; shadow_reason={row['shadow_reason'] or '-'}; "
                     f"old_reason={row['old_reason'] or '-'})")
    lines += ["", "## Link checks (old-engine URLs)"]
    if record["link_checks"]:
        for platform, check in sorted(record["link_checks"].items()):
            lines.append(f"- {platform}: {check['status']} {check['url']} "
                         f"(app link: {check['app_link']}; "
                         "HTTP cannot prove in-app deep links)")
    else:
        lines.append("- No old-engine URLs recorded today; nothing checked, "
                     "nothing called verified.")
    lines += ["", "Shadow mode: nothing was published by engine_v2."]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="engine_v2 daily shadow run")
    parser.add_argument("--date", help="YYYY-MM-DD (default: today IST)")
    parser.add_argument("--repo-root", default=".")
    parser.add_argument("--state-dir", default="engine_v2/state")
    parser.add_argument("--old-pack", default=None)
    parser.add_argument("--hook", default=None, help="caller-supplied hook")
    parser.add_argument("--body", default=None, help="caller-supplied body")
    parser.add_argument("--no-link-check", action="store_true")
    args = parser.parse_args(argv)
    day = (date.fromisoformat(args.date) if args.date
           else datetime.now(IST).date())
    caller = None
    if args.hook:
        caller = Idea(idea_id=f"caller-{day.isoformat()}", hook=args.hook,
                      body=args.body or args.hook)
    try:
        record = run_shadow(
            day, repo_root=Path(args.repo_root), state_dir=Path(args.state_dir),
            old_pack_path=Path(args.old_pack) if args.old_pack else None,
            caller_idea=caller, check_links=not args.no_link_check)
    except StateCorrupt as exc:
        print(f"engine_v2 shadow FAIL-CLOSED: {exc}", file=sys.stderr)
        return 2
    print(f"engine_v2 shadow {record['day']}: idea_source="
          f"{record['idea_source']} agreement="
          f"{record['comparison']['agree']}/{record['comparison']['total']} "
          f"report={record['report']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
