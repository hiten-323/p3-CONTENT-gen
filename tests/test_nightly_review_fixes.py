"""Nightly review fixes (7 Dec 2026): links off screen, per-type learning,
first-pass keep, reel on_screen, Ultra Blend 80:20, competitor/anecdote holds."""
from __future__ import annotations

import json
from datetime import date

import pytest

from content_generator.core import obstacle_lessons as ol
from content_generator.core.onscreen_text import has_link, strip_links

UTM = "https://p3online.in/products/bold?utm_source=youtube&utm_medium=short&utm_campaign=d7"


# 1. Links never on screen -------------------------------------------------
def test_strip_links_keeps_bare_store_domain():
    out = strip_links(f"Shop now: {UTM}.")
    assert out == "Shop now: p3online.in."
    assert not has_link(out.replace("p3online.in", ""))
    assert strip_links("Read https://bit.ly/x2 today") == "Read today"


def test_story_line_drops_links():
    from content_generator.publisher.story_copy import sanitize_story_line
    line = sanitize_story_line(f"Bold is back {UTM}")
    assert "utm" not in line.lower() and "http" not in line.lower()


def test_ad_creator_clean_drops_links():
    from content_generator.creative.ad_creator import _clean
    assert "utm_" not in _clean(f"Try Bold {UTM}")


def test_short_video_and_reel_beats_strip_links():
    from content_generator.creative import reel_video
    beats = reel_video._beats_from_reel({"frames": [
        {"on_screen": f"Shop {UTM}", "spoken": "Pour after thirty seconds."}]})
    text = json.dumps(beats)
    assert "utm_" not in text


# 2/3. Craft blocks --------------------------------------------------------
def test_reels_use_reel_1_craft_block():
    from content_generator.prompts import reels
    from content_generator.prompts.piece_craft import craft_block
    block = craft_block("reel_1")
    assert block
    prompt = reels.build("reel_1", ("arch", "desc"), "evening", "#h", "", 0)
    assert block.splitlines()[0] in prompt


def test_evening_growth_uses_own_craft_blocks_and_brand_facts():
    from content_generator.core.brand_validator import brand_facts_prompt
    from content_generator.prompts import evening_growth_reels as egr
    from content_generator.prompts.piece_craft import craft_block
    fb = egr.build_facebook_evening_growth(0, product="Bold")
    yt = egr.build_youtube_evening_growth(0, product="Bold")
    assert craft_block("growth_reel_fb").splitlines()[0] in fb
    assert craft_block("evening_yt_short").splitlines()[0] in yt
    assert brand_facts_prompt("Bold").splitlines()[0] in fb
    assert ol.platform_for("growth_reel_fb") == "facebook"
    assert ol.platform_for("evening_yt_short") == "youtube"


def test_brand_facts_prompt_for_ultra_is_80_20_never_pure_claim():
    from content_generator.core.brand_validator import brand_facts_prompt
    txt = brand_facts_prompt("Ultra Blend")
    assert "80% Arabica" in txt and "20% chicory" in txt
    assert "zero chicory" not in txt.lower()


# 4/5. Lessons keyed by content type, real fixes, no 9999 -------------------
@pytest.fixture
def lessons(tmp_path, monkeypatch):
    path = tmp_path / "obstacle_lessons.json"
    monkeypatch.setenv("OBSTACLE_LESSONS_PATH", str(path))
    return path


def test_lessons_keyed_by_content_type(lessons):
    ol.record("instagram", "carousel", "generation", "viral", "weak hook on slide one")
    ol.record("instagram", "reel_1", "generation", "visual", "reel_video_not_built")
    assert "weak hook" in ol.prompt_block("carousel")
    assert "weak hook" not in ol.prompt_block("reel_1")
    assert "reel_video_not_built" in ol.prompt_block("reel_1")


def test_legacy_platform_rows_still_read(lessons):
    today = date.today().isoformat()
    lessons.write_text(json.dumps({"version": 1, "lessons": [{
        "id": "instagram|viral|old_code", "platform": "instagram", "label": "carousel",
        "gate": "viral", "reason": "legacy platform lesson", "code": "old_code",
        "fix": "Open on the label", "count": 3, "first_seen": today, "last_seen": today}]}))
    assert "legacy platform lesson" in ol.prompt_block("growth_reel")


