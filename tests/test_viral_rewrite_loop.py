"""Per-dimension viral feedback, non-Instagram CTAs, close-round cap, and Story price repair.

Editorial stays at or above 8.0. Viral stays at 9.0. Weak free-stack drafts stay
at 3 rewrite rounds. A draft that has already cleared editorial and is at or
above 8.0 on viral may take two more, 5 rounds total.
"""
from content_generator.core import first_pass, viral_gate as vg
from content_generator.core import price_truth as pt
from content_generator.core.fallback_ladder import scratch_prompt
from content_generator.prompts.stories import build as build_stories

IG_HANDLE = "@purepantryprovisions"
NON_IG = (
    "linkedin_post", "yt_short", "evening_yt_short",
    "threads_post", "facebook_post", "growth_reel_fb", "blog_post",
)
IG = ("reel_1", "carousel", "instagram_post", "growth_reel", "stories")
SCORES = {
    "hook": 9,
    "curiosity_gap": 9.4,
    "relatability": 8,
    "shareability": 7,
    "comment_trigger": 9,
    "format_fit": 10,
    "follow_cta": 6.5,
}


def test_gates_are_unchanged():
    assert vg.PASS_MARK == 9.0
    assert first_pass.FREE_MAX_ROUNDS == 3
    assert first_pass.FREE_CLOSE_MAX_ROUNDS == 5
    assert first_pass.CLOSE_VIRAL_FLOOR == 8.0
    assert first_pass._editorial_threshold() >= 8.0


def test_feedback_names_keep_and_lift_dimensions():
    text = vg.feedback_for("reel_1", {
        "overall": 8.2, "weakest": ["shareability"], "feedback": "sharper save",
        "scores": SCORES, "better_hook": "Read the jar.",
    }, 0)
    assert "hook: 9 [KEEP]" in text
    assert "curiosity_gap: 9.4 [KEEP]" in text
    assert "relatability: 8 [LIFT TO 9+]" in text
    assert "shareability: 7 [LIFT TO 9+]" in text
    assert "comment_trigger: 9 [KEEP]" in text
    assert "format_fit: 10 [KEEP]" in text
    assert "follow_cta: 6.5 [LIFT TO 9+]" in text
    assert text.index("hook: 9 [KEEP]") < text.index("shareability: 7 [LIFT TO 9+]")
    assert text.index("shareability: 7 [LIFT TO 9+]") < text.index("follow_cta: 6.5 [LIFT TO 9+]")
    assert "sharper save" in text


def test_rewrite_prompt_carries_the_breakdown_and_omits_it_without_scores():
    prompt = first_pass.rewrite_prompt(
        "BASE", "carousel", {"hook": "old"},
        {"stage": "viral", "editorial": 8.4, "viral": 8.2, "feedback": "lift share", "scores": SCORES},
        2,
    )
    assert "hook: 9 [KEEP]" in prompt
    assert "shareability: 7 [LIFT TO 9+]" in prompt
    assert "follow_cta: 6.5 [LIFT TO 9+]" in prompt
    assert "leave every [KEEP]" in prompt
    assert "BASE" in prompt and "lift share" in prompt
    bare = first_pass.rewrite_prompt(
        "BASE", "carousel", {"hook": "old"},
        {"stage": "viral", "editorial": 8.1, "viral": 7.0, "feedback": "hook generic"},
        1,
    )
    assert "[KEEP]" not in bare and "[LIFT TO 9+]" not in bare
    assert "lift the weakest dimensions to 9+" in bare


def test_missing_scores_do_not_invent_a_breakdown():
    text = vg.feedback_for(
        "reel_1", {"overall": 6.5, "weakest": ["hook"], "feedback": "weak open"}, 0,
    )
    assert "[KEEP]" not in text and "[LIFT TO 9+]" not in text
    assert IG_HANDLE in text
    assert vg.dimension_breakdown({}) == ""
    assert vg.dimension_breakdown({"scores": {"hook": "n/a"}}) == ""


def test_instagram_cta_stays_on_ig_targets():
    result = {"overall": 6.5, "weakest": ["hook"], "feedback": "weak open", "scores": SCORES}
    for label in IG:
        assert IG_HANDLE in vg.feedback_for(label, result, 0), label
        block = vg.hook_block(label)
        assert block and IG_HANDLE in block, label
        assert "Follow @purepantryprovisions" in vg.closing_cta(label)
        assert IG_HANDLE in vg.build_prompt(label, {"hook": "x"})


