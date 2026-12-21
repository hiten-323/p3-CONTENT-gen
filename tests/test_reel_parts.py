"""Reel-inspired lean parts: research seeds, video plan, status board, brand."""
from datetime import date

from engine_v2 import brand, research, video
from engine_v2.core import Idea, ShadowEngine
from engine_v2.ideas import fallback_idea
from engine_v2.media import MediaItem
from engine_v2.report import build_daily_report
from engine_v2.research import ResearchSeed, build_research_brief
from engine_v2.status import pipeline_counts, status_board
from engine_v2.weekly import build_week_packs, weekly_report

START = date(2026, 12, 22)
GOOD = ResearchSeed(
    topic="label transparency",
    angle="Print the blend ratio where buyers decide.",
    body="Ultra Blend is 80% Arabica and 20% chicory.",
    source="https://example.com/public-signal",
    observed_at=date(2026, 12, 21))


def test_research_good_seed_becomes_idea_with_provenance():
    brief = build_research_brief(START, seeds=[GOOD])
    assert len(brief["ideas"]) == 1 and not brief["rejected"]
    prov = brief["provenance"][brief["ideas"][0].idea_id]
    assert prov["source"] == GOOD.source
    assert prov["observed_at"] == "2026-12-21"


def test_research_rejects_stale_future_and_unverified():
    stale = ResearchSeed("t", GOOD.angle, GOOD.body, GOOD.source,
                         date(2026, 11, 1))
    future = ResearchSeed("t", GOOD.angle, GOOD.body, GOOD.source,
                          date(2026, 12, 25))
    bad_price = ResearchSeed("t", "Only ₹999 today.", GOOD.body,
                             GOOD.source, date(2026, 12, 21))
    brief = build_research_brief(START, seeds=[stale, future, bad_price])
    assert not brief["ideas"]
    reasons = {r.reason for r in brief["rejected"]}
    assert "stale_seed" in reasons and "future_dated_seed" in reasons
    assert any(r.startswith("safety_gate") for r in reasons)


def test_research_dedup_against_history():
    brief = build_research_brief(START, seeds=[GOOD],
                                 history_hooks=[GOOD.angle])
    assert not brief["ideas"]
    assert brief["rejected"][0].reason == "dedup_30d"


def test_research_empty_seed_file_is_safe():
    seeds, rejected = research.load_seeds()
    assert seeds == []  # shipped seed file starts empty, fallback fills week


def _media():
    return MediaItem(sku="ultra_blend",
                     source_png="brand_assets/approved_photos/ultra_blend/x.png",
                     jpeg_path="brand_assets/media/ultra_blend_100g.jpg",
                     alt="jar")


def test_video_plan_approved_media_only():
    idea = fallback_idea(START)
    plan = video.build_reel_plan(START, idea, media=_media())
    assert plan is not None
    assert (plan.width, plan.height) == (1080, 1920)
    assert plan.duration_seconds == 9
    assert plan.scenes[-1] == video.BRAND_LINE
    bad = MediaItem("x", "somewhere/else.png", "brand_assets/media/x.jpg", "x")
    assert video.build_reel_plan(START, idea, media=bad) is None


def test_video_plan_rejects_unverified_copy():
    idea = Idea("i1", "Zero chicory, pure coffee!", "Ultra Blend is great.")
    assert video.build_reel_plan(START, idea, media=_media()) is None


def test_video_render_dry_run_and_missing_media_hold_not_raise(tmp_path):
    plan = video.build_reel_plan(START, fallback_idea(START), media=_media())
    dry = video.render_reel(plan, tmp_path / "reel.mp4")
    assert dry["state"] == "held" and dry["reason"] == "video:dry_run"
    assert dry["command"][0] == "ffmpeg"
    missing = video.render_reel(plan, tmp_path / "reel.mp4", dry_run=False,
                                root=tmp_path)
    assert missing["state"] == "held"
    assert video.render_reel(None, tmp_path / "r.mp4")["state"] == "held"


def test_status_board_pipeline_and_rows():
    packs = build_week_packs(START, pause_config={"paused": False}, env={})
    counts = pipeline_counts(packs)
    assert counts["idea"] == len(packs) == 7
    assert counts["held"] >= 14  # Threads + YouTube auth-held daily
    board = status_board(packs)
    assert board.startswith("Status board: idea=7")
    assert "| instagram |" in board and "auth_held" in board
    assert "Status board:" in weekly_report(packs)


def test_daily_report_has_status_line():
    engine = ShadowEngine()
    pack = engine.build_pack(START, fallback_idea(START),
                             pause_config={"paused": False}, env={},
                             platform_health={"threads": "auth_held",
                                              "youtube_shorts": "auth_held"})
    report = build_daily_report(pack)
    assert "Status board: idea=1" in report
    assert "held=2" in report


def test_brand_facts_single_source():
    facts = brand.brand_facts()
    assert any("80% Arabica" in f for f in facts["enforced"])
    assert facts["sku_mrp"]["Ultra Blend"] == {50: 229, 100: 319}
    assert brand.review_text("Ultra Blend is 70/30 chicory.")
    assert not brand.review_text("Ultra Blend is 80% Arabica and 20% chicory.")
