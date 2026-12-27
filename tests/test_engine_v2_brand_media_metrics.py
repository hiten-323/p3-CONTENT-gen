"""Regression tests: banned copy gate, product-matched media, pending metrics."""
import json
from datetime import date

from engine_v2 import facts, ideas, media
from engine_v2.adapters import NATIVE_CLOSERS
from engine_v2.core import Idea, ShadowEngine
from engine_v2.learning import collect_live_metrics, ensure_learning_state, rebuild_platform_profiles
from engine_v2.weekly import PILLARS, effective_metrics_status


def _rules(text):
    return {v.rule for v in facts.validate_text(text)}


def test_bank_and_closers_have_no_banned_bean_wording():
    for hook, body in ideas._BANK:
        assert "banned_copy" not in _rules(f"{hook}\n\n{body}"), (hook, body)
        assert facts.validate_text(f"{hook}\n\n{body}") == [], (hook, body)
    for closers in NATIVE_CLOSERS.values():
        for text in closers.values():
            assert facts.validate_text(text) == [], text
    assert "bean_education" not in PILLARS


def test_bean_wording_blocked_except_brand_name():
    assert facts.validate_text("Purity Beans by Pure Pantry Provisions.") == []
    for bad in ("Bean first, process second.",
                "The useful words are bean and process.",
                "Two freeze-dried packs, two distinct beans.",
                "Purity Beans: pure beans in the rest."):
        assert "banned_copy" in _rules(bad), bad


def test_other_banned_copy_blocked():
    for bad in ("100% Arabica", "Fresh coffee", "Lab tested packs",
                "Single-origin Arabica", "Our factory in Punjab", "Fully sealed"):
        assert "banned_copy" in _rules(bad), bad
    assert facts.validate_text(
        "Customers save 15% with a creator code and creators earn 10% "
        "commission on net delivered orders.") == []


def test_pure_and_process_truth():
    assert "fact_contradiction" in _rules("Ultra Blend is pure Arabica.")
    assert facts.validate_text("Bold is pure instant agglomerated coffee. "
                               "Its ingredient is Robusta.") == []
    assert facts.validate_text(
        "Bold is pure instant agglomerated coffee, while Ultra Blend balances "
        "80% Arabica with 20% chicory.") == []
    assert "process_mismatch" in _rules("Bold is freeze-dried.")
    assert "process_mismatch" in _rules("Ultra Blend is agglomerated.")
    assert "process_mismatch" in _rules("Purica is agglomerated.")
    assert facts.validate_text("Prima is agglomerated pure Arabica.") == []


def test_banned_bean_piece_is_held_by_safety_gate():
    idea = Idea("x", "Bean first, process second.", "Bold is pure instant agglomerated coffee.")
    pack = ShadowEngine().build_pack(date(2026, 12, 26), idea,
                                     pause_config={"paused": False}, env={})
    for piece in pack.pieces.values():
        assert piece.state.value == "held"
        assert "banned_copy" in piece.reason


def test_ultra_blend_idea_gets_ultra_blend_tin_photo():
    text = ("Chicory is not hidden when the ratio is printed.\n\n"
            "Ultra Blend is 80% Arabica and 20% chicory.")
    item = media.select_media(date(2026, 12, 24), idea_text=text)
    assert item is not None and item.sku == "ultra_blend"
    assert "tin" in item.jpeg_path and "tin" in item.alt.lower()


def test_purica_purista_idea_gets_named_product_photo_only():
    # Old gourmet-duo jar photo retired 2026-12-27 (Purica is a tin now);
    # a Purica+Purista idea gets one named product's correct photo.
    today = ("Gourmet on a pack should still explain itself.\n\nPurista is "
             "freeze-dried gourmet Robusta. Purica is freeze-dried gourmet Arabica.")
    assert media.select_media(date(2026, 12, 25), idea_text=today).sku in (
        "purica", "purista")
    purica = media.select_media(date(2026, 12, 25),
                                idea_text="Purica is freeze-dried gourmet Arabica.")
    assert purica.sku == "purica" and "tin" in purica.public_url
    assert media.select_media(date(2026, 12, 25), idea_text="Bold coffee.").sku == "bold"