def test_non_ig_prompts_do_not_ask_for_the_instagram_handle():
    result = {"overall": 6.5, "weakest": ["hook"], "feedback": "weak open", "scores": SCORES}
    for label in NON_IG:
        feedback = vg.feedback_for(label, result, 0)
        block = vg.hook_block(label)
        assert block, label
        for text in (
            feedback, block, vg.closing_cta(label),
            vg.build_prompt(label, {"hook": "x"}), first_pass.rubric_block(label),
        ):
            assert IG_HANDLE not in text, label
    assert "Subscribe for the next coffee truth" in vg.feedback_for("yt_short", result, 0)
    assert "Subscribe for the next coffee truth" in vg.feedback_for("evening_yt_short", result, 0)
    assert "B2B" in vg.feedback_for("linkedin_post", result, 0)
    assert "reply prompt" in vg.feedback_for("threads_post", result, 0)
    assert "Pure Pantry Provisions page" in vg.feedback_for("facebook_post", result, 0)
    assert "Pure Pantry Provisions page" in vg.feedback_for("growth_reel_fb", result, 0)
    assert "p3online.in" in vg.feedback_for("blog_post", result, 0)


def test_scratch_and_evergreen_hints_drop_the_handle_off_instagram(monkeypatch):
    from content_generator.core.fallback_ladder import build_feedback, scratch_prompt, simple_format_hint

    monkeypatch.setattr(first_pass, "brief", lambda *a, **k: "")
    monkeypatch.setattr("content_generator.prompts.piece_craft.craft_block", lambda *a, **k: "")
    piece = {"featured_product": "Bold", "hook": "Read the jar"}
    for label in ("linkedin_post", "yt_short", "evening_yt_short", "threads_post",
                  "growth_reel_fb", "blog_post", "facebook_post"):
        prompt = scratch_prompt(label, piece, "below 9", 8.0, "BRAND")
        assert IG_HANDLE not in prompt, label
        assert IG_HANDLE not in simple_format_hint(label), label
        assert IG_HANDLE not in build_feedback("evergreen", "try again", 6, 1, label), label
    ig = scratch_prompt("reel_1", piece, "below 9", 8.0, "BRAND")
    assert "Follow @purepantryprovisions" in ig
    assert "Shop p3online.in" in ig
    assert IG_HANDLE in simple_format_hint("reel_1")
    assert IG_HANDLE in build_feedback("evergreen", "try again", 6, 1, "carousel")
    assert IG_HANDLE in build_feedback("evergreen", "try again", 6, 1)


def test_facebook_generation_prompts_do_not_ask_for_the_handle():
    from content_generator.prompts.evening_growth_reels import build_facebook_evening_growth
    from content_generator.prompts.facebook import build, native_contract

    assert IG_HANDLE not in build(("HOME", "morning cup"), "", 1)
    assert IG_HANDLE not in native_contract()
    night = build_facebook_evening_growth(1, "Bold")
    assert '"cta": "Follow @purepantryprovisions' not in night
    assert "Pure Pantry Provisions page" in night


def test_targets_cover_evening_short_and_facebook_reel():
    assert first_pass.TARGETS["evening_yt_short"] == ("evening_yt_short", None)
    assert first_pass.TARGETS["growth_reel_fb"] == ("growth_reel_fb", None)
    assert vg.format_for("evening_yt_short") == "yt_short"
    # main maps the Facebook reel onto reel mechanics; the platform stays Facebook.
    assert vg.format_for("growth_reel_fb") == "reel"
    assert vg.platform_for("evening_yt_short") == "youtube"
    assert vg.platform_for("growth_reel_fb") == "facebook"
    assert vg.platform_for("yt_short") == "youtube"
    assert vg.platform_for("reel_1") == "instagram"


def test_round_cap_boundaries():
    close = {"passed": False, "editorial": 8.0, "viral": 8.0}
    weak = {"passed": False, "editorial": 8.0, "viral": 7.99}
    editorial_miss = {"passed": False, "editorial": 7.99, "viral": 9.0}
    assert first_pass.is_close_viral_draft(close)
    assert not first_pass.is_close_viral_draft(weak)
    assert not first_pass.is_close_viral_draft(editorial_miss)
    assert first_pass.cap_for(close) == first_pass.FREE_CLOSE_MAX_ROUNDS == 5
    assert first_pass.cap_for(weak) == first_pass.FREE_MAX_ROUNDS == 3
    assert first_pass.cap_for(close, max_rounds=3) == 3
    assert vg.PASS_MARK == 9.0


