"""Per-dimension viral feedback, non-Instagram CTAs, and the close-draft round cap.

Editorial stays at or above 8.0. Viral stays at 9.0. Weak free-stack drafts stay
at 3 rewrite rounds. A draft that has already cleared editorial and is at or
above 8.0 on viral may take two more, 5 rounds total.
"""
from content_generator.core import first_pass, viral_gate as vg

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
    assert vg.format_for("growth_reel_fb") == "facebook_post"
    assert vg.platform_for("evening_yt_short") == "youtube"
    assert vg.platform_for("growth_reel_fb") == "facebook"
    assert vg.platform_for("yt_short") == "youtube"
    assert vg.platform_for("reel_1") == "instagram"


def test_round_cap_boundaries(monkeypatch):
    monkeypatch.setattr(first_pass, "_editorial_threshold", lambda: 8.0)
    close = {"passed": False, "editorial": 8.0, "viral": 8.0}
    weak = {"passed": False, "editorial": 8.0, "viral": 7.99}
    editorial_miss = {"passed": False, "editorial": 7.99, "viral": 9.0}
    assert first_pass._close_on_viral(close)
    assert not first_pass._close_on_viral(weak)
    assert not first_pass._close_on_viral(editorial_miss)
    assert not first_pass._close_on_viral({"passed": True, "editorial": 8.5, "viral": 8.5})
    assert first_pass.draft_round_cap(close, 3, extend=True) == 5
    assert first_pass.draft_round_cap(weak, 3, extend=True) == 3
    assert first_pass.draft_round_cap(close, 3, extend=False) == 3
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
    # Paid default stays on DEFAULT_ROUNDS. The close-draft bump is free-stack only.
    assert first_pass.rounds() == first_pass.DEFAULT_ROUNDS == 3
    assert first_pass.close_round_extension(first_pass.rounds(), explicit_cap=False) is False
    monkeypatch.setenv("FIRST_PASS_ROUNDS", "99")
    assert first_pass.rounds() == first_pass.MAX_ROUNDS == 6
    assert first_pass.close_round_extension(first_pass.rounds(), explicit_cap=False) is False
    assert vg.PASS_MARK == 9.0
