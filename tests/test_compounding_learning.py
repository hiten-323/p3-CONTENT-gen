"""Tests for per-platform metrics collection and compounding adaptation."""
from __future__ import annotations

import io
import urllib.error
from datetime import date, timedelta

from engine_v2 import cli, facts
from engine_v2.adapters import NATIVE_CLOSERS, PLATFORMS, adapt
from engine_v2.ideas import all_fallback_ideas
from engine_v2.learning import (
    choose_platform_variant,
    classify_pattern,
    collect_live_metrics,
    rebuild_platform_profiles,
    select_next_idea,
)
from engine_v2.persistence import StateStore, empty_state


def test_all_bank_and_native_closer_combinations_pass_facts_gate():
    ideas = all_fallback_ideas(date(2026, 12, 24))
    assert len(ideas) >= 30
    for idea in ideas:
        for plat in PLATFORMS:
            for variant in ("", *NATIVE_CLOSERS[plat].keys()):
                text = adapt(plat, idea.hook, idea.body, variant=variant)
                assert facts.validate_text(text) == [], (plat, variant, idea.idea_id)
                if plat == "threads":
                    assert len(text) <= 500
                if plat == "youtube_shorts":
                    assert len(text.split("\n")[0]) <= 100


def test_collect_live_metrics_all_platforms_and_persists_state(tmp_path):
    state = empty_state()
    state["days"]["2026-12-24"] = {
        "day": "2026-12-24",
        "idea": {
            "idea_id": "fallback-06",
            "hook": "Chicory is not hidden when the ratio is printed.",
            "body": "Ultra Blend is 80% Arabica and 20% chicory.",
        },
        "pieces": {
            "instagram": {"state": "link_verified", "url": "https://www.instagram.com/p/DhVTOhmDQtP/"},
            "facebook": {"state": "link_verified", "url": "https://www.facebook.com/61569670577224/posts/122173940516655685/"},
            "linkedin": {"state": "published", "url": "https://www.linkedin.com/feed/update/urn:li:share:999/"},
            "threads": {"state": "published", "url": "https://www.threads.com/@hiten/post/ABC"},
            "youtube_shorts": {"state": "published", "url": "https://www.youtube.com/shorts/VID1"},
        },
    }

    def fake_get(url, params, headers):
        if "graph.facebook.com" in url:
            if url.endswith("/me"):
                return {"id": "999"}
            if url.endswith("/me/accounts"):
                return {"data": [{"id": "61569670577224", "access_token": "pgtok",
                                  "instagram_business_account": {"id": "17841488"}}]}
            if url.endswith("/17841488/media"):
                return {"data": [{"id": "ig_m1", "permalink": "https://www.instagram.com/p/DhVTOhmDQtP/",
                                  "like_count": 40, "comments_count": 7}]}
            if url.endswith("/ig_m1/insights"):
                return {"data": [
                    {"name": "reach", "values": [{"value": 1200}]},
                    {"name": "saved", "values": [{"value": 18}]},
                    {"name": "shares", "values": [{"value": 9}]},
                ]}
            if url.endswith("/61569670577224_122173940516655685"):
                return {"reactions": {"summary": {"total_count": 15}},
                        "comments": {"summary": {"total_count": 3}},
                        "shares": {"count": 4}}
            if url.endswith("/61569670577224_122173940516655685/insights"):
                return {"data": [{"values": [{"value": 450}]}]}
        if "api.linkedin.com/v2/socialActions" in url:
            raise urllib.error.HTTPError(url, 403, "Forbidden", {}, io.BytesIO(b"{}"))
        if "graph.threads.net/v1.0/me/threads" in url:
            return {"data": [{"id": "th1", "permalink": "https://www.threads.com/@hiten/post/ABC"}]}
        if "graph.threads.net/v1.0/th1/insights" in url:
            return {"data": [
                {"name": "views", "values": [{"value": 600}]},
                {"name": "likes", "values": [{"value": 22}]},
                {"name": "replies", "values": [{"value": 5}]},
                {"name": "reposts", "values": [{"value": 3}]},
            ]}
        if "googleapis.com/youtube/v3/videos" in url:
            return {"items": [{"statistics": {"viewCount": "2500", "likeCount": "95", "commentCount": "11"}}]}
        return {}

    env = {
        "INSTAGRAM_ACCESS_TOKEN": "igtok",
        "INSTAGRAM_ACCOUNT_ID": "61569670577224",
        "FACEBOOK_PAGE_ACCESS_TOKEN": "fbtok",
        "FACEBOOK_PAGE_ID": "61569670577224",
        "LINKEDIN_ACCESS_TOKEN": "litok",
        "THREADS_ACCESS_TOKEN": "thtok",
        "YOUTUBE_ACCESS_TOKEN": "yttok",
    }
    res = collect_live_metrics(state, env=env, get_transport=fake_get, as_of=date(2026, 12, 24))
    assert res["updated"] == 4  # IG, FB, Threads, YT; LI degraded gracefully without crash
    assert "li_metrics_unavailable" in res["notes"]

    store = StateStore(tmp_path)
    store.save(state)
    loaded = store.load()
    samples = loaded["learning"]["samples"]
    assert samples["2026-12-24|instagram"]["reach"] == 1200
    assert samples["2026-12-24|instagram"]["saves"] == 18
    assert samples["2026-12-24|facebook"]["reach"] == 450
    assert samples["2026-12-24|threads"]["reach"] == 600
    assert samples["2026-12-24|youtube_shorts"]["reach"] == 2500
    assert samples["2026-12-24|linkedin"]["state"] == "published"


