"""DCG-19: placeholder featured_product, brand injection for FB/YT growth reels,
and judge-feedback fixes in daily feedback."""
from __future__ import annotations

import json

import pytest

from content_generator.core import daily_feedback as df
from content_generator.creative.reel_video import resolve_reel_product


# (a) placeholder product names fall through to growth_plan.sku
@pytest.mark.parametrize("placeholder", ["none", "None", "NULL", "n/a", "N/A", "NA", "", "   "])
def test_placeholder_featured_product_falls_through_to_growth_plan(placeholder):
    reel = {"featured_product": placeholder, "growth_plan": {"sku": "Purica"}}
    assert resolve_reel_product(reel) == "Purica"


def test_placeholder_everywhere_is_none():
    assert resolve_reel_product({"featured_product": "none", "growth_plan": {"sku": "none"}}) is None


def test_real_product_still_wins():
    assert resolve_reel_product({"product": "Bold", "growth_plan": {"sku": "Purica"}}) == "Bold"
    assert resolve_reel_product({"featured_product": "Ultra Blend"}) == "Ultra Blend"


# (b) brand line injected for growth_reel_fb and evening_yt_short
def test_growth_reel_fb_gets_brand_in_caption_and_cta():
    from content_generator.core.brand_validator import validate_brand_mention
    from content_generator.scheduler.daily import _inject_brand_into_piece
    piece = {"caption": "Check the first ingredient on the jar.", "cta": "Follow for more."}
    _inject_brand_into_piece("growth_reel_fb", piece)
    assert validate_brand_mention(piece["caption"]) and validate_brand_mention(piece["cta"])


def test_evening_yt_short_gets_brand_in_description_and_cta():
    from content_generator.core.brand_validator import validate_brand_mention
    from content_generator.scheduler.daily import _inject_brand_into_piece
    piece = {"description": "Two sentences of coffee craft.", "cta": "Subscribe."}
    _inject_brand_into_piece("evening_yt_short", piece)
    assert validate_brand_mention(piece["description"]) and validate_brand_mention(piece["cta"])


@pytest.mark.parametrize("label,fields", [
    ("growth_reel_fb", ("caption", "cta")),
    ("evening_yt_short", ("description", "cta")),
    ("reel_1", ("caption", "cta")),
])
def test_brand_injection_always_names_the_brand_and_is_idempotent(label, fields):
    from content_generator.core.brand_validator import validate_brand_mention
    from content_generator.scheduler.daily import _inject_brand_into_piece
    for i in range(40):  # the tagline rotates with the text; every rotation must name the brand
        piece = {fields[0]: f"Check the first ingredient {i}.", "cta": f"Follow for more {i}."}
        _inject_brand_into_piece(label, piece)
        for field in set(fields):
            assert validate_brand_mention(piece[field]), (label, i, piece[field])
        once = dict(piece)
        _inject_brand_into_piece(label, piece)
        assert piece == once


# (c) daily feedback fixes
def _lessons(tmp_path, monkeypatch, rows):
    path = tmp_path / "l.json"
    path.write_text(json.dumps({"lessons": rows}), encoding="utf-8")
    monkeypatch.setattr(df, "_LESSONS_PATH", path)
    monkeypatch.setattr(df, "_POSTS_PATH", tmp_path / "p.json")


def _row(code, fix="", feedback="", scope="instagram"):
    return {"id": f"{scope}|viral|{code}", "platform": "instagram", "code": code,
            "fix": fix, "feedback": feedback, "last_seen": "2026-12-07"}


def test_empty_fix_uses_first_sentence_of_judge_feedback(tmp_path, monkeypatch):
    _lessons(tmp_path, monkeypatch, [_row(
        "generic_hook", feedback="Trim the founder tone to one sentence. Replace the product list.")])
    block = df.build_feedback_block("instagram", "2026-12-07")
    assert "Trim the founder tone to one sentence." in block
    assert "Replace the product list" not in block
    assert "concrete jar" not in block


def test_stock_line_only_when_no_judge_feedback(tmp_path, monkeypatch):
    _lessons(tmp_path, monkeypatch, [_row("generic_hook")])
    assert "concrete jar" in df.build_feedback_block("instagram", "2026-12-07")


def test_judge_pass_note_fix_is_dropped(tmp_path, monkeypatch):
    _lessons(tmp_path, monkeypatch, [_row(
        "product_truth", fix="Judge: The piece is strong and authentic.",
        feedback="Cut the wholesale aside.")])
    block = df.build_feedback_block("instagram", "2026-12-07")
    assert "Judge:" not in block and "strong and authentic" not in block
    assert "Cut the wholesale aside." in block


def test_identical_fix_text_not_repeated_across_types(tmp_path, monkeypatch):
    same = "Open on the label line the viewer can check."
    _lessons(tmp_path, monkeypatch, [
        _row("code_a", fix=same, scope="carousel"),
        _row("code_b", fix=same.upper(), scope="instagram"),
    ])
    block = df.build_feedback_block("instagram", "2026-12-07")
    assert block.lower().count("open on the label line") == 1


def test_judge_feedback_with_banned_wording_is_not_echoed(tmp_path, monkeypatch):
    banned = "Say " + "100" + "% pure Arabica in the hook."
    _lessons(tmp_path, monkeypatch, [_row("generic_hook", feedback=banned)])
    block = df.build_feedback_block("instagram", "2026-12-07")
    assert "100" + "%" not in block
