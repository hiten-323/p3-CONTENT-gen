"""Retry-path Story price repair + Ultra Blend feature-day prompt guards.

Reproduces the 3 Dec 2026 retry-unposted holds: a Story that already
cleared 8.7 editorial / 9.12 viral stayed held on an invented ₹3,000
figure, and Ultra Blend reels/Threads/FB copied anti-chicory attacks.
"""
from content_generator.core import price_truth as pt
from content_generator.core.brand_validator import (
    repair_cleared_story_price_hold,
    story_scores_clear_gates,
    validate_asset,
)
from content_generator.core.fallback_ladder import scratch_prompt
from content_generator.core.publish_bar import clears_quality_bar, quality_block
from content_generator.core.viral_gate import PASS_MARK
from content_generator.prompts import evening_growth_reels, facebook, instagram_post, reels, threads
from content_generator.scheduler.retry_unposted import repair_unposted_story_prices


HOOK = "Most people spend ₹3,000 a month on coffee without realizing it."


def _passing_story(**overrides):
    piece = {
        "type": "poll",
        "headline": "THE MORNING MILK COFFEE MATH",
        "hook": HOOK,
        "subtext": (
            "How much are you spending on daily milk coffee versus brewing a smooth "
            "Purity Beans Ultra Blend at home? Ultra Blend: 80% Arabica, 20% chicory."
        ),
        "editorial_score": {
            "shareability": 8.5,
            "saveability": 9.0,
            "emotion_pull": 8.2,
            "hook_strength": 8.8,
            "brand_clarity": 9.2,
            "overall": 8.7,
            "verdict": "PASS",
            "feedback": "Cost math tied to Ultra Blend.",
        },
        "viral_potential": {
            "scores": {
                "hook": 9.2,
                "curiosity_gap": 9.0,
                "relatability": 9.5,
                "shareability": 9.1,
                "comment_trigger": 9.3,
                "format_fit": 9.4,
                "follow_cta": 9.2,
            },
            "overall": 9.12,
            "passed": True,
            "better_hook": HOOK,
        },
        "held": True,
        "ladder_exhausted": True,
        "publish_blocked": "ladder_exhausted",
        "hold_reason": (
            "FALLBACK LADDER EXHAUSTED: brand: "
            "['product truth: Shopify price truth: price ₹3000 is not a live Shopify price']"
        ),
        "editorial_error": (
            "brand: ['product truth: Shopify price truth: price ₹3000 is not a live Shopify price']"
        ),
        "featured_product": "Ultra Blend",
    }
    piece.update(overrides)
    return piece


def test_retry_repairs_comma_formatted_rupee_on_already_cleared_story():
    assert pt.price_findings(HOOK)
    piece = _passing_story()
    assert story_scores_clear_gates(piece)
    assert quality_block(piece, "stories").startswith("FALLBACK LADDER")
    assert not clears_quality_bar(piece)

    pack = {"featured_product": "Ultra Blend", "stories": {"story_1": piece}}
    assert repair_unposted_story_prices(pack) is True
    repaired = pack["stories"]["story_1"]
    assert "₹3,000" not in repaired["hook"] and "₹3000" not in repaired["hook"]
    assert "₹3,000" not in (repaired.get("viral_potential") or {}).get("better_hook", "")
    assert "more than you'd expect" in repaired["hook"]
    assert not pt.price_findings(repaired["hook"])
    assert not repaired.get("held")
    assert not str(repaired.get("hold_reason") or "").startswith("FALLBACK LADDER")
    assert clears_quality_bar(repaired)
    assert repaired["editorial_score"]["overall"] >= 8.0
    assert repaired["viral_potential"]["overall"] >= PASS_MARK
    ok, issues = validate_asset("stories", repaired)
    assert ok, issues
    assert not any("Shopify price" in str(i) for i in issues)


def test_story_price_repair_does_not_clear_hold_when_gates_are_below_bar():
    piece = _passing_story(editorial_score={"overall": 7.4, "verdict": "REJECT"})
    assert not story_scores_clear_gates(piece)
    assert repair_cleared_story_price_hold(piece) is False
    assert piece["hook"] == HOOK
    assert piece.get("held") is True


