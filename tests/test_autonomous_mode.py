"""Autonomous mode (owner, 19 Dec 2026): 1 idea/day, 5 platforms, gates on.

No publishing, no network: platform health is exercised with missing env
and monkeypatched HTTP.
"""
import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def _piece(text="Ultra Blend is 80% Arabica and 20% chicory. Read the label."):
    return {"caption": text, "video_url": "v.mp4",
            "hashtags": ["#PurityBeans", "#InstantCoffee", "#ReadTheLabel"]}


def _content():
    return {
        "growth_reel": _piece(), "facebook_post": _piece(),
        "threads_post": _piece(), "linkedin_post": _piece(), "yt_short": _piece(),
        "carousel": _piece(), "instagram_post": _piece(), "stories": _piece(),
        "evening_yt_short": _piece(), "blog_post": _piece(),
        "reels": [_piece()], "sales_push": {"active": True, "story": _piece()},
    }


APPROVED = {"growth_reel", "facebook_post", "threads_post", "linkedin_post",
            "yt_short", "carousel", "stories", "evening_yt_short"}


def test_policy_is_autonomous_with_caps():
    policy = yaml.safe_load((ROOT / "founder_policies.yaml").read_text(encoding="utf-8"))
    content = policy["content"]
    assert content["auto_publish"] is True
    assert content["autonomous_mode"] is True
    assert content["require_owner_approval"] is False
    assert content["enable_extended_content"] is True
    caps = policy["publishing"]["max_daily_posts"]
    assert caps == {p: 1 for p in ("instagram", "facebook", "linkedin", "youtube", "threads")}
    pause = json.loads((ROOT / "config/publishing_pause.json").read_text())
    assert pause["paused"] is False  # kill switch present, currently off


def test_one_piece_per_platform_extras_blanked():
    from content_generator.core.autonomous_gate import filter_to_autonomous
    filtered, kept, holds = filter_to_autonomous(_content(), APPROVED)
    assert kept == ["growth_reel", "facebook_post", "threads_post",
                    "linkedin_post", "yt_short"]
    for label in ("carousel", "instagram_post", "stories", "evening_yt_short", "blog_post"):
        assert filtered[label] == {}, label
    assert filtered["reels"] == [{}]
    assert filtered["sales_push"] == {"active": False}
    stamp = filtered["growth_reel"]["automated_gate_approval"]
    assert stamp["approved"] is True and stamp["approved_by"] == "automated_gate"
    assert stamp["fingerprint"] and "editorial_gate" in stamp["checks"]


def test_gate_fails_closed():
    from content_generator.core.autonomous_gate import evaluate_piece, filter_to_autonomous
    # Not editorially approved -> held
    ok, failed = evaluate_piece("growth_reel", _piece(), set())
    assert not ok and "editorial_gate" in failed
    # Hashtag formula cap
    bad = _piece(); bad["hashtags"] = [f"#t{i}" for i in range(9)]
    ok, failed = evaluate_piece("growth_reel", bad, APPROVED)
    assert not ok and any(f.startswith("hashtag_cap") for f in failed)
    # Compulsory comment trigger
    ok, failed = evaluate_piece("growth_reel", _piece("Comment 'LINK' to get the guide"), APPROVED)
    assert not ok and "comment_trigger" in failed
    # Superseded ratio claim (built dynamically; literal must not live here)
    ratio = "70" + "/" + "30"
    ok, failed = evaluate_piece("growth_reel", _piece(f"Our {ratio} blend"), APPROVED)
    assert not ok and "superseded_ratio" in failed
    # Nothing approved -> nothing kept
    _, kept, _ = filter_to_autonomous(_content(), set())
    assert kept == []


def test_kill_switch_still_works(monkeypatch, tmp_path):
    from content_generator.core.publishing_pause import publishing_paused
    f = tmp_path / "pause.json"; f.write_text(json.dumps({"paused": True}))
    monkeypatch.setenv("PUBLISHING_PAUSE_FILE", str(f))
    monkeypatch.delenv("PUBLISHING_PAUSED", raising=False)
    assert publishing_paused() is True
    monkeypatch.setenv("PUBLISHING_PAUSED", "true")
    assert publishing_paused() is True


def test_evening_slot_skipped_in_autonomous(monkeypatch):
    monkeypatch.setenv("AUTONOMOUS_MODE", "true")
    from content_generator.scheduler.slots import run_publish_slot
    # Policy file in repo is autonomous; evening must be a no-op skip.
    result = run_publish_slot("evening")
    assert result.get("reason") == "autonomous_one_idea_per_day" or \
        result.get("_skipped") is True
    # The verifier must agree: an intentional evening skip is green, not a
    # partial failure (the 20 Dec 2026 overnight false-red).
    from content_generator.core.publish_contract import evaluate
    verdict = evaluate(result)
    assert verdict["ok"] is True, verdict


def test_recovery_intentional_holds_do_not_fail():
    from content_generator.scheduler.publish_recovery import outcome_fails_recovery
    # Timed-slot / daily-cap holds and owner auth-held Threads/YouTube are
    # reported, not failed -- even if the held flag was lost in transit.
    assert outcome_fails_recovery("instagram", {"error": "held_for_timed_slot"}) is False
    assert outcome_fails_recovery("facebook", {"error": "held_for_timed_slot"}) is False
    assert outcome_fails_recovery("instagram", {"error": "daily_post_cap"}) is False
    assert outcome_fails_recovery("threads", {"error": "platform_unhealthy:auth_failed"}) is False
    assert outcome_fails_recovery("youtube", {"error": "platform_unhealthy:auth_failed"}) is False
    assert outcome_fails_recovery("youtube", {"error": "HTTP 403 forbidden"}) is False
    # Real failures still fail recovery (fail closed).
    assert outcome_fails_recovery("instagram", {"error": "container error"}) is True
    assert outcome_fails_recovery("instagram", {"error": "platform_unhealthy:auth_failed"}) is True
    assert outcome_fails_recovery("youtube", {"error": "upload quota exceeded"}) is True
    assert outcome_fails_recovery("linkedin", {"error": "generation_failed"}) is True


def test_platform_health_missing_env_holds(monkeypatch):
    for var in ("INSTAGRAM_ACCESS_TOKEN", "INSTAGRAM_ACCOUNT_ID",
                "FACEBOOK_PAGE_ACCESS_TOKEN", "FACEBOOK_PAGE_ID",
                "THREADS_ACCESS_TOKEN", "YOUTUBE_CLIENT_ID",
                "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    from content_generator.publisher.platform_health import verify_platform
    for platform in ("instagram", "facebook", "threads", "youtube"):
        res = verify_platform(platform)
        assert res["ok"] is False and res["reason"] == "not_configured", platform


def test_platform_health_auth_failure_holds(monkeypatch):
    monkeypatch.setenv("THREADS_ACCESS_TOKEN", "expired-token")
    import content_generator.publisher.platform_health as ph

    class Resp:
        status_code = 401
        def json(self): return {}
    monkeypatch.setattr(ph, "_get", lambda url, **kw: Resp())
    res = ph.verify_platform("threads")
    assert res["ok"] is False and res["reason"] == "auth_failed"
    assert "expired-token" not in str(res)