def test_honest_collect_only_below_30_never_steers():
    day = date(2026, 12, 24)
    state = empty_state()
    for i in range(10):
        d = (day - timedelta(days=i + 1)).isoformat()
        state["learning"] = state.get("learning") or {"samples": {}, "platforms": {}}
        state["learning"]["samples"][f"{d}|instagram"] = {
            "day": d, "platform": "instagram", "pattern": "process_reveal",
            "variant": "save_ratio", "state": "link_verified",
            "reach": 500, "likes": 20, "comments": 4, "saves": 5, "shares": 2, "score": 80.0,
        }
    rebuild_platform_profiles(state)
    cands = all_fallback_ideas(day)
    chosen, meta = select_next_idea(day, cands, [], state["learning"])
    assert meta["mode"] == "collect_only"
    assert meta["steered"] is False
    assert chosen == cands[0]
    assert choose_platform_variant("instagram", meta["selected_pattern"], state["learning"]) == ""


def test_compounding_adaptation_steers_after_30_eligible_samples(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "publishing_pause.json").write_text('{"paused": false}')

    day = date(2026, 12, 25)
    state_dir = tmp_path / "state"
    store = StateStore(state_dir)
    state = empty_state()
    samples = {}
    # Seed 35 eligible samples across patterns; ratio_truth + save_ratio strongly outperforms
    for i in range(35):
        d = (day - timedelta(days=(i % 25) + 1)).isoformat()
        plat = "instagram" if i < 31 else "facebook"
        pat = "ratio_truth" if i % 3 == 0 else ("coffee_contrast" if i % 3 == 1 else "b2b_trade")
        var = "save_ratio" if pat == "ratio_truth" else "question"
        score = 320.0 if pat == "ratio_truth" else 40.0
        samples[f"{d}|{plat}|{i}"] = {
            "day": d, "platform": plat, "pattern": pat, "variant": var,
            "state": "link_verified", "reach": 1500 if pat == "ratio_truth" else 200,
            "score": score,
        }
    state["learning"] = {"samples": samples, "platforms": {}, "last_collected_at": "", "notes": []}
    rebuild_platform_profiles(state)
    store.save(state)

    cands = all_fallback_ideas(day)
    chosen, meta = select_next_idea(day, cands, [], state["learning"])
    assert meta["mode"] == "eligible"
    assert meta["steered"] is True
    assert classify_pattern(chosen.hook, chosen.body) in ("ratio_truth", "process_reveal", "affiliate_math", "brand_clarity")
    assert choose_platform_variant("instagram", "ratio_truth", state["learning"]) == "save_ratio"
    assert choose_platform_variant("facebook", "ratio_truth", state["learning"]) == ""  # <30 on FB

    # Verify CLI daily run adapts IG piece with save_ratio closer and writes learning report
    monkeypatch.setenv("ENGINE_ALLOW_FRESH_STATE", "1"); rc = cli.main(["daily", "--date", day.isoformat(), "--live", "--state-dir", str(state_dir)])
    assert rc == 0
    saved = store.load()
    rec = saved["days"][day.isoformat()]
    assert rec["learning_meta"]["steered"] is True
    assert rec["pieces"]["instagram"]["variant"] == "save_ratio"
    assert "comment LINK" in rec["pieces"]["instagram"]["text"]  # CTA supersedes save_ratio closer
    assert rec["pieces"]["facebook"]["variant"] == ""
    report_txt = (state_dir / "reports" / f"{day.isoformat()}.md").read_text(encoding="utf-8")
    assert "Learning: mode=eligible" in report_txt

    # Verify learn CLI subcommand runs cleanly
    assert cli.main(["learn", "--date", day.isoformat(), "--state-dir", str(state_dir)]) == 0