def test_story_price_repair_does_not_clear_hold_when_other_brand_issues_remain():
    piece = _passing_story(subtext="Ultra Blend is pure coffee with zero chicory.")
    assert repair_cleared_story_price_hold(piece) is False
    assert piece.get("held") is True
    assert str(piece.get("hold_reason") or "").startswith("FALLBACK LADDER")


def test_ultra_blend_feature_prompt_has_no_percent_purity_token():
    from content_generator.core.product_truth import ultra_blend_feature_prompt
    text = ultra_blend_feature_prompt("Ultra Blend")
    assert "ULTRA BLEND FEATURE DAY" in text
    assert "100%" not in text
    assert ultra_blend_feature_prompt("Bold") == ""


def test_hard_gates_and_pass_mark_untouched():
    from content_generator.core.editorial_engine import get_current_pass_score
    from content_generator.core.first_pass import FREE_MAX_ROUNDS
    from content_generator.core.fallback_ladder import PASS_FLOOR

    assert get_current_pass_score() == 8.0
    assert PASS_MARK == 9.0
    assert PASS_FLOOR == 8.0
    assert FREE_MAX_ROUNDS == 3


def _assert_ultra_prompt(text: str, *, featured: bool):
    if featured:
        assert "ULTRA BLEND FEATURE DAY" in text
        assert "80% Arabica and 20% chicory" in text
        assert "Do NOT attack chicory" in text or "do NOT attack chicory" in text
        assert "Never call Ultra Blend pure" in text
    else:
        assert "ULTRA BLEND FEATURE DAY" not in text


def test_ultra_blend_feature_day_prompts_block_anti_chicory_injection():
    arch = ("tension", "a kitchen-label tension")
    angle = ("insight", "a household coffee check")
    _assert_ultra_prompt(reels.build("reel_1", arch, "morning", "h", "", day=0), featured=True)
    _assert_ultra_prompt(reels.build("reel_1", arch, "morning", "h", "", day=1), featured=False)
    _assert_ultra_prompt(threads.build(angle, day=0), featured=True)
    _assert_ultra_prompt(threads.build(angle, day=1), featured=False)
    _assert_ultra_prompt(facebook.build(angle, day=0), featured=True)
    _assert_ultra_prompt(facebook.build(angle, day=1), featured=False)
    _assert_ultra_prompt(instagram_post.build(0, ""), featured=True)
    _assert_ultra_prompt(instagram_post.build(1, ""), featured=False)
    _assert_ultra_prompt(evening_growth_reels.build_facebook_evening_growth(0), featured=True)
    _assert_ultra_prompt(evening_growth_reels.build_facebook_evening_growth(1), featured=False)
    _assert_ultra_prompt(evening_growth_reels.build_instagram_evening_growth(0), featured=True)

    scratch_ub = scratch_prompt(
        "reel_1",
        {"featured_product": "Ultra Blend", "caption": "x"},
        "brand: anti-chicory attack",
        8.0,
        "BRAND",
    )
    _assert_ultra_prompt(scratch_ub, featured=True)
    scratch_bold = scratch_prompt(
        "threads_post",
        {"featured_product": "Bold", "text": "x"},
        "hook is weak",
        8.0,
        "BRAND",
    )
    _assert_ultra_prompt(scratch_bold, featured=False)
    assert "70% pure coffee" not in threads.build(angle, day=0)


def test_ultra_blend_day_rejects_todays_anti_chicory_hooks_but_keeps_honest_ratio():
    from content_generator.core.product_truth import product_truth_findings

    bad = "What if your everyday coffee is hiding 30% filler?"
    findings = product_truth_findings(bad, featured="Ultra Blend")
    assert findings
    assert "anti-chicory attack" in findings[0]["reason"]

    also_bad = "an ingredient panel that hides chicory behind chicory root extract."
    assert product_truth_findings(also_bad, featured="Ultra Blend")

    good = "Ultra Blend is 80% Arabica and 20% chicory for a traditional milk-coffee cup."
    assert product_truth_findings(good, featured="Ultra Blend") == []
    # Pure-SKU days may still talk about chicory in other jars.
    assert product_truth_findings(
        "Never drink roasted root again.", featured="Bold"
    ) == [] or not any("anti-chicory attack" in f["reason"] for f in product_truth_findings(
        "Never drink roasted root again.", featured="Bold"
    ))
