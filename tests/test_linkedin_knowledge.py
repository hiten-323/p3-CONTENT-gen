"""Tests for dedicated LinkedIn knowledge & brand awareness generation and publishing."""
from content_generator.prompts import linkedin
from content_generator.publisher.linkedin import _extract_post_text
from content_generator.rotation import LINKEDIN_ANGLES, WEBSITE_URL


def test_linkedin_angles_cover_coffee_science_and_knowledge():
    labels = [angle[0] for angle in LINKEDIN_ANGLES]
    assert "FREEZE-DRIED VS SPRAY-DRIED" in labels
    assert "ARABICA VS ROBUSTA BOTANY" in labels
    assert "BREWING THERMODYNAMICS" in labels
    assert "THE 80/20 MILK COFFEE TRADITION" in labels
    assert "CAFFEINE CHRONOBIOLOGY" in labels
    assert "CORPORATE PANTRY ROI" in labels


def test_linkedin_prompt_builds_b2b_structure():
    angle = ("BREWING THERMODYNAMICS", "80C vs 100C water")
    prompt = linkedin.build(angle, "AVOID REPETITION", day=10)
    assert "B2B PANTRY & OFFICE COFFEE PILLARS" in prompt
    assert "Hiten Jain, Founder of Pure Pantry Provisions" in prompt
    assert "Purity Beans" in prompt
    assert "Purica and Purista are freeze-dried; Bold and Prima are agglomerated" in prompt
    # Links live only in the first comment.
    assert "Do NOT include external URLs" in prompt
    # Verified per-cup fact only; no invented ranges.
    assert "₹309" in prompt and "66 cups" in prompt
    import re
    assert not re.search(r"₹\s*\d+\s*[–-]\s*\d+", prompt)  # no ₹ ranges
    assert "8–12" not in prompt and "8-12" not in prompt
    # Founder rule 30 Nov 2026: B2B 1kg is 80/20, retail 80/20, never pure.
    assert "80% Arabica and 20% chicory" in prompt and "80% Arabica and 20% chicory" in prompt
    assert "Never call Ultra Blend pure" in prompt
    lowered = prompt.lower()
    for banned in ("burning beans", "what bean", "adenosine", "2 pm office crash", "wellness"):
        assert banned not in lowered


def test_extract_post_text_includes_all_structured_elements():
    piece = {
        "hook": "Why pouring 100°C boiling water destroys your morning coffee.",
        "body": "Coffee extraction is basic thermodynamics. Water at 100°C scorches delicate chlorogenic acids and draws out astringent bitter tannins. When you brew at 80°C to 85°C, natural bean sweetness surfaces without sugar.",
        "brand_bridge": "That is why Purity Beans freeze-dries pure Arabica and Robusta beans at -40°C — so the cup you drink at your desk retains volatile aromatics intact.",
        "closing_question": "What temperature do you typically brew your coffee at work?",
        "cta": f"Upgrade your daily desk ritual with pure coffee at {WEBSITE_URL}",
        "hashtags": "#CoffeeKnowledge #FoodScience #PurityBeans",
    }
    extracted = _extract_post_text({"linkedin_post": piece})
    assert piece["hook"] in extracted
    assert piece["body"] in extracted
    assert piece["brand_bridge"] in extracted
    assert piece["closing_question"] in extracted
    assert piece["cta"] in extracted
    assert piece["hashtags"] in extracted
    assert len(extracted) <= 3000
