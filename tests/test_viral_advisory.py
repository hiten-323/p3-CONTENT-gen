"""9 Dec 2026 owner instruction (8 Dec): "keep posting daily for all platforms and all types".

The 9.0 LLM viral score is advisory for publishing (core/viral_advisory); editorial 8.0,
the honesty screen and every truth gate still block. Everything is mocked: no LLM, no network.
"""
from __future__ import annotations

import json

import pytest

from content_generator.core import price_truth as pt
from content_generator.core import viral_advisory as va
from content_generator.core import viral_gate
from content_generator.core.publish_bar import clears_quality_bar, quality_block, strict_viral_block
from tests.test_close_drafts_independent_publish_llm_routing import _editorial_harness  # noqa: F401

ALL_TYPES = ("instagram_post", "stories", "carousel", "growth_reel", "reel_1", "facebook_post",
             "growth_reel_fb", "threads_post", "linkedin_post", "yt_short", "evening_yt_short")


@pytest.fixture(autouse=True)
def _paths(tmp_path, monkeypatch):
    monkeypatch.delenv(va.FLAG, raising=False)
    monkeypatch.setenv("VIRAL_ADVISORY_LOG_PATH", str(tmp_path / "viral_advisory.json"))
    monkeypatch.setenv("OBSTACLE_LESSONS_PATH", str(tmp_path / "lessons.json"))
    va._LOGGED.clear()
    yield
    va._LOGGED.clear()


def _piece(editorial=8.4, viral=7.6, hook="Why your 9am coffee tastes flat", **extra):
    vp = {"overall": viral, "passed": viral >= 9.0, "honesty": [], "weakest": ["hook", "shareability"],
          "scores": {"hook": 7}, "feedback": "sharpen the hook", "better_hook": "Stir it wrong?"}
    out = {"hook": hook, "caption": "Purity Beans " + hook, "editorial_score": {"overall": editorial, "verdict": "PASS"},
           "viral_potential": vp}
    out.update(extra)
    return out


def test_flag_default_on_and_pass_mark_unchanged(monkeypatch):
    assert va.enabled()
    assert viral_gate.PASS_MARK == 9.0
    monkeypatch.setenv(va.FLAG, "0")
    assert not va.enabled()


@pytest.mark.parametrize("label", ALL_TYPES)
def test_below_9_viral_publishes_for_every_content_type(label):
    piece = _piece(viral=6.1)
    assert quality_block(piece, label) == ""
    assert clears_quality_bar(piece)


def test_flag_off_restores_the_strict_9_bar(monkeypatch):
    monkeypatch.setenv(va.FLAG, "0")
    block = quality_block(_piece(viral=7.6), "reel_1")
    assert block.startswith("viral readiness gate (7.6/10 < 9.0)")
    assert not clears_quality_bar(_piece(viral=7.6))
    assert clears_quality_bar(_piece(viral=9.2))


def test_editorial_floor_is_not_lowered():
    assert quality_block(_piece(editorial=7.9, viral=9.5), "reel_1").startswith("editorial gate")
    assert quality_block(_piece(editorial=None, viral=9.5), "reel_1").startswith("editorial gate")
    p = _piece(); p.pop("editorial_score")
    assert quality_block(p, "facebook_post").startswith("editorial gate")


def test_honesty_screen_still_blocks_even_with_high_viral():
    urgent = _piece(viral=9.6, hook="Only 3 left, hurry")
    assert "honesty" in quality_block(urgent, "instagram_post")
    # an unscored piece is still honesty-screened from its text
    unscored = _piece(hook="Only 3 left, hurry")
    unscored.pop("viral_potential")
    assert "honesty" in quality_block(unscored, "instagram_post")
    pct = _piece(hook="Pure " + "100" + "% coffee")
    assert "honesty" in quality_block(pct, "reel_1")
    judge_flagged = _piece(); judge_flagged["viral_potential"]["honesty"] = ["fabricated metrics"]
    assert "honesty" in quality_block(judge_flagged, "linkedin_post")


def test_unscored_viral_is_advisory_but_clean_text_only():
    p = _piece(); p.pop("viral_potential")
    assert quality_block(p, "yt_short") == ""
    assert strict_viral_block(p).startswith("viral readiness gate: no LLM viral score")


