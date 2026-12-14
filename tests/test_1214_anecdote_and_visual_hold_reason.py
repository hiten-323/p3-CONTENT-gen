"""14 Dec 2026: cousin / "told us" anecdotes passed publish_truth_gate; instagram_post
visual-gate holds were recorded as "no_images"."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

FB_1214 = "When my cousin picked up our Purity Beans Purica jar, she paused and read the back."
LI_1214 = "industry veterans told us customers don't care about details."


@pytest.mark.parametrize("text", [
    FB_1214,
    LI_1214,
    "My sister tried Purista last week.",
    "Our neighbour read the label.",
    "My boss keeps Bold at the office.",
    "A buyer in Delhi asked us for the ratio.",
    "They told me the label was clear.",
    "Retail consultants warned us about printing ratios.",
    "When my friend opened the jar, the aroma filled the kitchen.",
])
def test_14_dec_anecdotes_blocked(text):
    from content_generator.core.anecdote_knock import findings
    assert findings(text), text


@pytest.mark.parametrize("text", [FB_1214, LI_1214])
def test_14_dec_anecdotes_blocked_by_publish_truth_gate(text):
    from content_generator.core.publish_truth_gate import anecdote_knock_issues
    assert anecdote_knock_issues(text), text


def test_publish_gate_blocks_facebook_cousin_post(tmp_path, monkeypatch):
    from content_generator.publisher import publishing_ledger as led
    monkeypatch.setattr(led, "_PATH", tmp_path / "publishing_ledger.json")
    monkeypatch.setenv("LEARNING_DIR", str(tmp_path))
    calls = []
    pack = {"date": "2026-12-14", "day_number": 347, "featured_product": "Purica",
            "facebook_post": {"caption": FB_1214}, "_posted_text": FB_1214}
    res = led.publish_with_ledger("facebook", pack, "morning", 347,
                                  lambda: calls.append(1) or {"success": True, "post_id": "x"})
    assert calls == []
    assert res["error"] == "prepublish_gate:posted_text_truth_failed"


@pytest.mark.parametrize("text", [
    "Ultra Blend: 80% Arabica, 20% chicory",
    "Purica is freeze-dried",
    "Tell us in the comments",
    "Ask us anything",
    "Comment below and tell us",
    "Comment below and tell us which Purity Beans jar you drink.",
    "Read the back of the jar and tell us what you find.",
    "Purista is freeze-dried pure Robusta.",
    "Bold is agglomerated pure coffee.",
])
def test_honest_facts_and_comment_ctas_pass(text):
    from content_generator.core.anecdote_knock import findings
    assert findings(text) == [], text


@pytest.mark.parametrize("person", [
    "cousin", "sister", "brother", "sibling", "wife", "husband", "friend", "neighbour", "neighbor",
    "colleague", "roommate", "flatmate", "boss", "didi", "bhaiya", "bhai", "guest",
])
def test_new_family_and_people_terms(person):
    from content_generator.core.anecdote_knock import findings
    assert findings(f"My {person} checked the jar."), person


def test_existing_family_terms_kept():
    from content_generator.core.anecdote_knock import findings
    for person in ("dadi", "nani", "mother", "grandmother", "uncle", "parents"):
        assert findings(f"My {person} checked the jar."), person


# ── visual-gate hold reason instead of no_images ───────────────────────────
HOLD_VERDICT = {"passed": False,
                "reasons": ["aesthetic_below_8.0:4.0", "thumb_stop:4.0",
                            "Jar is too small to be the focal point and its label/logo are illegible at feed size"],
                "vision": {"score": 4.0}}


@pytest.fixture
def creative(tmp_path, monkeypatch):
    monkeypatch.setenv("CREATIVE_OUTPUT_DIR", str(tmp_path))
    monkeypatch.setenv("STATIC_FALLBACK_VISUAL_GATE", "1")
    monkeypatch.setenv("OBSTACLE_LESSONS_PATH", str(tmp_path / "obstacle_lessons.json"))
    return tmp_path


def test_gate_render_remembers_hold_reason_after_deleting_file(creative, monkeypatch):
    from content_generator.creative import static_gate as sg
    img = creative / "instagram_post_day347.jpg"
    img.write_bytes(b"jpg")
    monkeypatch.setattr(sg, "check", lambda path, meta=None, recent_layouts=(): dict(HOLD_VERDICT))
    assert sg.gate_render(str(img), label="instagram_post_day347") is None
    assert not img.exists()
    row = sg.held_render_reason(["instagram_post_day347"])
    assert row and "aesthetic_below_8.0:4.0" in row["reason"] and "too small" in row["reason"]
    assert row["scores"]["aesthetic"] == 4.0
    assert sg.held_render_reason(["instagram_post_day34"]) is None


def test_static_gate_lesson_is_keyed_by_content_type(creative, monkeypatch):
    from content_generator.creative import static_gate as sg
    from content_generator.core import obstacle_lessons as ol
    img = creative / "instagram_post_day347.jpg"
    img.write_bytes(b"jpg")
    monkeypatch.setattr(sg, "check", lambda path, meta=None, recent_layouts=(): dict(HOLD_VERDICT))
    sg.gate_render(str(img), label="instagram_post_day347")
    rows = json.loads((creative / "obstacle_lessons.json").read_text())["lessons"]
    assert any(r["id"].startswith("instagram_post|static_fallback_visual_gate") for r in rows), rows
    assert "too small" in ol.prompt_block("instagram_post")


def _stub_instagram(monkeypatch, ig):
    monkeypatch.setattr(ig, "is_configured", lambda: True)
    from content_generator.core import instagram_pause
    monkeypatch.setattr(instagram_pause, "instagram_paused", lambda: False)
    from content_generator.publisher import prepublish_gate
    monkeypatch.setattr(prepublish_gate, "authorize_publish", lambda content, platform: {"allowed": True})
    monkeypatch.setattr(ig, "_find_carousel_images", lambda content: [])


def test_instagram_post_without_image_reports_visual_hold(creative, monkeypatch):
    from content_generator.creative import static_gate as sg
    from content_generator.publisher import instagram as ig
    sg.record_hold_reason(str(creative / "instagram_post_day347.jpg"), "instagram_post_day347", HOLD_VERDICT)
    _stub_instagram(monkeypatch, ig)
    res = ig.post_content({"day_number": 347, "date": "2026-12-14",
                           "instagram_post": {"caption": "Purica is freeze-dried."}}, 347)
    assert res["success"] is False
    assert res["error"].startswith("prepublish_gate:visual_gate:")
    assert "aesthetic_below_8.0:4.0" in res["error"] and "too small" in res["error"]
    assert "no_images" not in res["error"]
    assert res["visual_scores"]["aesthetic"] == 4.0


def test_instagram_post_without_image_and_without_hold_stays_no_images(creative, monkeypatch):
    from content_generator.publisher import instagram as ig
    _stub_instagram(monkeypatch, ig)
    res = ig.post_content({"day_number": 347, "date": "2026-12-14",
                           "instagram_post": {"caption": "Purica is freeze-dried."}}, 347)
    assert res["error"] == "no_images"


def test_visual_hold_error_stays_retryable_in_ledger():
    from content_generator.publisher import publishing_ledger as led
    assert led._preflight_miss({"error": "prepublish_gate:visual_gate:aesthetic_below_8.0:4.0"})
