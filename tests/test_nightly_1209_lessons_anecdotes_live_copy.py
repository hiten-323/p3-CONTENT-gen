"""Nightly review 9 Dec 2026: prompt modules for every type, visual lessons that
reach prompts with concrete fixes, unverified anecdotes, per-type feedback and
live-copy slips (origin tags, production notes, video asks on stills, IG UTM on FB)."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


# ── (3) every type has a platform module ────────────────────────────────────

@pytest.mark.parametrize("label,platform", [("growth_reel_fb", "facebook"), ("evening_yt_short", "yt_short")])
def test_growth_reel_fb_and_evening_yt_short_get_a_platform_module(label, platform):
    from content_generator.prompts.growth_engine.platforms import prompt_block
    block = prompt_block(label, "purista", 342)
    assert block.startswith(f"PLATFORM MODULE ({platform}).")


def test_label_platform_review_mapping_is_unchanged():
    """Only the prompt module is borrowed; no new review gate starts on these pieces."""
    from content_generator.prompts.growth_engine.plans import LABEL_PLATFORM
    assert "growth_reel_fb" not in LABEL_PLATFORM and "evening_yt_short" not in LABEL_PLATFORM


# ── (4) visual lessons reach prompts, never with an empty fix ───────────────

@pytest.fixture
def lessons(tmp_path, monkeypatch):
    path = tmp_path / "obstacle_lessons.json"
    monkeypatch.setenv("OBSTACLE_LESSONS_PATH", str(path))
    from content_generator.core import obstacle_lessons as ol
    return ol, path


def _write(path, rows):
    path.write_text(json.dumps({"version": 1, "lessons": rows}), encoding="utf-8")


def test_ig_story_and_reel_1_video_lessons_are_selected(lessons):
    ol, path = lessons
    assert ol.scope_for("ig_story") == "stories" and ol.scope_for("reel_1_video") == "reel_1"
    _write(path, [
        {"id": "ig_story|visual_gate_rejected|aesthetic", "platform": "ig_story", "label": "ig_story",
         "gate": "visual_gate_rejected", "code": "aesthetic", "fix": "", "last_seen": "2026-12-09",
         "reason": "aesthetic_below_8.0:4.0; The product jar is too small and positioned too low"},
        {"id": "reel_1_video|local_ffmpeg_visual_gate|aesthetic", "platform": "reel_1_video",
         "label": "reel_1_video", "gate": "local_ffmpeg_visual_gate", "code": "aesthetic", "fix": "",
         "last_seen": "2026-12-09",
         "reason": "aesthetic_below_8.0:3.0; Completely plain white background lacks any lifestyle context"},
    ])
    story = ol.prompt_block("stories")
    reel = ol.prompt_block("reel_1")
    assert "too small" in story and "Fix: Make the real jar the hero" in story
    assert "plain white background" in reel and "Fix: Rich, warm, textured backdrop" in reel


def test_youtube_short_visual_gate_lesson_gets_a_concrete_fix(lessons):
    ol, path = lessons
    row = ol.record("youtube", "yt_short", "publish", "youtube_short_visual_gate",
                    "aesthetic_below_8.0:4.0; Resembles a text-heavy promotional graphic; Small product scale")
    assert row["fix"] and "4 words or fewer" in row["fix"] and "jar the hero" in row["fix"]
    assert "Fix:" in ol.prompt_block("yt_short")


def test_empty_fix_lessons_are_never_injected(lessons):
    ol, path = lessons
    _write(path, [{"id": "threads_post|other|other", "platform": "threads", "label": "threads_post",
                   "gate": "other", "code": "other", "fix": "", "last_seen": "2026-12-09",
                   "reason": "something vague"}])
    assert "something vague" not in ol.prompt_block("threads_post")


def test_lesson_praising_a_chicory_knock_is_stripped(lessons):
    ol, path = lessons
    _write(path, [{"id": "reel_1|llm_viral|llm_viral", "platform": "instagram", "label": "reel_1",
                   "gate": "llm_viral", "code": "llm_viral", "last_seen": "2026-12-09", "reason": "viral below 9",
                   "fix": "The hook is exceptionally strong and taps into consumer betrayal over hidden chicory. "
                          "Tie the comment trigger to the label check."}])
    block = ol.prompt_block("reel_1")
    assert "betrayal" not in block and "hidden chicory" not in block
    assert "Tie the comment trigger to the label check." in block
    assert ol.strip_knock_praise("Never knock chicory or other brands.") == "Never knock chicory or other brands."


# ── (5) unverified anecdotes ────────────────────────────────────────────────

@pytest.mark.parametrize("text", [
    "We walked away from a co-packer who refused to print percentages above six-point type.",
    "A veteran retail buyer in Mumbai turned our pilot jar around and told us six-point font was fine.",
    "A retail buyer in Delhi asked us one question.",
    "One veteran buyer in Mumbai laughed at the label.",
])
def test_unverified_anecdotes_are_blocked(text):
    from content_generator.core.product_truth import product_truth_findings
    hits = product_truth_findings(text, featured="Purista")
    assert any("anecdote" in str(h.get("reason")) for h in hits), text


@pytest.mark.parametrize("text", [
    "Read the label before you buy: buyers in Mumbai and Delhi can order at p3online.in.",
    "Purista is freeze-dried pure Robusta.",
])
def test_plain_copy_is_not_an_anecdote(text):
    from content_generator.core.product_truth import product_truth_findings
    assert not any("anecdote" in str(h.get("reason")) for h in product_truth_findings(text, featured="Purista"))


# ── (7) per-type feedback, attribution, live-copy slips ─────────────────────

def test_top_performer_is_per_type_and_never_a_category_knock(tmp_path, monkeypatch):
    from content_generator.core import daily_feedback as df
    posts = [
        {"platform": "instagram", "format": "instagram_post", "published_at": "2026-12-08T05:00:00+00:00",
         "hook": "Your 4 PM black coffee tastes like charcoal because commodity Robusta",
         "measurement_snapshots": [{"metrics": {"likes": 9, "reach": 60}}]},
        {"platform": "instagram", "format": "carousel", "published_at": "2026-12-08T05:00:00+00:00",
         "hook": "Three jars on your office shelf",
         "measurement_snapshots": [{"metrics": {"likes": 2, "reach": 20}}]},
    ]
    p = tmp_path / "published_posts.json"
    p.write_text(json.dumps(posts), encoding="utf-8")
    monkeypatch.setattr(df, "_POSTS_PATH", p)
    monkeypatch.setattr(df, "_LESSONS_PATH", tmp_path / "none.json")
    reel = df.build_feedback_block("reel_1", today="2026-12-09")
    assert "TOP PERFORMER" not in reel and "charcoal" not in reel
    carousel = df.build_feedback_block("carousel", today="2026-12-09")
    assert "Three jars on your office shelf" in carousel
    post = df.build_feedback_block("instagram_post", today="2026-12-09")
    assert "commodity" not in post and "charcoal" not in post


def test_fb_mirror_creative_summary_follows_the_mirrored_piece():
    from content_generator.analytics.creative_meta import creative_summary
    content = {"facebook_post": {"hook": "Ever notice how the person who drinks coffee last"},
               "reels": [{"hook": "Turn the jar around"}]}
    assert creative_summary(content, "facebook", "reel_1")["hook"] == "Turn the jar around"
    src = open(os.path.join(os.path.dirname(__file__), "..", "content_generator", "publisher",
                            "publishing_ledger.py"), encoding="utf-8").read()
    assert "creative_summary(content, platform, snapshot_label or named)" in src


@pytest.mark.parametrize("text,platform,static,needle", [
    ("Read the jar. #PurityBeans #ChikmagalurCoffee", "instagram", False, "origin"),
    ("Grown in Coorg, packed for you.", "facebook", False, "origin"),
    ("Turn the jar.\nAudio: steel spoon tapping a plate, kettle click", "instagram", False, "production note"),
    ("Save this reel for your next grocery run.", "instagram", True, "still image"),
    ("Shop https://p3online.in/?utm_source=instagram&utm_medium=post&utm_campaign=202610", "facebook", False,
     "Instagram tracking"),
])
def test_live_copy_slips_are_blocked(text, platform, static, needle):
    from content_generator.core.publish_truth_gate import live_copy_issues
    assert any(needle in i for i in live_copy_issues(text, platform, "reel_1", static=static))


def test_clean_live_copy_passes():
    from content_generator.core.publish_truth_gate import live_copy_issues
    text = ("Turn the jar around before you scoop. Save this post.\n"
            "https://p3online.in/?utm_source=facebook&utm_medium=post&utm_campaign=202610 #PurityBeans")
    assert live_copy_issues(text, "facebook", "facebook_post") == []
    assert live_copy_issues("Save this reel.", "instagram_video", "reel_1", static=False) == []


def test_publish_with_ledger_blocks_an_origin_hashtag_on_the_sent_text(tmp_path, monkeypatch):
    from content_generator.publisher import publishing_ledger as led
    from content_generator.publisher import platform_verification as verifier
    monkeypatch.setattr(led, "_PATH", tmp_path / "ledger.json")
    monkeypatch.setattr(verifier, "verify_remote_post", lambda platform, record: {"state": "found"})
    monkeypatch.setenv("PUBLISH_CLAIMS", "0")
    calls = []
    content = {"date": "2026-12-09", "featured_product": "Purista",
               "_posted_text": "Turn the jar around. #PurityBeans #ChikmagalurCoffee", "_snapshot_label": "reel_1",
               "reels": [{"hook": "Turn the jar", "caption": "Turn the jar around."}]}
    res = led.publish_with_ledger("facebook", content, "evening", 342,
                                  lambda: calls.append(1) or {"success": True, "post_id": "x"})
    assert calls == [] and res["success"] is False


def test_facebook_mirror_text_gets_facebook_tracking_and_still_wording():
    from content_generator.scheduler.slots import facebook_safe_text
    out = facebook_safe_text("Save this reel. https://p3online.in/?utm_source=instagram&utm_medium=post", static=True)
    assert "utm_source=facebook" in out and "utm_source=instagram" not in out
    assert "Save this post" in out


def test_hashtag_bank_has_no_origin_or_bean_tags():
    from content_generator.analytics import hashtag_bank
    src = open(hashtag_bank.__file__, encoding="utf-8").read()
    for tag in ("#ChikmagalurCoffee", "#CoorgCoffee", "#ArakuCoffee", "#IndianBeans"):
        assert f'"{tag}"' not in src


def test_growth_reel_brief_is_jar_visible_no_sell_copy():
    from content_generator.prompts import growth_reel
    from content_generator.core import brand_guard
    assert growth_reel.GROWTH_REEL_PRODUCT_RULE.startswith("Jar visible, no sell copy.")
    src = open(growth_reel.__file__, encoding="utf-8").read()
    assert "NO jar" not in src and "No jar, no logo" not in src
    assert "no jar photos" not in brand_guard.GROWTH_MODE_CONTEXT
    assert "100%" not in growth_reel.GROWTH_REEL_PRODUCT_RULE
