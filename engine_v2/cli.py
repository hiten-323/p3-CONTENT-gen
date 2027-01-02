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

from .adapters import PLATFORMS
from .core import DEDUP_SIMILARITY, Idea, ShadowEngine, hook_similarity
from .honest_review import honest_review_idea
from .http_checker import as_check_result, check_link
from .ideas import all_fallback_ideas, fallback_idea
from .learning import (
    choose_platform_variant,
    classify_pattern,
    collect_live_metrics,
    ensure_learning_state,
    format_learning_summary,
    rebuild_platform_profiles,
    select_next_idea,
)
from .media import resolve_media_url
from .persistence import StateCorrupt, StateStore, live_state_problem
from .publishers import AUTH_HELD, Publisher, active_auth_held
from .report import build_daily_report
from .research import build_research_brief
from .state import State
from .verify import verify_link
from .video import build_reel_plan, render_reel
from .weekly import (build_week_packs, effective_metrics_status, plan_week,
                     weekly_report)


def _pause_config() -> dict:
    path = Path("config/publishing_pause.json")
    if not path.exists():
        return {"paused": True}  # fail closed if kill-switch config missing
    try:
        return json.loads(path.read_text())
    except Exception:
        return {"paused": True}


def _select_idea(day: date, history: list[str],
                 learning_state: dict | None = None) -> tuple[Idea | None, str, dict]:
    """Wednesday: weekly honest-review format. Other days unchanged:
    verified, non-duplicate research seeds first, then fallback bank."""
    honest = honest_review_idea(day)
    if honest is not None and not any(
            hook_similarity(honest.hook, past) >= DEDUP_SIMILARITY
            for past in history):
        return honest, "honest_review_weekly", {
            "selected_pattern": "honest_review", "steered": False}
    brief = build_research_brief(day, history_hooks=history)
    if brief["ideas"]:
        chosen, meta = select_next_idea(day, brief["ideas"], history, learning_state)
        if chosen is not None:
            return chosen, "research_seeds", meta
    chosen, meta = select_next_idea(day, all_fallback_ideas(day), history, learning_state)
    return chosen, "fallback_bank", meta


def _verify_live_piece(piece, checker=None) -> None:
    """Verify published URL without failing live posts behind platform 403/429 walls."""
    if piece.state is not State.PUBLISHED or not piece.url:
        return
    check = (checker or check_link)(piece.platform, piece.url)
    if check.status == "unreachable":
        piece.reason = f"published_unverified:{check.detail}"
        return
    verify_link(piece, piece.url, lambda _u: as_check_result(check))


def _restore_existing_live(pack, existing: dict, *,
                           auth_held: tuple[str, ...] = AUTH_HELD) -> bool:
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
        elif name not in auth_held and piece.state is State.SCHEDULED:
            all_done = False
    return all_done


def _ambiguous_intent_platforms(existing: dict | None) -> set[str]:
    """Platforms claimed by a previous live run with no recorded outcome.

    The intent claim is persisted BEFORE publishing. If a run dies after
    the platform accepted the post but before the outcome was recorded,
    the piece is still 'scheduled' with intent status 'claimed': the post
    may already be live, so a rerun must hold that platform for a manual
    check instead of posting a duplicate. A recorded 'failed' outcome is
    not ambiguous and may retry, as before.
    """
    if not isinstance(existing, dict):
        return set()
    intent = existing.get("intent")
    pieces = existing.get("pieces")
    if not isinstance(intent, dict) or not isinstance(pieces, dict):
        return set()
    out = set()
    for platform, claim in intent.items():
        if not isinstance(claim, dict) or claim.get("status") != "claimed":
            continue
        piece = pieces.get(platform) or {}
        piece_state = str(piece.get("state") or "")
        if piece_state in ("generated", "safety_checked", "scheduled"):
            out.add(platform)
        elif piece_state == "held" and str(
                piece.get("reason") or "").startswith("intent_ambiguous"):
            out.add(platform)
    return out


