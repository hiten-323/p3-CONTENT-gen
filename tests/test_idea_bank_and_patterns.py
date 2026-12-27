"""Idea bank stays coffee/trade copy, and pattern labels ignore brand names."""
from datetime import date

from engine_v2 import facts
from engine_v2.adapters import PLATFORMS, adapt
from engine_v2.cli import _select_idea
from engine_v2.ideas import _BANK, all_fallback_ideas
from engine_v2.learning import classify_pattern


def test_internal_engine_idea_is_retired_and_replacement_is_coffee_copy():
    hooks = [hook for hook, _body in _BANK]
    bodies = [body for _hook, body in _BANK]
    assert "One core idea, five native versions." not in hooks
    assert not any("every platform" in body.lower() for body in bodies)
    assert not any("native versions" in hook.lower() for hook in hooks)
    hook, body = _BANK[8]
    assert hook == "The label should name the coffee and the process."
    assert "Bold is pure instant agglomerated coffee." in body
    assert "Its ingredient is Robusta." in body
    assert "Purica is freeze-dried gourmet Arabica." in body
    idea = next(i for i in all_fallback_ideas(date(2026, 12, 26)) if i.idea_id == "fallback-08")
    assert idea.hook == hook
    for platform in PLATFORMS:
        text = adapt(platform, idea.hook, idea.body)
        assert facts.validate_text(text) == [], platform
        assert "native versions" not in text.lower()


def test_trade_invite_stays_in_the_bank():
    hook, body = _BANK[9]
    assert hook == "Distributors and retailers, the door is open."
    assert "Distributor and retailer enquiries are invited by DM." in body


def test_27_dec_selection_after_tin_packaging_bank_update():
    history = [
        "Chicory is not hidden when the ratio is printed.",
        "Gourmet on a jar should still explain itself.",
        "One core idea, five native versions.",
    ]
    idea, source, meta = _select_idea(date(2026, 12, 27), history, {"samples": {}})
    assert source == "fallback_bank"
    assert idea.idea_id == "fallback-33"
    assert idea.hook == "Purica in a premium tin, process on the label."
    assert meta["steered"] is False


def test_brand_name_does_not_classify_as_coffee_contrast():
    assert classify_pattern(
        "One core idea, five native versions.",
        "Purity Beans by Pure Pantry Provisions is sold via p3online.in. "
        "The same honest label should read clearly on every platform.",
    ) != "coffee_contrast"
    assert classify_pattern(
        "Distributors and retailers, the door is open.",
        "Distributor and retailer enquiries are invited by DM. "
        "Ask about the five Purity Beans jars and their labels.",
    ) == "b2b_trade"


def test_affiliate_copy_is_not_labelled_process_reveal():
    assert classify_pattern(
        "Share coffee you can actually explain.",
        "Customers save 15% with a creator code and creators earn 10% "
        "commission on net delivered orders across Purity Beans instant and "
        "freeze-dried packs at p3online.in.",
    ) == "affiliate_math"


def test_store_link_does_not_turn_a_label_idea_into_trade():
    assert classify_pattern(
        "Five questions answered on one jar back.",
        "Coffee type, freeze-dried vs agglomerated process, blend ratio, "
        "and store link at p3online.in are all visible before checkout.",
    ) == "ratio_truth"
