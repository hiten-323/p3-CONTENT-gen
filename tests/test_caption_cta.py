"""Caption CTA restore (2026-12-25): exactly one truthful CTA per platform."""
from datetime import date

from engine_v2 import facts, ideas
from engine_v2.adapters import NATIVE_CLOSERS, PLATFORMS, PLATFORM_CTAS, adapt
from engine_v2.core import ShadowEngine

HOOK = "Chicory is not hidden when the ratio is printed."
BODY = "Ultra Blend is 80% Arabica and 20% chicory."


def test_every_platform_caption_has_exactly_one_cta_without_variant():
    # variant="" is production state until 30 eligible samples/platform.
    for platform in PLATFORMS:
        text = adapt(platform, HOOK, BODY)
        assert text.count(PLATFORM_CTAS[platform]) == 1, platform
        assert facts.validate_text(text) == [], platform


def test_cta_wording_is_truthful_and_platform_native():
    assert "comment CATALOGUE" in adapt("instagram", HOOK, BODY)
    assert "comment CATALOGUE" in adapt("linkedin", HOOK, BODY)
    for platform, source in (("facebook", "facebook"), ("threads", "threads"),
                             ("youtube_shorts", "youtube")):
        text = adapt(platform, HOOK, BODY)
        assert f"https://www.p3online.in/?utm_source={source}" in text
        assert "utm_medium=organic_social" in text
        assert "utm_campaign=daily_content" in text
    for cta in PLATFORM_CTAS.values():
        assert "earn" not in cta.lower() and "%" not in cta


def test_learned_cta_closers_do_not_create_a_second_cta():
    for platform in PLATFORMS:
        for variant in ("save_ratio", "b2b_dm", "question", "choice_debate"):
            text = adapt(platform, HOOK, BODY, variant=variant)
            assert text.count(PLATFORM_CTAS[platform]) == 1, (platform, variant)
            assert "Save this" not in text and "DM" not in text, (platform, variant)
            assert facts.validate_text(text) == [], (platform, variant)


def test_threads_clip_never_cuts_cta():
    text = adapt("threads", HOOK, " ".join(["coffee"] * 300))
    assert len(text) <= 500
    assert text.endswith(PLATFORM_CTAS["threads"])


def test_cta_not_duplicated_when_body_already_has_one():
    body = BODY + " Cafes and retailers: comment CATALOGUE for details."
    assert adapt("instagram", HOOK, body).count("CATALOGUE") == 1


def test_all_fallback_ideas_pass_safety_gate_with_cta():
    for idea in ideas.all_fallback_ideas(date(2026, 12, 26)):
        for platform in PLATFORMS:
            for variant in ("", *NATIVE_CLOSERS[platform]):
                text = adapt(platform, idea.hook, idea.body, variant=variant)
                assert facts.validate_text(text) == [], (platform, variant, idea.idea_id)
                assert PLATFORM_CTAS[platform] in text


def test_daily_pack_one_piece_per_platform_with_cta_and_holds_unchanged():
    idea = ideas.all_fallback_ideas(date(2026, 12, 26))[0]
    pack = ShadowEngine().build_pack(
        date(2026, 12, 26), idea, pause_config={"paused": False}, env={},
        platform_health={"threads": "auth_held", "youtube_shorts": "auth_held"})
    assert set(pack.pieces) == set(PLATFORMS)
    for platform, piece in pack.pieces.items():
        assert PLATFORM_CTAS[platform] in piece.text, platform
    assert pack.pieces["threads"].state.value == "held"
    assert pack.pieces["youtube_shorts"].state.value == "held"
    assert pack.pieces["instagram"].state.value == "scheduled"
