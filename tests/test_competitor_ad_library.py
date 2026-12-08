"""Tests for Meta Ad Library & competitor hook integration into daily content gen."""
from __future__ import annotations

import json

from content_generator.agents.research import run_research
from content_generator.core.brand_validator import banned_claim_hits
from content_generator.core.product_truth import product_truth_findings
from content_generator.intelligence import competitors
from content_generator.pipeline.generator import _build_context_suffix


def test_baseline_meta_ad_library_patterns_available_without_file(tmp_path, monkeypatch):
    missing = tmp_path / "missing_competitors.json"
    monkeypatch.setenv("COMPETITOR_DATA_PATH", str(missing))

    hooks = competitors.get_top_hooks(limit=3)
    assert len(hooks) == 3
    assert all(int(h.get("days_active") or 0) > 0 for h in hooks)

    block = competitors.format_competitor_context(limit=3, day_number=1)
    assert "META AD LIBRARY" in block
    assert "Pattern:" in block
    assert "Mechanism:" in block


def test_competitor_context_scrubs_brand_names_and_banned_claims(tmp_path, monkeypatch):
    path = tmp_path / "competitors.json"
    monkeypatch.setenv("COMPETITOR_DATA_PATH", str(path))

    competitors.record_competitor_post(
        competitor="Sleepy Owl",
        post_type="reel",
        hook_text="Sleepy Owl uses 100% fresh lab-tested coffee beans unlike Nescafe India",
        days_active=180,
        offer_angle="free samples giveaway",
        mechanism="Mention Country Bean and Rage Coffee with zero acidity",
        platform="meta_ad_library",
    )

    block = competitors.format_competitor_context(limit=2, day_number=0)
    low = block.lower()
    for forbidden in (
        "sleepy owl",
        "nescafe",
        "country bean",
        "rage coffee",
        "100%",
        "fresh",
        "lab-tested",
        "zero acidity",
        "free samples",
        "giveaway",
    ):
        assert forbidden not in low, f"Found forbidden token {forbidden!r} in:\n{block}"

    assert banned_claim_hits(block) == []
    for sku in ("Bold", "Purica", "Purista", "Ultra Blend"):
        assert not product_truth_findings(block, featured=sku)


def test_day_rotation_varies_patterns_across_days(tmp_path, monkeypatch):
    monkeypatch.setenv("COMPETITOR_DATA_PATH", str(tmp_path / "empty.json"))
    day0 = competitors.format_competitor_context(limit=3, day_number=0)
    day1 = competitors.format_competitor_context(limit=3, day_number=1)
    assert day0 != day1


def test_import_ad_library_entries_upserts_and_ranks_by_longevity(tmp_path, monkeypatch):
    path = tmp_path / "competitors.json"
    monkeypatch.setenv("COMPETITOR_DATA_PATH", str(path))

    added = competitors.import_ad_library_entries([
        {
            "ad_id": "ad_101",
            "competitor": "Blue Tokai",
            "post_type": "reel",
            "hook_text": "Open with a 3-second pour before any text.",
            "days_active": 120,
            "offer_angle": "starter combo",
            "mechanism": "Pour-over rhythm translated into instant glass-jar dissolve.",
        },
        {
            "ad_id": "ad_101",
            "competitor": "Blue Tokai",
            "post_type": "reel",
            "hook_text": "Open with a 3-second pour before any text.",
            "days_active": 135,
            "offer_angle": "starter combo",
            "mechanism": "Pour-over rhythm translated into instant glass-jar dissolve.",
        },
    ])
    assert added == 2
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert len(saved) == 1
    assert saved[0]["days_active"] == 135

    top = competitors.get_top_hooks(limit=1)
    assert top[0]["ad_id"] == "ad_101"


def test_run_research_and_generator_context_include_ad_library(tmp_path, monkeypatch):
    monkeypatch.setenv("COMPETITOR_DATA_PATH", str(tmp_path / "empty.json"))
    monkeypatch.delenv("META_AD_LIBRARY_TOKEN", raising=False)
    # Prevent network calls from trends during deterministic test
    monkeypatch.setattr("content_generator.intelligence.trends.fetch_google_trends", lambda *a, **k: [])
    monkeypatch.setattr("content_generator.intelligence.trends.fetch_reddit_trends", lambda *a, **k: [])

    ctx = run_research(day_number=4)
    assert "META AD LIBRARY" in ctx["competitor_prompt_block"]

    suffix = _build_context_suffix(ctx)
    assert "META AD LIBRARY" in suffix
    assert "Offer framing:" in suffix