def test_pending_metrics_not_treated_as_zero_signal():
    state = empty_state()
    # live post exists but metrics could not be fetched (empty metrics) -> pending, not zero evidence
    state["days"]["2026-12-24"] = {
        "day": "2026-12-24",
        "idea": {"idea_id": "fallback-06", "hook": "Chicory is not hidden when the ratio is printed.", "body": "Ultra Blend is 80% Arabica and 20% chicory."},
        "pieces": {"linkedin": {"state": "published", "url": "https://www.linkedin.com/feed/update/urn:li:share:999/"}},
    }
    def fake_get(url, params, headers):
        raise RuntimeError("boom")
    env = {"LINKEDIN_ACCESS_TOKEN": "litok"}
    res = collect_live_metrics(state, env=env, get_transport=fake_get, as_of=date(2026, 12, 24))
    sample = state["learning"]["samples"]["2026-12-24|linkedin"]
    assert sample["metrics_status"] == "pending_metrics"
    assert sample["likes"] == 0 and sample["reach"] == 0
    profiles = rebuild_platform_profiles(state)
    # pending metrics must not count as eligible and must not pollute pattern averages
    li = profiles["linkedin"]
    assert li["eligible_samples"] == 0
    assert li["pending_metrics_samples"] == 1
    assert li["pattern_stats"] == {}  # no fake zero-performance pattern evidence
    overall = profiles["overall"]
    assert overall["eligible_samples"] == 0
    assert overall["pending_metrics_samples"] == 1


def test_dashboard_command_reports_state(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "publishing_pause.json").write_text('{"paused": false}')
    state_dir = tmp_path / "state"
    store = StateStore(state_dir)
    state = empty_state()
    state["days"]["2026-12-24"] = {
        "day": "2026-12-24",
        "idea": {"idea_id": "fallback-06", "hook": "Chicory is not hidden when the ratio is printed.", "body": "Ultra Blend is 80% Arabica and 20% chicory."},
        "pieces": {
            "instagram": {"state": "link_verified", "url": "https://www.instagram.com/p/DhVTOhmDQtP/"},
            "facebook": {"state": "link_verified", "url": "https://www.facebook.com/61569670577224/posts/122173940516655685/"},
            "threads": {"state": "held", "reason": "auth_held"},
            "youtube_shorts": {"state": "held", "reason": "auth_held"},
            "linkedin": {"state": "failed", "reason": "publish_error:HTTP403"},
        },
    }
    store.save(state)
    rc = cli.main(["dashboard", "--date", "2026-12-24", "--state-dir", str(state_dir)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Pure Pantry dashboard - 2026-12-24" in out
    assert "instagram: link_verified" in out
    assert "threads: held" in out
    assert "Learning: mode=collect_only" in out
