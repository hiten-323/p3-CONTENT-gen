"""Unified engine CLI: one entrypoint for daily/weekly, dry-run default.

  python -m engine_v2.cli weekly --start 2026-12-22          # dry-run plan
  python -m engine_v2.cli daily  --date 2026-12-22           # dry-run pack
  python -m engine_v2.cli daily  --date 2026-12-22 --live    # publish due

Live mode still honours kill switch, auth holds and missing-env holds.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .core import Idea, ShadowEngine
from .http_checker import as_check_result, check_link
from .ideas import fallback_idea
from .media import resolve_media_url
from .persistence import StateCorrupt, StateStore
from .publishers import AUTH_HELD, Publisher
from .report import build_daily_report
from .research import build_research_brief
from .state import State
from .verify import verify_link
from .video import build_reel_plan, render_reel
from .weekly import build_week_packs, plan_week, weekly_report


def _pause_config() -> dict:
    path = Path("config/publishing_pause.json")
    if not path.exists():
        return {"paused": True}  # fail closed if kill-switch config missing
    try:
        return json.loads(path.read_text())
    except Exception:
        return {"paused": True}


def _select_idea(day: date, history: list[str]) -> tuple[Idea | None, str]:
    """Use verified, non-duplicate research seeds first, then fallback bank."""
    brief = build_research_brief(day, history_hooks=history)
    if brief["ideas"]:
        return brief["ideas"][0], "research_seeds"
    return fallback_idea(day, history), "fallback_bank"


def _verify_live_piece(piece, checker=None) -> None:
    """Verify published URL without failing live posts behind platform 403/429 walls."""
    if piece.state is not State.PUBLISHED or not piece.url:
        return
    check = (checker or check_link)(piece.platform, piece.url)
    if check.status == "unreachable":
        piece.reason = f"published_unverified:{check.detail}"
        return
    verify_link(piece, piece.url, lambda _u: as_check_result(check))


def _restore_existing_live(pack, existing: dict) -> bool:
    """Keep previously published/verified pieces intact so live reruns stay idempotent per platform."""
    prev_pieces = existing.get("pieces") if isinstance(existing, dict) else None
    if not isinstance(prev_pieces, dict):
        return False
    all_done = True
    for name, piece in pack.pieces.items():
        prev = prev_pieces.get(name) or {}
        prev_state = prev.get("state")
        if prev_state in ("published", "link_verified"):
            piece.state = State(prev_state)
            piece.reason = str(prev.get("reason") or "")
            piece.url = str(prev.get("url") or "")
            piece.web_verified = bool(prev.get("web_verified"))
            piece.app_link_ok = prev.get("app_link_ok")
            if isinstance(prev.get("history"), list):
                piece.history = list(prev["history"])
        elif name not in AUTH_HELD and piece.state is State.SCHEDULED:
            all_done = False
    return all_done


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="engine_v2")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("daily"); d.add_argument("--date", required=True)
    d.add_argument("--live", action="store_true")
    d.add_argument("--media-url", default="")
    d.add_argument("--media-sha", default="",
                   help="commit SHA pinning approved media JPEGs")
    d.add_argument("--state-dir", default="engine_v2/state",
                   help="repo-committed state directory")
    w = sub.add_parser("weekly"); w.add_argument("--start", required=True)
    r = sub.add_parser("research"); r.add_argument("--start", required=True)
    v = sub.add_parser("video"); v.add_argument("--date", required=True)
    v.add_argument("--render", action="store_true",
                   help="actually render with ffmpeg (default dry-run plan)")
    v.add_argument("--out", default="output/reel.mp4")
    args = ap.parse_args(argv)
    pause, env = _pause_config(), dict(os.environ)

    if args.cmd == "research":
        start = date.fromisoformat(args.start)
        brief = build_research_brief(start)
        for idea in brief["ideas"]:
            prov = brief["provenance"][idea.idea_id]
            print(idea.idea_id, "|", idea.hook, "| source:", prov["source"],
                  "| observed:", prov["observed_at"])
        for rej in brief["rejected"]:
            print("rejected |", rej.topic, "|", rej.reason)
        if not brief["ideas"]:
            print("no research ideas; fallback bank fills the week")
        return 0

    if args.cmd == "video":
        day = date.fromisoformat(args.date)
        idea = fallback_idea(day)
        plan = build_reel_plan(day, idea) if idea else None
        result = render_reel(plan, Path(args.out), dry_run=not args.render)
        print(result["state"], result["reason"] if "reason" in result
              else result.get("path", ""))
        return 0

    if args.cmd == "weekly":
        start = date.fromisoformat(args.start)
        brief = build_research_brief(start)
        for plan in plan_week(start, ideas=brief["ideas"]):
            print(plan.day, plan.pillar,
                  plan.idea.hook if plan.idea else "HELD:no_safe_idea")
        packs = build_week_packs(start, ideas=brief["ideas"],
                                 pause_config=pause, env=env)
        print(weekly_report(packs))
        return 0

    day = date.fromisoformat(args.date)
    store = StateStore(args.state_dir)
    try:
        state = store.load()
    except StateCorrupt as exc:
        print(f"{day} failed: state_corrupt:{exc}"); return 2
    existing = state["days"].get(day.isoformat())
    existing_live = bool(
        existing and any(p.get("state") in ("published", "link_verified")
                         for p in existing.get("pieces", {}).values())
    )
    history = [h["hook"] for h in state["history"]
               if day - timedelta(days=30) <= date.fromisoformat(h["day"]) < day]
    if existing_live:
        raw_idea = existing.get("idea") or {}
        idea = Idea(idea_id=str(raw_idea.get("idea_id") or f"existing-{day.isoformat()}"),
                    hook=str(raw_idea.get("hook") or ""),
                    body=str(raw_idea.get("body") or ""))
        idea_source = str(existing.get("idea_source") or "existing_record")
    else:
        idea, idea_source = _select_idea(day, history)
    if idea is None or not idea.hook:
        print(f"{day} held: no_safe_idea"); return 2
    engine = ShadowEngine(history=[(date.fromisoformat(h["day"]), h["hook"])
                                   for h in state["history"]])
    health = {p: "auth_held" for p in AUTH_HELD}
    pack = engine.build_pack(day, idea, pause_config=pause, env=env,
                             platform_health=health)
    if existing_live and not args.live:
        print(f"{day} existing published record; not republishing")
        for platform, piece in existing["pieces"].items():
            print(platform, "|", piece.get("state"), "|",
                  piece.get("reason", ""), "|", piece.get("url", ""))
        return 0
    if existing_live:
        _restore_existing_live(pack, existing)
    # Approved-media wiring: explicit --media-url wins; otherwise select
    # deterministically from config/media.json, pinned to --media-sha or
    # GITHUB_SHA, HEAD-checked. No valid media -> IG/FB hold, never fake.
    media_url = args.media_url or resolve_media_url(
        day, args.media_sha or env.get("GITHUB_SHA", ""),
        check=bool(args.live))
    publisher = Publisher(env=env)
    for piece in pack.pieces.values():
        publisher.publish(piece, mode="live" if args.live else "dry_run",
                          media_url=media_url)
        if args.live:
            _verify_live_piece(piece)
    report = build_daily_report(pack)
    print(report)
    ist = timezone(timedelta(hours=5, minutes=30))
    record = {
        "day": day.isoformat(),
        "idea": {"idea_id": idea.idea_id, "hook": idea.hook, "body": idea.body},
        "idea_source": idea_source,
        "mode": "live" if args.live else "dry_run",
        "pack_hold": pack.pack_hold,
        "media_url": media_url,
        "recorded_at": datetime.now(ist).isoformat(),
        "pieces": {name: {"state": piece.state.value, "reason": piece.reason,
                          "text": piece.text,
                          "idempotency_key": piece.idempotency_key,
                          "url": piece.url, "web_verified": piece.web_verified,
                          "app_link_ok": piece.app_link_ok,
                          "history": piece.history}
                   for name, piece in pack.pieces.items()},
        "report": f"reports/{day.isoformat()}.md",
    }
    state["days"][day.isoformat()] = record
    if not pack.pack_hold:
        state["history"] = [h for h in state["history"]
                            if h["day"] != day.isoformat()]
        state["history"].append({"day": day.isoformat(), "hook": idea.hook,
                                 "idea_id": idea.idea_id})
        state["history"].sort(key=lambda h: h["day"])
    store.save(state)
    store.write_report(day.isoformat(), report + "\n")
    if args.live and any(p.state is State.FAILED for p in pack.pieces.values()):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