def _run(monkeypatch, evaluator, **env):
    monkeypatch.setenv("FIRST_PASS_SELF_CRITIQUE", "true")
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(first_pass, "_editorial_threshold", lambda: 8.0)
    calls = {"n": 0}

    def call(prompt, label, tokens):
        calls["n"] += 1
        return {"v": calls["n"]}

    best, record = first_pass.generate("linkedin_post", "BASE", 40, call=call, evaluator=evaluator)
    return calls["n"], best, record


def test_weak_viral_stays_at_three_rounds(monkeypatch):
    def evaluator(label, draft):
        return {"passed": False, "stage": "viral", "editorial": 8.6, "viral": 7.9, "feedback": "far"}

    calls, _best, record = _run(monkeypatch, evaluator)
    assert record["rounds"] == 3
    assert calls == 3


def test_close_draft_gets_two_extra_rounds_and_stops_at_five(monkeypatch):
    def evaluator(label, draft):
        return {"passed": False, "stage": "viral", "editorial": 8.4, "viral": 8.2,
                "scores": SCORES, "feedback": "close"}

    calls, _best, record = _run(monkeypatch, evaluator)
    assert record["rounds"] == 5
    assert calls == 5
    assert first_pass.rounds() == first_pass.FREE_MAX_ROUNDS


def test_explicit_round_env_cannot_blanket_raise_the_free_cap(monkeypatch):
    monkeypatch.setenv("FIRST_PASS_ROUNDS", "6")
    assert first_pass.rounds() == first_pass.FREE_MAX_ROUNDS

    def evaluator(label, draft):
        return {"passed": False, "stage": "editorial", "editorial": 7.2, "viral": 8.8, "feedback": "editorial"}

    calls, _best, record = _run(monkeypatch, evaluator, FIRST_PASS_ROUNDS="6")
    assert record["rounds"] == 3
    assert calls == 3


def test_editorial_miss_does_not_earn_extra_rounds(monkeypatch):
    def evaluator(label, draft):
        return {"passed": False, "stage": "editorial", "editorial": 7.9, "viral": 8.6, "feedback": "story"}

    calls, _best, record = _run(monkeypatch, evaluator)
    assert record["rounds"] == 3
    assert calls == 3


def test_close_draft_can_pass_on_an_extra_round(monkeypatch):
    seen = {"n": 0}

    def evaluator(label, draft):
        seen["n"] += 1
        if seen["n"] < 4:
            return {"passed": False, "stage": "viral", "editorial": 8.5, "viral": 8.1,
                    "scores": SCORES, "feedback": "almost"}
        return {"passed": True, "stage": "viral", "editorial": 8.8, "viral": 9.1, "feedback": ""}

    calls, best, record = _run(monkeypatch, evaluator)
    assert record["passed"] is True
    assert record["rounds"] == 4
    assert calls == 4
    assert best["v"] == 4
    assert vg.PASS_MARK == 9.0


def test_explicit_max_rounds_is_not_extended(monkeypatch):
    monkeypatch.setenv("FIRST_PASS_SELF_CRITIQUE", "true")
    monkeypatch.setattr(first_pass, "_editorial_threshold", lambda: 8.0)
    calls = {"n": 0}

    def call(prompt, label, tokens):
        calls["n"] += 1
        return {"v": calls["n"]}

    def evaluator(label, draft):
        return {"passed": False, "stage": "viral", "editorial": 8.6, "viral": 8.4, "feedback": "close"}

    _best, record = first_pass.generate(
        "evening_yt_short", "B", 20, call=call, evaluator=evaluator, max_rounds=3,
    )
    assert record["rounds"] == 3
    assert calls["n"] == 3


def test_paid_primary_does_not_use_the_close_extension(monkeypatch):
    monkeypatch.setenv("XAI_API_KEY", "k")
    monkeypatch.setenv("FIRST_PASS_SELF_CRITIQUE", "true")
    close = {"passed": False, "editorial": 8.6, "viral": 8.4}
    # Paid default stays on DEFAULT_ROUNDS. The close-draft bump is free-stack only.
    assert first_pass.rounds() == first_pass.DEFAULT_ROUNDS == 3
    assert first_pass.cap_for(close) == 3
    monkeypatch.setenv("FIRST_PASS_ROUNDS", "99")
    assert first_pass.rounds() == first_pass.MAX_ROUNDS == 6
    assert first_pass.cap_for(close) == 6
    assert vg.PASS_MARK == 9.0


def test_linkedin_cta_uses_starter_pack_not_sample():
    follow = vg._native_follow("linkedin_post")
    closer = vg.closing_cta("linkedin_post")
    instruction = vg.native_cta_instruction("linkedin_post")
    for text in (follow, closer, instruction):
        assert "starter pack" in text
        assert "sample" not in text.lower()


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