def test_ladder_exhausted_only_on_viral_is_released_other_exhaustion_still_blocks():
    viral_only = _piece(viral=7.9, ladder_exhausted=True, publish_blocked="ladder_exhausted", held=True,
                        hold_reason="FALLBACK LADDER EXHAUSTED: viral: score 7.9 < 9.0 — best draft kept (editorial 8.4, viral 7.90 < 9.0)")
    assert quality_block(viral_only, "reel_1") == ""
    truth = _piece(ladder_exhausted=True, held=True,
                   hold_reason="FALLBACK LADDER EXHAUSTED: brand: product truth: wrong price, viral 7.9")
    assert "LADDER" in quality_block(truth, "reel_1")
    low_editorial = _piece(editorial=7.2, ladder_exhausted=True, held=True,
                           hold_reason="FALLBACK LADDER EXHAUSTED: viral 7.1")
    assert quality_block(low_editorial, "reel_1")
    gated = _piece(ladder_exhausted=True, held=True, gate_rejection="north-star gate",
                   hold_reason="FALLBACK LADDER EXHAUSTED: viral 7.1")
    assert "LADDER" in quality_block(gated, "reel_1")


def test_accept_clears_hold_and_logs_the_miss_for_tomorrow(tmp_path):
    piece = _piece(viral=7.7)
    assert va.accept("instagram_post", piece, 342)
    rows = json.loads((tmp_path / "viral_advisory.json").read_text())["rows"]
    assert rows[0]["label"] == "instagram_post" and rows[0]["viral"] == 7.7 and rows[0]["advisory_miss"] is True
    assert rows[0]["weakest"] == ["hook", "shareability"] and rows[0]["day_number"] == 342
    lessons = json.loads((tmp_path / "lessons.json").read_text())["lessons"]
    assert lessons[0]["gate"] == "llm_viral" and lessons[0]["status"] == "advisory_published"
    assert "sharpen the hook" in lessons[0]["feedback"]
    assert piece["viral_advisory"]["miss"] is True
    # logging the same draft twice does not duplicate the row
    va.record_miss("instagram_post", piece, 342)
    assert len(json.loads((tmp_path / "viral_advisory.json").read_text())["rows"]) == 1


def test_accept_refuses_unsafe_pieces():
    assert not va.accept("reel_1", _piece(editorial=7.5))
    assert not va.accept("reel_1", _piece(gate_rejection="visual gate"))
    assert not va.accept("reel_1", _piece(held="visual_or_variety_gate"))
    assert not va.accept("reel_1", _piece(hook="Only 3 left"))
    assert not va.accept("reel_1", _piece(needs_regen=True))


def test_accept_is_off_when_flag_off(monkeypatch):
    monkeypatch.setenv(va.FLAG, "off")
    assert not va.accept("reel_1", _piece())


def test_ladder_exhaustion_publishes_best_draft_instead_of_holding(monkeypatch, tmp_path):
    # editorial 9.0 / viral 7.71 then weaker rewrites: best draft publishes on advisory.
    content, _r, _g = _editorial_harness(
        monkeypatch, [(9.0, 7.71), (7.2, 6.0), (7.0, 6.1), (6.9, 5.0), (7.1, 6.0), (6.5, 5.5)])
    piece = content["linkedin_post"]
    assert piece["hook"] == "FIRST"
    assert not piece.get("ladder_exhausted") and not piece.get("held")
    assert piece["viral_advisory"]["viral"] == 7.71
    assert clears_quality_bar(piece)
    assert json.loads((tmp_path / "viral_advisory.json").read_text())["rows"][0]["viral"] == 7.71


def test_ladder_exhaustion_picks_highest_viral_among_publishable(monkeypatch):
    content, _r, _g = _editorial_harness(
        monkeypatch, [(8.2, 7.0), (8.4, 8.3), (8.1, 7.5), (8.0, 6.0), (8.3, 7.9), (8.1, 7.0)])
    assert content["linkedin_post"]["viral_potential"]["overall"] == 8.3
    assert clears_quality_bar(content["linkedin_post"])


def test_ladder_exhaustion_below_editorial_floor_still_holds(monkeypatch):
    content, _r, _g = _editorial_harness(
        monkeypatch, [(7.5, 7.0), (7.2, 6.0), (7.0, 6.1), (6.9, 5.0), (7.1, 6.0), (6.5, 5.5)])
    piece = content["linkedin_post"]
    assert piece["ladder_exhausted"] is True and piece["held"]
    assert not clears_quality_bar(piece)


def test_ladder_exhaustion_flag_off_still_holds(monkeypatch):
    monkeypatch.setenv(va.FLAG, "0")
    content, _r, _g = _editorial_harness(
        monkeypatch, [(9.0, 7.71), (7.2, 6.0), (7.0, 6.1), (6.9, 5.0), (7.1, 6.0), (6.5, 5.5)])
    assert content["linkedin_post"]["ladder_exhausted"] is True


