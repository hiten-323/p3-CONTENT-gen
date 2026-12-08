"""Sourced coffee-science pillar (owner, Hiten, 8 Dec 2026)."""
import datetime as dt

import pytest

from content_generator.core import coffee_science as cs

TUE = "2026-12-08"   # science day
FRI = "2026-12-11"   # science day
WED = "2026-12-09"   # not a science day

SVILAAS = ("Source: Svilaas A, Sakhi AK, Andersen LF, et al. Intakes of antioxidants in coffee, wine, and "
           "vegetables are correlated with plasma carotenoids in humans. J Nutr. 2004;134(3):562-567.")
EFSA = ("Source: EFSA NDA Panel, Scientific Opinion on caffeine and increased alertness and attention, "
        "EFSA Journal 2011;9(4):2054.")


def _piece(caption, **extra):
    p = {"caption": caption, "comment_trigger": "Comment SCIENCE.", "save_trigger": "Save this.",
         "share_trigger": "Share this.", "hashtags": "#Coffee"}
    p.update(extra)
    return p


SOURCED = _piece(
    "Coffee and antioxidants: what does the research say?\n\n"
    "In a Norwegian dietary study, coffee was the single greatest contributor to total antioxidant intake, "
    "ahead of fruits, tea and vegetables.\n\n" + SVILAAS + "\n\n"
    "Purity Beans. Follow @purepantryprovisions for more coffee lessons.\n\n#Coffee #CoffeeScience")
UNSOURCED = _piece(
    "Coffee and antioxidants: what does the research say?\n\n"
    "Coffee was the single greatest contributor to total antioxidant intake.\n\n"
    "Follow @purepantryprovisions.\n\n#Coffee")


def test_pillar_rotates_twice_a_week_on_one_asset_only():
    start = dt.date(2026, 12, 7)  # Monday
    hits = []
    for i in range(7):
        d = start + dt.timedelta(days=i)
        for label in ("instagram_post", "carousel", "reel_1", "growth_reel", "facebook_post",
                      "threads_post", "linkedin_post", "stories", "yt_short", "growth_reel_fb"):
            if cs.is_science_piece(label, d):
                hits.append((d.strftime("%a"), label))
    assert hits == [("Tue", "instagram_post"), ("Fri", "instagram_post")]


def test_topics_rotate_across_science_days():
    days = [dt.date(2026, 12, 8) + dt.timedelta(days=k) for k in (0, 3, 7, 10, 14, 17)]
    topics = [cs.topic_for(d)["id"] for d in days]
    assert len(set(topics)) == 3
    assert all(a != b for a, b in zip(topics, topics[1:]))


def test_science_piece_without_source_is_held():
    reason = cs.hold_reason(UNSOURCED, "instagram_post", TUE)
    assert reason.startswith("coffee science: missing source")


def test_science_piece_with_credible_source_passes():
    assert cs.findings(SOURCED, "instagram_post", TUE) == []
    efsa = _piece("Caffeine and alertness.\n\nEFSA's panel concluded that a cause and effect relationship has "
                  "been established between the consumption of caffeine and increased alertness.\n\n"
                  + EFSA + "\n\n#Coffee")
    assert cs.findings(efsa, "instagram_post", FRI) == []


def test_non_credible_source_line_is_held():
    p = _piece("Coffee has antioxidants.\n\nSource: a coffee blog I read\n\n#Coffee")
    assert "credible source" in cs.hold_reason(p, "instagram_post", TUE)


def test_non_science_day_or_other_asset_is_not_checked():
    assert cs.findings(UNSOURCED, "instagram_post", WED) == []
    assert cs.findings(UNSOURCED, "carousel", TUE) == []


def test_product_health_claim_is_held_even_with_source():
    p = _piece("Purica is packed with caffeine that boosts your alertness.\n\n" + EFSA + "\n\n#Coffee")
    hits = cs.findings(p, "instagram_post", FRI)
    assert any("health claim about a Purity Beans product" in h for h in hits)


@pytest.mark.parametrize("bad", [
    "Coffee prevents disease.",
    "Coffee helps with weight loss.",
    "Coffee is a natural detox.",
    "Doctors say coffee cures fatigue.",
])
def test_disease_weightloss_detox_medical_claims_held_even_with_source(bad):
    p = _piece(bad + "\n\n" + SVILAAS + "\n\n#Coffee")
    assert any("even with a source" in h for h in cs.findings(p, "instagram_post", TUE))


def test_source_on_screen_or_as_last_caption_line_is_held():
    on_image = dict(SOURCED, image_hook="Source: EFSA 2011")
    assert any("source on screen" in h for h in cs.findings(on_image, "instagram_post", TUE))
    last_line = _piece("Coffee and antioxidants.\n\n" + SVILAAS)
    assert any("source on screen" in h for h in cs.findings(last_line, "instagram_post", TUE))


