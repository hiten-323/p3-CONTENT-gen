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
from datetime import date
from pathlib import Path

from .core import ShadowEngine
from .ideas import fallback_idea
from .media import resolve_media_url
from .publishers import AUTH_HELD, Publisher
from .report import build_daily_report
from .weekly import build_week_packs, plan_week, weekly_report


def _pause_config() -> dict:
    path = Path("config/publishing_pause.json")
    if not path.exists():
        return {"paused": True}  # fail closed if kill-switch config missing
    try:
        return json.loads(path.read_text())
    except Exception:
        return {"paused": True}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="engine_v2")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("daily"); d.add_argument("--date", required=True)
    d.add_argument("--live", action="store_true")
    d.add_argument("--media-url", default="")
    d.add_argument("--media-sha", default="",
                   help="commit SHA pinning approved media JPEGs")
    w = sub.add_parser("weekly"); w.add_argument("--start", required=True)
    args = ap.parse_args(argv)
    pause, env = _pause_config(), dict(os.environ)

    if args.cmd == "weekly":
        start = date.fromisoformat(args.start)
        for plan in plan_week(start):
            print(plan.day, plan.pillar,
                  plan.idea.hook if plan.idea else "HELD:no_safe_idea")
        packs = build_week_packs(start, pause_config=pause, env=env)
        print(weekly_report(packs))
        return 0

    day = date.fromisoformat(args.date)
    idea = fallback_idea(day)
    if idea is None:
        print(f"{day} held: no_safe_idea"); return 2
    engine = ShadowEngine()
    health = {p: "auth_held" for p in AUTH_HELD}
    pack = engine.build_pack(day, idea, pause_config=pause, env=env,
                             platform_health=health)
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
    print(build_daily_report(pack))
    return 0


if __name__ == "__main__":
    sys.exit(main())