def test_time_budget_path_publishes_best_draft_on_advisory(monkeypatch):
    content, _r, _g = _editorial_harness(
        monkeypatch, [(8.5, 7.0), (6.0, 5.0), (6.1, 5.0)], deadline_after=2)
    piece = content["linkedin_post"]
    assert piece["hook"] == "FIRST" and clears_quality_bar(piece)
    assert piece["viral_advisory"]["miss"] is True


def test_retry_releases_packs_saved_with_a_viral_only_ladder_hold(tmp_path):
    from content_generator.scheduler import retry_unposted as ru
    reason = "FALLBACK LADDER EXHAUSTED: viral: score 7.9 < 9.0 — best draft kept (editorial 8.4, viral 7.90 < 9.0)"
    held = lambda **k: _piece(ladder_exhausted=True, publish_blocked="ladder_exhausted", held=True,
                              needs_regen=True, hold_reason=reason, **k)
    content = {"day_number": 342, "instagram_post": held(), "growth_reel": held(),
               "reels": [held()], "facebook_post": held(),
               "linkedin_post": _piece(editorial=7.0, ladder_exhausted=True, held=True, hold_reason=reason),
               "yt_short": _piece(ladder_exhausted=True, held=True,
                                  hold_reason="FALLBACK LADDER EXHAUSTED: product truth: wrong price")}
    released = ru.release_viral_only_holds(content)
    assert {"instagram_post", "growth_reel", "reel_1", "facebook_post"} <= set(released)
    assert "linkedin_post" not in released and "yt_short" not in released
    for key in ("instagram_post", "growth_reel", "facebook_post"):
        assert not content[key].get("held") and not content[key].get("ladder_exhausted")
        assert clears_quality_bar(content[key])
    assert content["linkedin_post"]["ladder_exhausted"] and content["yt_short"]["ladder_exhausted"]


def test_retry_release_is_noop_when_flag_off(monkeypatch):
    from content_generator.scheduler import retry_unposted as ru
    monkeypatch.setenv(va.FLAG, "0")
    p = _piece(ladder_exhausted=True, held=True, hold_reason="FALLBACK LADDER EXHAUSTED: viral 7.9")
    assert ru.release_viral_only_holds({"instagram_post": p}) == []
    assert p["ladder_exhausted"]


def test_approved_assets_no_longer_drops_below_9_viral_piece_when_other_gates_pass():
    from content_generator.core.editorial_engine import asset_gate_reason
    piece = _piece(viral=6.4)
    reason = asset_gate_reason({"featured_product": "Bold"}, "reel_1", piece)
    assert "viral readiness gate (6.4" not in reason  # may fail deterministic gates, never the 9.0 score
    dishonest_reason = asset_gate_reason({"featured_product": "Bold"}, "reel_1", _piece(viral=6.4, hook="Only 3 left"))
    assert dishonest_reason  # honesty still rejects


# ── price truth: only the live selling price may be stated ───────────────────

def test_compare_at_is_not_an_allowed_price():

    assert 369 not in pt.allowed_amounts()  # Bold 100g compare-at (selling price is 329)
    assert 329 in pt.allowed_amounts() and 215 in pt.allowed_amounts()
    assert pt.price_findings("Bold 100g is ₹329 on p3online.in.") == []
    assert pt.price_findings("Bold 100g ₹369")
    assert pt.price_findings("Bold 50g ₹239 today")



def test_compare_at_only_as_labelled_mrp_beside_the_real_price():
    assert pt.price_findings("Bold 100g ₹329 (was ₹369)") == []
    assert pt.price_findings("Bold 100g, MRP ₹369, now ₹329") == []
    assert pt.price_findings("Bold 100g ~~₹369~~ ₹329") == []
    # unlabelled, or labelled but without its own selling price beside it, is rejected
    assert pt.price_findings("Bold 100g ₹369 or ₹329")
    assert pt.price_findings("Bold 100g was ₹369")
    assert pt.price_findings("Bold 100g was ₹369 now ₹215")  # 215 is the 50g price, not 100g's
    assert pt.price_findings("Bold 100g ₹329 saves ₹40")  # the derived saving is not a price


def test_repair_keeps_labelled_mrp_and_strips_invented_amounts():
    text = "Bold 100g ₹329 (was ₹369), also ₹349"
    fixed = pt.repair_unverified_prices(text)
    assert "was ₹369" in fixed and "₹349" not in fixed
    assert pt.repair_unverified_prices("Bold 100g ₹369") == "Bold 100g more than you'd expect"