def test_source_url_in_caption_is_held():
    p = _piece("Caffeine and alertness.\n\nSource: https://www.efsa.europa.eu/en/topics/topic/caffeine\n\n#Coffee")
    assert any("not as a URL" in h for h in cs.findings(p, "instagram_post", TUE))


def test_prompt_block_only_on_science_days_and_has_no_percent_literal():
    block = cs.prompt_block("instagram_post", TUE)
    assert "COFFEE-SCIENCE PILLAR" in block and "Source:" in block
    assert "CAPTION" in block and "Never put a source, citation or URL on the image" in block
    assert "100%" not in block
    assert cs.prompt_block("instagram_post", WED) == ""
    assert cs.prompt_block("carousel", TUE) == ""


def test_bank_facts_pass_existing_truth_and_honesty_screens():
    from content_generator.core.product_truth import product_truth_findings
    from content_generator.core.viral_gate import honesty_issues
    from content_generator.core.claim_verifier import verify_claims
    for t in cs.TOPICS:
        text = "\n".join(t["facts"]) + "\n" + t["citation"]
        assert product_truth_findings(text) == [], t["id"]
        assert honesty_issues({"caption": text}) == [], t["id"]
        assert verify_claims(text) == [], t["id"]


def test_editorial_gate_holds_unsourced_science_piece(monkeypatch):
    from content_generator.core import editorial_engine
    # Earlier growth gates in asset_gate_reason can reject a stub first; stub them so the
    # science check is what decides.
    for name in ("ladder_block", "viral_block"):
        monkeypatch.setattr("content_generator.core.publish_bar." + name, lambda *a, **k: "")
    monkeypatch.setattr("content_generator.core.content_contract.shareability", lambda *a, **k: {"passes": True, "score": 100, "reasons": []})
    asset_gate_reason = editorial_engine.asset_gate_reason
    content = {"date": TUE, "instagram_post": UNSOURCED}
    assert "coffee science" in asset_gate_reason(content, "instagram_post", UNSOURCED)
    content_ok = {"date": TUE, "instagram_post": SOURCED}
    assert "coffee science" not in asset_gate_reason(content_ok, "instagram_post", SOURCED)
    wed = {"date": WED, "instagram_post": UNSOURCED}
    assert "coffee science" not in asset_gate_reason(wed, "instagram_post", UNSOURCED)


def test_publish_gate_holds_unsourced_science_on_instagram_post(monkeypatch):
    from content_generator.core import publish_truth_gate
    content = {"date": TUE, "instagram_post": UNSOURCED}
    res = publish_truth_gate.check(content, "instagram", "morning", asset="instagram_post")
    assert not res["allowed"]
    assert any("coffee science: missing source" in i for i in res["issues"])
    ok = publish_truth_gate.check({"date": TUE, "instagram_post": SOURCED}, "instagram", "morning",
                                  asset="instagram_post")
    assert not any("coffee science" in i for i in ok["issues"])
    # Same unsourced text on a non-science day, or as the carousel, is untouched.
    assert not any("coffee science" in i for i in publish_truth_gate.check(
        {"date": WED, "instagram_post": UNSOURCED}, "instagram", "morning", asset="instagram_post")["issues"])
    assert not any("coffee science" in i for i in publish_truth_gate.check(
        {"date": TUE, "carousel": UNSOURCED}, "instagram", "morning", asset="carousel")["issues"])


def test_pillar_can_be_switched_off(monkeypatch):
    monkeypatch.setenv("COFFEE_SCIENCE_PILLAR", "0")
    assert cs.findings(UNSOURCED, "instagram_post", TUE) == []


def test_publish_gate_checks_exact_outbound_text_for_source():
    from content_generator.core import publish_truth_gate
    stored = dict(SOURCED)
    sent_without_source = SOURCED["caption"].replace(SVILAAS, "")
    res = publish_truth_gate.check({"date": TUE, "instagram_post": stored}, "instagram", "morning",
                                   asset="instagram_post", posted_text=sent_without_source)
    assert not res["allowed"]
    assert any("coffee science: missing source" in i for i in res["issues"])


def test_evergreen_fallback_instagram_post_is_not_a_science_piece():
    evergreen = dict(UNSOURCED, source="evergreen_template")
    assert cs.findings(evergreen, "instagram_post", TUE) == []
    from content_generator.core import publish_truth_gate
    res = publish_truth_gate.check({"date": TUE, "instagram_post": evergreen}, "instagram", "morning",
                                   asset="instagram_post")
    assert not any("coffee science" in i for i in res["issues"])