def _piece_dict(piece, variant: str = "") -> dict:
    return {"state": piece.state.value, "reason": piece.reason,
            "text": piece.text, "variant": variant,
            "idempotency_key": piece.idempotency_key,
            "url": piece.url, "web_verified": piece.web_verified,
            "app_link_ok": piece.app_link_ok, "history": piece.history}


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
    l = sub.add_parser("learn"); l.add_argument("--date", default="")
    l.add_argument("--state-dir", default="engine_v2/state")
    l.add_argument("--collect", action="store_true",
                   help="fetch live platform metrics before summarizing")
    db = sub.add_parser("dashboard"); db.add_argument("--date", default="")
    db.add_argument("--state-dir", default="engine_v2/state")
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

    if args.cmd == "learn":
        store = StateStore(args.state_dir)
        try:
            state = store.load()
        except StateCorrupt as exc:
            print(f"learn failed: state_corrupt:{exc}"); return 2
        as_of = date.fromisoformat(args.date) if args.date else None
        if args.collect:
            collect_live_metrics(state, env=env, as_of=as_of)
            store.save(state)
        else:
            ensure_learning_state(state)
            rebuild_platform_profiles(state)
        print("\n".join(format_learning_summary(state)))
        return 0

    if args.cmd == "dashboard":
        store = StateStore(args.state_dir)
        try:
            state = store.load()
        except StateCorrupt as exc:
            print(f"dashboard failed: state_corrupt:{exc}"); return 2
        as_of = date.fromisoformat(args.date) if args.date else datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
        ensure_learning_state(state)
        rebuild_platform_profiles(state)
        lines = [f"Pure Pantry dashboard - {as_of.isoformat()}"]
        rec = (state.get("days") or {}).get(as_of.isoformat()) or {}
        pieces = rec.get("pieces") or {}
        counts = {}
        for piece in pieces.values():
            st = str((piece or {}).get("state") or "missing")
            counts[st] = counts.get(st, 0) + 1
        lines.append("Posts: " + (", ".join(f"{k}={counts[k]}" for k in sorted(counts)) or "no_record"))
        for plat in PLATFORMS:
            piece = pieces.get(plat) or {}
            st = str(piece.get("state") or "missing")
            url = str(piece.get("url") or "")
            reason = str(piece.get("reason") or "")
            sample = ((state.get("learning") or {}).get("samples") or {}).get(f"{as_of.isoformat()}|{plat}") or {}
            if st not in ("published", "link_verified"):
                m = "n/a"
            elif not sample:
                m = "pending_metrics"  # live post not yet registered for metrics
            else:
                m = effective_metrics_status(sample)
            lines.append(f"- {plat}: {st} metrics={m} reach={int(sample.get('reach') or 0)} likes={int(sample.get('likes') or 0)} comments={int(sample.get('comments') or 0)} saves={int(sample.get('saves') or 0)} shares={int(sample.get('shares') or 0)} url={url or '-'}{' reason='+reason if reason else ''}")
        lines.extend(format_learning_summary(state))
        print("\n".join(lines))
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
    if args.live:
        problem = live_state_problem(
            state, day,
            allow_fresh=env.get("ENGINE_ALLOW_FRESH_STATE") == "1")
        if problem:
            print(f"{day} held: fail_closed:{problem}")
            return 2
    ensure_learning_state(state)
    if args.live:
        try:
            collect_live_metrics(state, env=env, as_of=day)
        except Exception:
            pass  # never block daily publish on metrics collection
    else:
        rebuild_platform_profiles(state)
    existing = state["days"].get(day.isoformat())
    existing_live = bool(
        existing and any(p.get("state") in ("published", "link_verified")
                         for p in existing.get("pieces", {}).values())
    )
    history = [h["hook"] for h in state["history"]
               if day - timedelta(days=30) <= date.fromisoformat(h["day"]) < day]
    ambiguous = _ambiguous_intent_platforms(existing) if args.live else set()
    if existing_live or ambiguous:
        raw_idea = existing.get("idea") or {}
        idea = Idea(idea_id=str(raw_idea.get("idea_id") or f"existing-{day.isoformat()}"),
                    hook=str(raw_idea.get("hook") or ""),
                    body=str(raw_idea.get("body") or ""))
        idea_source = str(existing.get("idea_source") or "existing_record")
        selection_meta = {
            "selected_pattern": str(raw_idea.get("pattern") or classify_pattern(idea.hook, idea.body)),
            "steered": False,
        }
    else:
        idea, idea_source, selection_meta = _select_idea(day, history, state.get("learning"))
    if idea is None or not idea.hook:
        print(f"{day} held: no_safe_idea"); return 2
    selected_pattern = classify_pattern(idea.hook, idea.body)
    platform_variants = {
        p: choose_platform_variant(p, selected_pattern, state.get("learning"))
        for p in PLATFORMS
    }
    engine = ShadowEngine(history=[(date.fromisoformat(h["day"]), h["hook"])
                                   for h in state["history"]])
    held_platforms = active_auth_held(env)
    health = {p: "auth_held" for p in held_platforms}
    pack = engine.build_pack(day, idea, pause_config=pause, env=env,
                             platform_health=health,
                             platform_variants=platform_variants)
    if existing_live and not args.live:
        print(f"{day} existing published record; not republishing")
        for platform, piece in existing["pieces"].items():
            print(platform, "|", piece.get("state"), "|",
                  piece.get("reason", ""), "|", piece.get("url", ""))
        return 0
    if existing_live:
        _restore_existing_live(pack, existing, auth_held=held_platforms)
    # Approved-media wiring: explicit --media-url wins; otherwise select
    # deterministically from config/media.json, pinned to --media-sha or
    # GITHUB_SHA, HEAD-checked. No valid media -> IG/FB hold, never fake.
    media_url = args.media_url or resolve_media_url(
        day, args.media_sha or env.get("GITHUB_SHA", ""),
        check=bool(args.live),
        idea_text=f"{idea.hook}\n\n{idea.body}")
    ist = timezone(timedelta(hours=5, minutes=30))
    # Ambiguous intent from a previous run: hold, never repost. The post
    # may already be live with no recorded outcome (duplicate window).
    for name in ambiguous:
        piece = pack.pieces.get(name)
        if piece is not None and piece.state is State.SCHEDULED:
            piece.transition(
                State.HELD,
                "intent_ambiguous:previous run claimed publish with no "
                "recorded outcome; check platform manually before repost")
    record = {
        "day": day.isoformat(),
        "idea": {"idea_id": idea.idea_id, "hook": idea.hook, "body": idea.body,
                 "pattern": selected_pattern},
        "idea_source": idea_source,
        "learning_meta": selection_meta,
        "mode": "live" if args.live else "dry_run",
        "pack_hold": pack.pack_hold,
        "media_url": media_url,
        "recorded_at": datetime.now(ist).isoformat(),
        "pieces": {name: _piece_dict(piece, platform_variants.get(name, ""))
                   for name, piece in pack.pieces.items()},
        "report": f"reports/{day.isoformat()}.md",
    }
    if args.live:
        # Claim intent and persist BEFORE any publish call, then persist
        # after EACH platform outcome. A crash after a post goes live now
        # leaves a claimed intent (rerun holds, see above) instead of an
        # empty ledger that invites a duplicate.
        prior_intent = (existing or {}).get("intent") or {}
        record["intent"] = {
            name: (dict(prior_intent[name])
                   if name in ambiguous and isinstance(prior_intent.get(name), dict)
                   else {"status": "claimed",
                         "idempotency_key": piece.idempotency_key,
                         "claimed_at": datetime.now(ist).isoformat()})
            for name, piece in pack.pieces.items()
            if piece.state is State.SCHEDULED or name in ambiguous
        }
        state["days"][day.isoformat()] = record
        store.save(state)
    video_path = ""
    yt_piece = pack.pieces.get("youtube_shorts")
    if args.live and yt_piece is not None and yt_piece.state is State.SCHEDULED:
        plan = build_reel_plan(day, idea)
        vid = render_reel(plan, Path("output") / f"short_{day.isoformat()}.mp4", dry_run=False)
        if vid.get("state") == "rendered":
            video_path = str(vid.get("path") or "")
        else:
            yt_piece.transition(State.HELD, str(vid.get("reason") or "video:unavailable"))
    if video_path:
        env["YOUTUBE_VIDEO_PATH"] = video_path

    publisher = Publisher(env=env)
    for name, piece in pack.pieces.items():
        publisher.publish(piece, mode="live" if args.live else "dry_run", media_url=media_url)
        if args.live:
            _verify_live_piece(piece)
            record["pieces"][name] = _piece_dict(
                piece, platform_variants.get(name, ""))
            claim = record.get("intent", {}).get(name)
            if isinstance(claim, dict) and name not in ambiguous:
                claim["status"] = (
                    "published" if piece.state in (State.PUBLISHED,
                                                   State.LINK_VERIFIED)
                    else "failed_recorded" if piece.state is State.FAILED
                    else "held")
                claim["outcome_at"] = datetime.now(ist).isoformat()
            record["recorded_at"] = datetime.now(ist).isoformat()
            state["days"][day.isoformat()] = record
            store.save(state)
    if not args.live:
        # A dry-run must never erase a live intent claim: that would reopen
        # the duplicate window on the next live rerun.
        prior_intent = (existing or {}).get("intent")
        if isinstance(prior_intent, dict) and prior_intent:
            record["intent"] = prior_intent
        record["pieces"] = {
            name: _piece_dict(piece, platform_variants.get(name, ""))
            for name, piece in pack.pieces.items()}
    if args.live:
        state["days"][day.isoformat()] = record
        try:
            collect_live_metrics(state, env=env, as_of=day)
        except Exception:
            pass
    learning_lines = format_learning_summary(state, selection_meta)
    report = build_daily_report(pack, learning_lines=learning_lines)
    print(report)
    if args.live:
        if not pack.pack_hold:
            state["history"] = [h for h in state["history"]
                                if h["day"] != day.isoformat()]
            state["history"].append({"day": day.isoformat(), "hook": idea.hook,
                                     "idea_id": idea.idea_id})
            state["history"].sort(key=lambda h: h["day"])
        store.save(state)
    # Dry-run writes the report only: no day record, history or counters
    # are persisted, so a dry-run cannot skew dedup/learning state.
    store.write_report(day.isoformat(), report + "\n")
    if args.live and any(p.state is State.FAILED for p in pack.pieces.values()):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