def test_no_matching_photo_holds_instead_of_wrong_product():
    pool = [i for i in media.load_manifest() if i.sku != "prima"]
    assert media.select_media(date(2026, 12, 25), items=pool,
                              idea_text="Prima is pure premium Arabica.") is None
    assert media.resolve_media_url(date(2026, 12, 25), "a" * 40, check=False,
                                   items=pool,
                                   idea_text="Prima is pure premium Arabica.") == ""


def test_head_failure_falls_back_only_to_same_product():
    pool = media.load_manifest()
    purica_urls = [i.public_url for i in pool if i.sku == "purica"]
    text = "Purica is freeze-dried gourmet Arabica."
    url = media.resolve_media_url(
        date(2026, 12, 25), "", items=pool, idea_text=text,
        opener=lambda u: (404, "text/html") if u == purica_urls[0]
        else (200, "image/jpeg"))
    assert url in purica_urls


def test_brand_level_idea_keeps_date_rotation():
    a = media.select_media(date(2026, 12, 22), idea_text="Affiliate maths, stated simply.")
    b = media.select_media(date(2026, 12, 22))
    assert a == b


def test_legacy_zero_sample_without_status_is_pending_not_zero():
    legacy = {"state": "link_verified", "reach": 0, "likes": 0, "comments": 0,
              "saves": 0, "shares": 0, "pattern": "ratio_truth", "platform": "facebook"}
    assert effective_metrics_status(legacy) == "pending_metrics"
    assert effective_metrics_status({**legacy, "reach": 5}) == "ok"
    state = {"learning": {"samples": {"2026-12-24|facebook": legacy}}}
    ensure_learning_state(state)
    prof = rebuild_platform_profiles(state)
    assert prof["facebook"]["pending_metrics_samples"] == 1
    assert prof["facebook"]["pattern_stats"] == {}


def test_dashboard_legacy_sample_matches_learning(tmp_path, monkeypatch, capsys):
    from engine_v2 import cli
    from engine_v2.persistence import StateStore
    monkeypatch.chdir(tmp_path)
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "publishing_pause.json").write_text('{"paused": false}')
    sd = tmp_path / "state"
    store = StateStore(sd)
    state = store.load()
    state["days"]["2026-12-24"] = {
        "day": "2026-12-24", "idea": {"idea_id": "f", "hook": "h", "body": "b"},
        "pieces": {"facebook": {"state": "link_verified",
                                "url": "https://www.facebook.com/1/posts/2/"}},
    }
    state["learning"] = {"samples": {"2026-12-24|facebook": {
        "state": "link_verified", "platform": "facebook", "reach": 0, "likes": 0,
        "comments": 0, "saves": 0, "shares": 0}}}
    store.save(state)
    assert cli.main(["dashboard", "--date", "2026-12-24", "--state-dir", str(sd)]) == 0
    out = capsys.readouterr().out
    assert "facebook: link_verified metrics=pending_metrics" in out
    assert "pending_metrics=1" in out


def test_bold_copy_names_agglomerated_process():
    """Owner, 26 Dec 2026: Bold is pure instant agglomerated coffee; ingredient Robusta."""
    texts = [part for pair in ideas._BANK for part in pair]
    texts += [closer for closers in NATIVE_CLOSERS.values() for closer in closers.values()]
    for text in texts:
        low = text.lower()
        assert "pure instant robusta" not in low, text
        assert "bold robusta" not in low, text
        assert "bold (robusta)" not in low, text
        assert "bold means robusta" not in low, text
        if "bold" in low:
            assert "freeze-dried bold" not in low and "bold is freeze-dried" not in low, text
    assert facts.validate_text(
        "Bold is pure instant agglomerated coffee. Its ingredient is Robusta.") == []
    for text in texts:
        assert facts.validate_text(text) == [], (text, facts.validate_text(text))