def test_empty_fix_filled_from_judge_and_non_fix_dropped(lessons):
    judge = {"weakest": ["hook"], "feedback": "Open on the kettle.", "better_hook": "Count to thirty."}
    row = ol.record("instagram", "carousel", "generation", "viral", "flat", fix="", judge=judge)
    assert "hook" in row["fix"] and "Count to thirty" in row["fix"]
    row = ol.record("facebook", "facebook_post", "generation", "viral", "flat",
                    fix="later draft passed the same gates")
    assert row["fix"] == ""
    assert "later draft passed" not in ol.prompt_block("facebook_post")


def test_counts_do_not_saturate(lessons):
    row = ol.record("instagram", "carousel", "generation", "viral", "x", count=50000)
    assert row["count"] <= 9999
    sat = {"id": "carousel|viral|x", "platform": "instagram", "label": "carousel", "gate": "viral",
           "code": "x", "reason": "x", "count": 9999,
           "first_seen": "2026-12-01", "last_seen": "2026-12-03"}
    out = ol.compact_lessons({"version": 1, "lessons": [sat]})
    assert out["lessons"][0]["count"] == 3


def test_daily_feedback_uses_type_lessons(tmp_path, monkeypatch):
    from content_generator.core import daily_feedback as df
    today = date.today().isoformat()
    path = tmp_path / "l.json"
    path.write_text(json.dumps({"lessons": [
        {"id": "carousel|viral|carousel_code", "platform": "instagram", "code": "carousel_code",
         "fix": "Slide one names the jar", "last_seen": today},
        {"id": "reel_1|visual|reel_code", "platform": "instagram", "code": "reel_code",
         "fix": "Build the video", "last_seen": today}]}))
    monkeypatch.setattr(df, "_LESSONS_PATH", path)
    monkeypatch.setattr(df, "_POSTS_PATH", tmp_path / "none.json")
    block = df.build_feedback_block("carousel", today)
    assert "carousel_code" in block and "reel_code" not in block
    assert set(df.PIECE_TYPES) >= {"growth_reel_fb", "evening_yt_short", "reel_1", "carousel"}


# 7. First-pass clear kept, truth checks still run, thresholds unchanged ----
def _cleared(piece, e=8.6, v=9.3):
    from content_generator.core import first_pass
    first_pass.stamp_cleared(piece, {"passed": True, "review": {"overall": e}, "vg": {"overall": v}})
    return first_pass


def test_first_pass_clear_kept_when_unchanged():
    piece = {"caption": "Take the kettle off the boil and count to thirty before you pour.",
             "hook": "Count to thirty before you pour."}
    fp = _cleared(piece)
    assert fp.cleared_unchanged(piece)
    assert fp.keep_cleared(piece)
    assert piece["editorial_score"]["overall"] == 8.6


def test_first_pass_clear_dropped_when_copy_changes_or_below_bar():
    piece = {"caption": "Take the kettle off the boil and count to thirty."}
    fp = _cleared(piece)
    piece["caption"] += " Then pour."
    assert not fp.cleared_unchanged(piece)
    low = {"caption": "Count to thirty."}
    _cleared(low, e=7.9, v=9.5)
    assert not fp.keep_cleared(low)
    low_v = {"caption": "Count to thirty."}
    _cleared(low_v, e=8.5, v=8.9)
    assert not fp.keep_cleared(low_v)


def test_first_pass_clear_still_runs_product_truth():
    piece = {"caption": "Ultra Blend is pure coffee with no chicory at all."}
    fp = _cleared(piece)
    assert not fp.keep_cleared(piece, featured="Ultra Blend")


def test_gates_unchanged():
    from content_generator.core import viral_gate
    from content_generator.core.editorial_engine import get_current_pass_score
    assert viral_gate.PASS_MARK == 9.0
    assert float(get_current_pass_score()) >= 8.0


# 8. reel_1 on_screen never empty ------------------------------------------
def test_empty_on_screen_repaired_from_spoken():
    from content_generator.core.piece_integrity import repair_empty_on_screen
    piece = {"frames": [{"on_screen": "", "spoken": f"Count to thirty before you pour. {UTM}"},
                        {"on_screen": "KEEP", "spoken": "x"}]}
    assert repair_empty_on_screen(piece) == 1
    assert piece["frames"][0]["on_screen"] and "http" not in piece["frames"][0]["on_screen"]
    assert piece["frames"][1]["on_screen"] == "KEEP"


