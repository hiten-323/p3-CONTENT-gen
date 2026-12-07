import datetime as dt
import json
import pytest
from unittest.mock import patch, MagicMock

from content_generator.prompts import linkedin as linkedin_prompt
from content_generator.publisher import linkedin as linkedin_pub
from content_generator.core import utm
from content_generator.core import distinctness
from content_generator.scheduler import retry_unposted
from content_generator.core.viral_gate import PASS_MARK as VIRAL_PASS_MARK
from content_generator.creative.visual_gate import AESTHETIC_PASS


def test_quality_gate_constants_unweakened():
    """Hard Rule 0: Never lower 8.0 visual/quality or 9.0 viral gates."""
    assert VIRAL_PASS_MARK == 9.0, "Viral gate PASS_MARK must stay strictly 9.0"
    assert AESTHETIC_PASS == 8.0, "Aesthetic gate pass mark must stay strictly 8.0"


def test_linkedin_prompt_constraints():
    """Verify LinkedIn prompt has tight hook (<=200 chars), body (120-200 words), <=3 tags, single B2B CTA."""
    prompt = linkedin_prompt.build(
        angle=("OFFICE_PANTRY", "Office coffee culture and real cost-per-cup economics"),
        avoid="",
        day=332
    )
    # Check hook constraint
    assert "maximum 200 characters" in prompt or "max 200 characters" in prompt
    # Check body length constraint
    assert "120–200 words" in prompt or "120-200 words" in prompt
    # Check hashtags <= 3
    tags = [t for t in linkedin_prompt.HASHTAG_SET.split() if t.startswith("#")]
    assert len(tags) <= 3, f"Expected <= 3 hashtags, got {len(tags)}"
    # Check B2B CTA constraint
    assert "@purepantryprovisions" not in prompt, "Instagram handle @purepantryprovisions must not be in LinkedIn prompt"
    assert "B2B" in prompt


def test_strip_external_links_from_body():
    """External links must be stripped from commentary text so LinkedIn algorithm does not penalize reach."""
    raw = (
        "Why office coffee tastes like burnt wood: water at 100°C destroys delicate aromatics.\n\n"
        "Check our shop at https://p3online.in/products/purica or read [here](https://p3online.in).\n\n"
        "Comment 'PANTRY' for samples."
    )
    cleaned = linkedin_pub.strip_external_links(raw)
    assert "https://p3online.in" not in cleaned
    assert "Why office coffee tastes like burnt wood" in cleaned
    assert "Comment 'PANTRY' for samples." in cleaned


def test_first_comment_posted_via_social_actions(monkeypatch):
    """When a post publishes, the dated UTM link must be posted as the first comment via REST socialActions."""
    posted_payloads = []

    def mock_post(url, headers=None, json=None, timeout=None):
        posted_payloads.append({"url": url, "json": json})
        resp = MagicMock()
        resp.status_code = 201
        resp.headers = {"x-restli-id": "urn:li:comment:(urn:li:share:12345,67890)"}
        resp.json.return_value = {"id": "urn:li:comment:67890"}
        return resp

    import requests
    monkeypatch.setattr(requests, "post", mock_post)
    monkeypatch.setattr(linkedin_pub, "get_access_token", lambda *args, **kwargs: "mock_tok")
    monkeypatch.setenv("LI_AUTHOR_URN", "urn:li:person:hiten123")

    res = linkedin_pub._post_first_comment("urn:li:share:12345", "Explore jars: https://p3online.in?utm_source=linkedin")
    assert res["success"] is True
    assert res["comment_id"] is not None
    assert len(posted_payloads) == 1
    assert "socialActions/urn%3Ali%3Ashare%3A12345/comments" in posted_payloads[0]["url"]
    assert posted_payloads[0]["json"]["actor"] == "urn:li:person:hiten123"
    assert "Explore jars:" in posted_payloads[0]["json"]["message"]["text"]


def test_dynamic_dated_utm_campaign():
    """core/utm.py must generate dynamic dated campaigns (e.g. li_20261129_office_pantry) instead of static 202610."""
    camp = utm.default_campaign("linkedin", date="2026-11-29", angle="OFFICE_PANTRY_ECONOMICS")
    assert camp.startswith("li_20261129_office_pantry")

    tagged = utm.tag_url("https://p3online.in/products", source="linkedin")
    assert "utm_source=linkedin" in tagged
    assert "utm_campaign=202610" not in tagged
    assert "utm_campaign=li_" in tagged


