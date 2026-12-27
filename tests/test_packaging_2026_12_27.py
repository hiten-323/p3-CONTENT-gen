"""Packaging truth (owner, 2026-12-27): tins vs glass jars."""
from datetime import date

from engine_v2 import facts, media


def _rules(text):
    return {v.rule for v in facts.validate_text(text)}


def test_tin_skus_must_not_be_called_jars():
    for bad in ("Prima is pure premium Arabica in a glass jar.",
                "Purica freeze-dried Arabica jar.",
                "Ultra Blend 80% Arabica and 20% chicory in a jar."):
        assert "packaging_mismatch" in _rules(bad), bad


def test_jar_skus_must_not_be_called_tins():
    for bad in ("Bold pure instant agglomerated coffee in a tin.",
                "Purista freeze-dried gourmet Robusta tin."):
        assert "packaging_mismatch" in _rules(bad), bad


def test_correct_packaging_copy_passes():
    assert facts.validate_text(
        "Prima is pure premium Arabica in a premium tin can with a gold "
        "lid and a sealed gold foil pouch inside. The tall tin is 100g "
        "and the short tin is 50g.") == []
    assert facts.validate_text(
        "Ultra Blend is a smooth, pocket-friendly Coffee Blend: 80% "
        "Arabica and 20% chicory, in a premium tin.") == []
    assert facts.validate_text(
        "Bold and Purista stay in lead-free glass jars.") == []
    assert facts.validate_text(
        "Ultra Blend, Prima and Purica come in premium tins. Bold and "
        "Purista stay in lead-free glass jars.") == []


def test_arabica_blend_and_blanket_packaging_blocked():
    assert "fact_contradiction" in _rules("Ultra Blend Arabica Blend.")
    assert "fact_contradiction" in _rules("All five jars on p3online.in.")
    assert "fact_contradiction" in _rules("Every tin in the range.")


def test_manifest_uses_tin_photos_for_tin_skus_and_jars_for_jar_skus():
    pool = media.load_manifest()
    assert pool, "manifest must load"
    by_sku = {}
    for item in pool:
        by_sku.setdefault(item.sku, []).append(item)
    for sku in ("prima", "purica", "ultra_blend", "bold", "purista"):
        assert sku in by_sku, sku
    for sku in ("prima", "purica", "ultra_blend"):
        for item in by_sku[sku]:
            assert "tin" in item.alt.lower(), item
            assert "jar" not in item.alt.lower(), item
    for sku in ("bold", "purista"):
        for item in by_sku[sku]:
            assert "glass jar" in item.alt.lower(), item
    assert "gourmet_duo" not in by_sku


def test_prima_idea_gets_prima_tin_photo():
    item = media.select_media(
        date(2026, 12, 28),
        idea_text="Prima is pure premium Arabica in a premium tin.")
    assert item is not None and item.sku == "prima"
    assert "prima" in item.public_url and "tin" in item.public_url
