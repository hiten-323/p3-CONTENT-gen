"""Weekly honest-review format (owner-approved 2027-01-02).

Wednesday only; other days unchanged. Founder voice, one strength plus
one honest limitation, verified MRP from facts.SKU_MRP, AI disclosure,
exactly one CTA, 3-5 hashtags, no fake customer testimonial, packaging
wording rules still enforced by facts.validate_text.
"""
from datetime import date, timedelta

from engine_v2 import adapters, facts
from engine_v2.cli import _select_idea
from engine_v2.core import hook_similarity
from engine_v2.honest_review import (DISCLOSURE, honest_review_idea,
                                     is_honest_review_day)
from engine_v2.weekly import plan_week

WED = date(2027, 1, 6)


def test_wednesday_selects_honest_review_other_days_do_not():
    assert WED.weekday() == 2
    assert is_honest_review_day(WED)
    idea = honest_review_idea(WED)
    assert idea is not None
    assert idea.idea_id.startswith("honest-review-")
    assert idea.hook.startswith("Honest review:")
    assert "kiske liye hai, kiske liye nahi?" in idea.hook
    for offset in range(1, 7):
        day = WED + timedelta(days=offset)
        assert honest_review_idea(day) is None
        chosen, source, _ = _select_idea(day, [], {"samples": {}})
        assert source != "honest_review_weekly"
        assert not chosen.idea_id.startswith("honest-review-")


def test_daily_selection_uses_honest_review_on_wednesday():
    chosen, source, _ = _select_idea(WED, [], {"samples": {}})
    assert source == "honest_review_weekly"
    assert chosen.idea_id.startswith("honest-review-")


def test_rotation_covers_five_skus_with_fact_bank_mrp():
    seen = []
    for week in range(5):
        idea = honest_review_idea(WED + timedelta(days=7 * week))
        sku = next(s for s in facts.SKU_MRP if s in idea.hook)
        seen.append(sku)
        assert f"{sku} 100g ka MRP ₹{facts.SKU_MRP[sku][100]} hai." in idea.body
        assert "738" not in idea.body  # sample Duo price is not evergreen
    assert sorted(seen) == sorted(facts.SKU_MRP)


def test_every_platform_piece_passes_gate_with_disclosure_one_cta_hashtags():
    for week in range(5):
        idea = honest_review_idea(WED + timedelta(days=7 * week))
        for platform in adapters.PLATFORMS:
            text = adapters.adapt(platform, idea.hook, idea.body)
            assert facts.validate_text(text) == [], (platform, text)
            assert DISCLOSURE in text
            assert 3 <= text.count("#") <= 5
            ctas = text.count("comment LINK") + text.count("utm_campaign=daily_content")
            assert ctas == 1, (platform, text)


def test_fake_customer_testimonial_is_held_by_gate():
    for text in ("Maine try kiya, best hai!",
                 "I tried it and loved this coffee.",
                 "Customer review: sabko pasand aaya."):
        rules = {v.rule for v in facts.validate_text(text)}
        assert "invented_anecdote" in rules, text


def test_packaging_wording_rules_still_enforced():
    # Tin SKU called a jar, and jar SKU called a tin, both held.
    assert facts.validate_text("Purica comes in a glass jar.")
    assert facts.validate_text("Bold comes in a premium tin.")
    # The honest-review copy itself is packaging-correct every week.
    for week in range(5):
        idea = honest_review_idea(WED + timedelta(days=7 * week))
        assert facts.validate_text(f"{idea.hook}\n\n{idea.body}") == []


def test_weekly_hooks_do_not_trip_30_day_dedup():
    hooks = [honest_review_idea(WED + timedelta(days=7 * w)).hook
             for w in range(5)]
    for i, hook in enumerate(hooks):
        for other in hooks[i + 1:]:
            assert hook_similarity(hook, other) < 0.8


def test_plan_week_marks_wednesday_honest_review():
    plans = plan_week(date(2027, 1, 4))  # Monday
    wed = plans[2]
    assert wed.day == WED
    assert wed.pillar == "honest_review"
    assert wed.idea.idea_id.startswith("honest-review-")
    for plan in plans:
        if plan.day != WED:
            assert plan.pillar != "honest_review"