def test_linkedin_b2b_posting_window():
    """LinkedIn retries must be restricted to optimal weekday B2B window (08:00 - 10:30 IST)."""
    # Tuesday at 09:15 IST -> In window
    tue_9am = dt.datetime(2026, 11, 24, 9, 15)
    assert retry_unposted.linkedin_window_open(tue_9am) is True

    # Tuesday at 15:45 IST -> Outside window
    tue_3pm = dt.datetime(2026, 11, 24, 15, 45)
    assert retry_unposted.linkedin_window_open(tue_3pm) is False

    # Sunday at 09:00 IST -> Weekend (outside window)
    sun_9am = dt.datetime(2026, 11, 29, 9, 0)
    assert retry_unposted.linkedin_window_open(sun_9am) is False

    # unposted_targets respects the window
    records = []
    # When window open: linkedin should be in unposted_targets (if hour >= 6)
    targets_open = retry_unposted.unposted_targets(records, now_hour=9, now_ist=tue_9am)
    assert "linkedin" in targets_open

    # When window closed: linkedin must NOT be in unposted_targets
    targets_closed = retry_unposted.unposted_targets(records, now_hour=15, now_ist=tue_3pm)
    assert "linkedin" not in targets_closed


def test_founder_narrative_premise_distinctness():
    """7-day semantic premise lock prevents repeating 'pilot batch / walked away / copacker' founder stories."""
    concept = distinctness.concept("We rejected an aroma-enhancer sample last October when our pilot batch failed...")
    assert concept == "founder_narrative"

    content = {
        "linkedin_post": {
            "hook": "We walked away from a contract when the co-packer refused pure Arabica...",
            "body": "Office coffee deserves better.",
        }
    }
    history = [
        {
            "surface": "linkedin",
            "label": "linkedin_post",
            "date": "2026-11-26",
            "hook": "Last October our pilot batch failed because a co-packer refused...",
            "concept": "founder_narrative",
            "opener": "last october our pilot",
        }
    ]
    collisions = distinctness.find_collisions(content, history)
    assert any(c["label"] == "linkedin_post" and "founder narrative premise" in c["reason"] for c in collisions)


def test_first_comment_link_satisfies_brand_validator():
    """Moving the UTM link into the first comment must not fail the website check."""
    from content_generator.core.brand_validator import validate_asset
    piece = {
        "angle": "OFFICE_PANTRY",
        "hook": "Six jars in the office pantry. One honest label each.",
        "body": "Purity Beans keeps one ingredient line per jar: pure coffee in Bold, Purica, Purista and Prima. " * 4,
        "brand_bridge": "Purity Beans: glass jars, honest labels, no fillers.",
        "cta": "Comment 'PANTRY' or DM us for a B2B office sample pack.",
    }
    ok, issues = validate_asset("linkedin_post", piece, None)
    assert "Missing website reference" not in issues
    text = linkedin_pub.first_comment_text({"date": "2026-12-01", "linkedin_post": piece})
    assert "utm_source=linkedin" in text and "utm_medium=" in text and "utm_campaign=li_20261201" in text


def test_b2b_8020_and_factory_rules():
    from content_generator.core.product_truth import product_truth_findings as findings
    assert findings("Our B2B Ultra Blend 1kg catalogue pack is 80% Arabica and 20% chicory.", featured="Ultra Blend") == []
    # Since 2026-12-07 retail and B2B Ultra Blend are both 80:20; the old 70/30 is now wrong.
    assert findings("Ultra Blend is 80% Arabica and 20% chicory.", featured="Ultra Blend") == []
    assert findings("Ultra Blend is 70% coffee and 30% chicory.", featured="Ultra Blend")
    assert findings("Retail Ultra Blend is 80% Arabica and 20% chicory.", featured="Ultra Blend") == []
    assert findings("Bulk office supply at factory rates.") == []
    assert findings("Shipped from our factory in Punjab.")
    assert findings("100% pure Arabica for your office.")


def test_no_unverified_per_cup_ranges_in_prompt():
    prompt = linkedin_prompt.build(angle=("OFFICE_PANTRY", "pantry economics"), avoid="", day=1)
    assert "₹8–12" not in prompt and "8–12 per cup" not in prompt
    assert "Ultra Blend 100g at ₹309" in prompt


def test_linkedin_retry_window_only_when_time_given():
    import datetime as dt
    from content_generator.scheduler import retry_unposted as RU
    assert "linkedin" in RU.unposted_targets([], 8)
    saturday = dt.datetime(2026, 12, 5, 9, 0)
    assert "linkedin" not in RU.unposted_targets([], 9, saturday)
    tuesday = dt.datetime(2026, 12, 1, 9, 0)
    assert "linkedin" in RU.unposted_targets([], 9, tuesday)
