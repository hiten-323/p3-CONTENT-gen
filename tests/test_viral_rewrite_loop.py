"""Surgical viral-rewrite loop, native non-IG CTAs, close-round cap, Story price repair."""
from content_generator.core import first_pass, viral_gate as vg
from content_generator.core import price_truth as pt
from content_generator.core.fallback_ladder import scratch_prompt
from content_generator.prompts.stories import build as build_stories


def test_dimension_breakdown_keeps_nines_and_lifts_the_rest():
    text = vg.dimension_breakdown({
        "scores": {"hook": 9, "curiosity_gap": 9.0, "shareability": 7, "follow_cta": 8.4,
                   "relatability": 9, "comment_trigger": 6, "format_fit": 9},
    })
    assert "hook: 9 [KEEP]" in text
    assert "curiosity_gap: 9 [KEEP]" in text
    assert "shareability: 7 [LIFT TO 9+]" in text
    assert "follow_cta: 8.4 [LIFT TO 9+]" in text
    assert "comment_trigger: 6 [LIFT TO 9+]" in text


def test_feedback_for_injects_dimension_breakdown():
    res = {
        "overall": 8.0,
        "weakest": ["shareability"],
        "feedback": "tighten the payoff",
        "scores": {"hook": 9, "curiosity_gap": 9, "relatability": 9, "shareability": 7,
                   "comment_trigger": 9, "format_fit": 9, "follow_cta": 9},
    }
    fb = vg.feedback_for("instagram_post", res, 0)
    assert "hook: 9 [KEEP]" in fb
    assert "shareability: 7 [LIFT TO 9+]" in fb
    assert "DIFFERENT hook" in fb
    assert "Never invent" in fb
    assert "@purepantryprovisions" in fb


def test_rewrite_prompt_injects_keep_vs_lift_scores():
    ev = {
        "stage": "viral",
        "editorial": 8.8,
        "viral": 8.0,
        "feedback": "curiosity_gap is soft",
        "scores": {"hook": 9, "curiosity_gap": 7, "relatability": 9, "shareability": 8,
                   "comment_trigger": 9, "format_fit": 9, "follow_cta": 9},
    }
    prompt = first_pass.rewrite_prompt("BASE", "instagram_post", {"hook": "x"}, ev, 1)
    assert "hook: 9 [KEEP]" in prompt
    assert "curiosity_gap: 7 [LIFT TO 9+]" in prompt
    assert "Keep every [KEEP] dimension intact" in prompt
    assert "BASE" in prompt


def test_ig_targets_keep_handle_non_ig_use_native_ctas():
    scores = {k: 8 for k in vg.DIMENSIONS}
    res = {"overall": 8.0, "weakest": ["follow_cta"], "feedback": "cta", "scores": scores}
    ig = vg.feedback_for("reel_1", res, 0)
    assert "@purepantryprovisions" in ig
    assert "@purepantryprovisions" in vg.hook_block("carousel")

    for label, needle in (
        ("linkedin_post", "professional network"),
        ("yt_short", "YouTube-native"),
        ("evening_yt_short", "YouTube-native"),
        ("threads_post", "Threads"),
        ("facebook_post", "household question"),
        ("growth_reel_fb", "household question"),
    ):
        fb = vg.feedback_for(label, res, 0)
        hb = vg.hook_block(label)
        instruction = vg.native_cta_instruction(label)
        scratch = scratch_prompt(label, {"featured_product": "Bold"}, "critique", 8.0, "BRAND")
        assert "@purepantryprovisions" not in fb, label
        assert "@purepantryprovisions" not in hb, label
        assert "@purepantryprovisions" not in instruction, label
        assert "Instagram handle" in scratch or instruction in scratch, label
        assert needle.lower() in fb.lower() or "instagram handle" in fb.lower(), (label, fb)


def test_pass_mark_and_free_round_defaults_unchanged():
    assert vg.PASS_MARK == 9.0
    assert first_pass._editorial_threshold() >= 8.0
    assert first_pass.FREE_MAX_ROUNDS == 3
    assert first_pass.FREE_CLOSE_MAX_ROUNDS == 5
    assert first_pass.rounds() == first_pass.FREE_MAX_ROUNDS


def test_evening_and_fb_growth_reel_are_first_pass_targets():
    assert "evening_yt_short" in first_pass.TARGETS
    assert "growth_reel_fb" in first_pass.TARGETS
    assert vg.format_for("evening_yt_short") == "yt_short"
    assert vg.platform_for("evening_yt_short") == "youtube"
    assert vg.platform_for("growth_reel_fb") == "facebook"


def test_close_drafts_get_up_to_five_free_rounds_weak_stay_at_three(monkeypatch):
    monkeypatch.setenv("FIRST_PASS_SELF_CRITIQUE", "true")
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("FIRST_PASS_ROUNDS", raising=False)

    close = {"passed": False, "stage": "viral", "editorial": 8.8, "viral": 8.0, "feedback": "lift shareability"}
    weak = {"passed": False, "stage": "viral", "editorial": 8.8, "viral": 7.4, "feedback": "hook generic"}

    def run(ev):
        calls = []

        def call(prompt, label, tokens):
            calls.append(label)
            return {"v": len(calls)}

        first_pass.generate("instagram_post", "BASE", 80, call=call, evaluator=lambda *a: ev)
        return calls

    close_calls = run(close)
    weak_calls = run(weak)
    # first call is the initial draft; remaining are self-critique rewrites
    assert len(close_calls) == first_pass.FREE_CLOSE_MAX_ROUNDS
    assert len(weak_calls) == first_pass.FREE_MAX_ROUNDS
    assert close_calls[0] == "instagram_post"
    assert close_calls[1] == "selfcritique_instagram_post"


def test_story_prompt_injects_live_prices_and_forbids_invented_rupees():
    text = build_stories(1)
    assert "LIVE SHOPIFY PRICES" in text
    assert f"₹{pt.ultra('price')}" in text
    assert "Never invent a ₹" in text
    assert "monthly spend" in text.lower()


def test_story_price_repair_strips_invented_monthly_spend():
    hook = "Most people spend ₹3,000 a month on coffee without realizing it."
    assert pt.price_findings(hook)
    repaired = pt.repair_unverified_prices({"hook": hook, "headline": "REAL TALK"})
    assert "₹3,000" not in repaired["hook"] and "₹3000" not in repaired["hook"]
    assert "more than you'd expect" in repaired["hook"]
    assert not pt.price_findings(repaired["hook"])
    assert repaired["headline"] == "REAL TALK"
    # live SKU prices stay
    live = f"Ultra Blend 100g is ₹{pt.ultra('price')}."
    assert pt.repair_unverified_prices(live) == live


def test_brand_validator_repairs_story_that_already_cleared_gates():
    from content_generator.core.brand_validator import validate_asset
    piece = {
        "type": "poll",
        "headline": "REAL TALK",
        "hook": "Most people spend ₹3,000 a month on coffee without realizing it.",
        "subtext": "Read the jar tonight",
    }
    ok, issues = validate_asset("stories", piece)
    assert "₹3,000" not in piece["hook"]
    assert not any("Shopify price" in str(i) for i in issues) or ok
    # repair should have cleared the invented figure so price-truth no longer blocks
    assert not pt.price_findings(piece["hook"])
