"""Chicory-filler attacks fail on an Ultra Blend day and repair to 80/20."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_hidden_chicory_fillers_fail_product_truth_on_ultra_blend_day():
    from content_generator.core.product_truth import product_truth_findings

    spoken = "You might be drinking hidden chicory fillers."
    flagged = product_truth_findings(spoken, featured="Ultra Blend")
    assert flagged
    assert any("anti-chicory" in item["reason"] for item in flagged)
    for phrase in (
        "hidden chicory fillers",
        "chicory fillers",
        "chicory filler",
        "chicory root fillers",
        "hidden chicory roots",
    ):
        assert product_truth_findings(phrase, featured="Ultra Blend"), phrase
    assert product_truth_findings("Ultra Blend is 80% Arabica and 20% chicory.") == []
    assert product_truth_findings(spoken, featured="Bold") == []
    joined = (
        "You might be drinking hidden chicory fillers. "
        "Ultra Blend is 80% Arabica and 20% chicory."
    )
    assert product_truth_findings(joined)


def test_yt_short_hidden_chicory_fillers_are_repaired_to_seventy_thirty():
    from content_generator.core.product_truth import repair_content
    from scripts.repair_chicory_day import remaining_findings

    reveal = (
        "Purity Beans Ultra Blend combines 80% Arabica with 20% chicory "
        "for a smooth everyday cup."
    )
    payload = {
        "date": "2026-10-12",
        "featured_product": "Ultra Blend",
        "yt_short": {
            "product": "Ultra Blend",
            "scenes": [
                {
                    "spoken": (
                        "Why does your morning coffee turn bitter before noon? "
                        "You might be drinking hidden chicory fillers."
                    ),
                },
                {"spoken": "Commercial jars often hide behind vague labels."},
                {"spoken": reveal},
            ],
        },
    }
    assert remaining_findings(payload)
    repaired = repair_content(payload)
    assert remaining_findings(repaired) == []
    scene0 = repaired["yt_short"]["scenes"][0]["spoken"]
    assert "hidden chicory" not in scene0.lower()
    assert "filler" not in scene0.lower()
    assert "80% Arabica" in scene0
    assert "20% chicory" in scene0
    assert repaired["yt_short"]["scenes"][2]["spoken"] == reveal


def test_negated_zero_chicory_is_not_rewritten_to_the_blend_ratio():
    from content_generator.core.product_truth import repair_text

    denial = "Do not call Ultra Blend zero chicory."
    assert repair_text(denial, chicory_scope=True) == denial
    never = "Notice that Ultra Blend is never called zero chicory or no chicory."
    assert repair_text(never, chicory_scope=True) == never
    assert (
        repair_text("Ultra Blend is zero chicory.", chicory_scope=True)
        == "Ultra Blend is 20% chicory."
    )


def test_committed_2026_10_12_yt_short_scene_is_honest():
    from scripts.repair_chicory_day import remaining_findings

    data = json.loads((ROOT / "output" / "content_2026-10-12.json").read_text(encoding="utf-8"))
    spoken = data["yt_short"]["scenes"][0]["spoken"]
    assert spoken == (
        "Why does your morning coffee turn bitter before noon? "
        "Ultra Blend is 70% coffee and 30% chicory."
    )
    reveal = data["yt_short"]["scenes"][2]["spoken"]
    assert "70%" in reveal and "30% chicory" in reveal
    blob = json.dumps(data).lower()
    assert "hidden chicory" not in blob
    assert "chicory filler" not in blob
    # This pack was published before the FSSAI '100%' and Bold bean-variety
    # rules (2026-10-14); this test only guards its chicory honesty.
    later_rules = (
        "FSSAI", "Bold is pure coffee", "not Robusta", "Never call Ultra Blend 'pure'",
        "Rs 18", "Per-cup", "freeze-dry", "agglomerat", "granule process", "no process claim", "single-origin",
        # The UTM link rule (2026-11-14) also postdates this pack.
        # So do the founder hard bans on fresh and bean-based wording (2026-11-14).
        "published links require utm_source", "fresh/freshly made", "bean-based wording",
        # "hides chicory" / "chicory disguised" / "30% filler" detectors postdate this pack.
        "anti-chicory attack is not allowed when Ultra Blend",
        # Ultra Blend became 80:20 Arabica:chicory on 2026-12-07; this pack states the old 70/30.
        "Ultra Blend is 80% Arabica and 20% chicory", "Ultra Blend is 20% chicory",
        "chicory is 0% on the pure jars and 20% only in Ultra Blend",
        # Only the live selling price counts as a price (9 Dec 2026); this old pack states Shopify
        # compare-at figures (e.g. 319), which are no longer allowed amounts.
        "Shopify price truth",
    )
    assert [f for f in remaining_findings(data)
            if not any(r in str(f) for r in later_rules)] == []


def test_repair_script_documents_2026_10_12_write():
    text = (ROOT / "scripts" / "repair_chicory_day.py").read_text(encoding="utf-8")
    workflow = (ROOT / ".github" / "workflows" / "repair-chicory-day.yml").read_text(encoding="utf-8")
    assert "python scripts/repair_chicory_day.py --date 2026-10-12 --dry-run" in text
    assert "python scripts/repair_chicory_day.py --date 2026-10-12 --write" in text
    assert "does not publish" in text.lower()
    assert "morning" in text.lower() and "evening" in text.lower()
    assert "python scripts/repair_chicory_day.py --date 2026-10-12 --write" in workflow
    assert "schedule:" not in workflow
