"""Reject invented first-person purchase stories and unverified packaging claims."""

import pytest


@pytest.mark.parametrize("text", [
    "I paid ₹559 for a 'Pure Arabica' jar.",
    "I bought a premium coffee jar yesterday.",
    "I picked up another coffee tin last week.",
    "I turned the jar over and checked the label.",
])
def test_first_person_purchase_stories_are_blocked(text):
    from content_generator.core.anecdote_knock import findings
    from content_generator.core.publish_truth_gate import anecdote_knock_issues

    assert findings(text), text
    assert anecdote_knock_issues(text), text


@pytest.mark.parametrize("claim", [
    "Purica comes in a lead-free glass jar.",
    "Our coffee is packed in a glass jar.",
    "Lead-free glass packaging for every jar.",
])
def test_unverified_glass_and_lead_free_claims_are_blocked(claim):
    from content_generator.core.product_truth import product_truth_findings

    assert any("packaging claim" in row["reason"] for row in product_truth_findings(claim, featured="purica")), claim


def test_confirmed_plastic_jar_wording_is_allowed():
    from content_generator.core.product_truth import product_truth_findings

    assert product_truth_findings("Purica is packed in a plastic jar.", featured="purica") == []


def test_ultra_blend_chicory_disclosure_remains_allowed():
    from content_generator.core.anecdote_knock import findings

    assert findings("Ultra Blend is 80% Arabica and 20% chicory.") == []