def test_reel_frame_rejects_blank_on_screen():
    from content_generator.core.schema_validation import ReelFrame
    with pytest.raises(Exception):
        ReelFrame(on_screen="   ", spoken="Count to thirty.")


def test_scratch_prompt_requires_on_screen():
    from content_generator.core.fallback_ladder import scratch_prompt
    p = scratch_prompt("reel_1", {"frames": [{"on_screen": "", "spoken": "x"}]}, "fb", 8.0, "Purity Beans")
    assert "NON-EMPTY" in p


# 9. Lessons in threads / linkedin / stories ------------------------------
@pytest.mark.parametrize("mod,label,args", [
    ("threads", "threads_post", (("a", "b"),)),
    ("linkedin", "linkedin_post", (("a", "b"), "")),
    ("stories", "stories", ()),
])
def test_native_builders_include_piece_lessons(monkeypatch, mod, label, args):
    import importlib
    from content_generator.prompts import piece_craft
    m = importlib.import_module(f"content_generator.prompts.{mod}")
    monkeypatch.setattr(m, "_build_base", lambda *a, **k: "BASE")
    monkeypatch.setattr(piece_craft, "lessons_block", lambda lab: f"LESSONS::{lab}")
    assert m.build(*args) == f"BASE\n\nLESSONS::{label}"


def test_lessons_block_includes_post_outcomes(monkeypatch):
    from content_generator.analytics import post_outcomes
    from content_generator.prompts import piece_craft
    monkeypatch.setattr(ol, "prompt_block", lambda lab: "OBST")
    monkeypatch.setattr(post_outcomes, "prompt_block", lambda lab, *a, **k: "OUTCOMES")
    assert piece_craft.lessons_block("threads_post") == "OBST\n\nOUTCOMES"


def test_dedupe_paragraphs_drops_repeated_block():
    block = "OBSTACLE LESSONS: never open on a price; open on the kettle and the count."
    text = f"Intro\n\n{block}\n\nMiddle\n{block}\nEnd"
    out = __import__("content_generator.prompts.piece_craft", fromlist=["x"]).dedupe_paragraphs(text)
    assert out.count(block) == 1 and "End" in out


# 10. Ultra Blend 80:20 everywhere -----------------------------------------
def test_ultra_blend_80_20_is_the_only_ratio():
    from content_generator.core.product_truth import product_truth_findings
    assert not product_truth_findings("Ultra Blend is 80% Arabica and 20% chicory.")
    assert product_truth_findings("Ultra Blend is 70% coffee and 30% chicory.")
    assert product_truth_findings("Bold is 20% chicory.")


def test_catalog_and_aliases_are_80_20():
    from content_generator.core import shopify_catalog
    from content_generator.core.brand_guard import BRAND_FACT_ALIASES
    src = json.dumps(shopify_catalog.__dict__.get("PRODUCTS", ""), default=str)
    if src.strip('"'):
        assert '"chicory_percent": 30' not in src
    keys = " ".join(BRAND_FACT_ALIASES).lower()
    assert "70% coffee" not in keys


def test_no_old_ratio_in_prompts_or_defaults():
    import pathlib
    import re
    root = pathlib.Path(__file__).resolve().parents[1] / "content_generator"
    old = re.compile(r"70\s*%\s*coffee|30\s*%\s*chicory|70\s*/\s*30\b|70:30", re.I)
    hits = [str(p) for p in root.rglob("*.py") if old.search(p.read_text(encoding="utf-8"))]
    assert not hits, hits


# 11. Competitor knocks and unverifiable anecdotes are held ----------------
@pytest.mark.parametrize("text", [
    "Unlike that big-brand jar, ours is real coffee.",
    "Most instant coffee is coloured water.",
    "Half that jar is air you paid for.",
    "My sister-in-law swore by it.",
    "A Kolkata buyer's mother asked for a second jar.",
])
def test_competitor_knocks_and_anecdotes_held(text):
    from content_generator.core.product_truth import product_truth_findings
    assert product_truth_findings(text)


def test_no_literal_hundred_percent_added_to_prompts():
    from content_generator.core.brand_validator import brand_facts_prompt
    for txt in (brand_facts_prompt("Bold"), brand_facts_prompt("Ultra Blend")):
        assert "100" + "%" not in txt
