"""Nightly review 13 Dec 2026: anecdote/knock misses at publish, static layout, growth_reel window."""
import datetime as dt
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

FX = json.loads((Path(__file__).parent / "fixtures" / "nightly_1213_posted.json").read_text(encoding="utf-8"))


def _piece_text(snap):
    from content_generator.core.product_truth import piece_copy_text
    return piece_copy_text(snap["piece"])


# ── 1. anecdote / competitor knock ─────────────────────────────────────────
@pytest.mark.parametrize("key", ["facebook_morning", "linkedin", "growth_reel_fb_evening"])
def test_13_dec_live_pieces_are_flagged(key):
    from content_generator.core.product_truth import product_truth_findings
    text = _piece_text(FX[key])
    assert product_truth_findings(text, featured=FX[key].get("featured_product")), key


def test_13_dec_growth_reel_fb_posted_text_is_flagged():
    from content_generator.core.publish_truth_gate import anecdote_knock_issues
    assert anecdote_knock_issues(FX["growth_reel_fb_evening"]["posted_text"])


def test_13_dec_instagram_feed_hook_roasted_chicory_root_is_flagged():
    from content_generator.core.product_truth import asset_product_truth_findings
    assert asset_product_truth_findings(FX["instagram_post_approved"], featured="Purista")


@pytest.mark.parametrize("text", [
    "My dadi turned the jar around.",
    "My nani reads every label.",
    "Our grandmother taught us to read the label.",
    "My mother checks the back of the jar.",
    "We scrapped 5,000 jars forty-eight hours before dispatch.",
    "We recalled five hundred jars.",
    "Our co-packer suggested a smaller label.",
    "The distributor suggested hiding the ratio.",
    "She asked why every other jar hides what is inside.",
    "Most instant coffee powders are bulked up with fillers.",
    "It's the roasted chicory root listed first on your jar.",
    "Other brands hide roasted chicory root in their jars.",
])
def test_new_patterns(text):
    from content_generator.core.anecdote_knock import findings
    assert findings(text), text


@pytest.mark.parametrize("text", [
    "Ultra Blend is 80% Arabica and 20% chicory.",
    "Ultra Blend is a coffee + chicory blend made for milk coffee.",
    "Purity Beans Purista is freeze-dried pure Robusta, zero chicory, zero fillers, and nothing to hide.",
    "My morning cup starts with Purica.",
    "We pack every jar in lead-free food-grade glass.",
    "Read the label on the back of your jar.",
    "Bold is agglomerated pure coffee.",
])
def test_legit_product_facts_pass(text):
    from content_generator.core.anecdote_knock import findings
    assert findings(text) == [], text


def _pack(label, snap):
    return {"date": "2026-12-13", "day_number": 346, "featured_product": "Purista",
            label: snap["piece"]}


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    from content_generator.publisher import publishing_ledger as led
    monkeypatch.setattr(led, "_PATH", tmp_path / "publishing_ledger.json")
    monkeypatch.setenv("LEARNING_DIR", str(tmp_path))
    return led


def test_publish_gate_blocks_facebook_dadi_post(ledger):
    calls = []
    pack = _pack("facebook_post", FX["facebook_morning"])
    res = ledger.publish_with_ledger("facebook", pack, "morning", 346,
                                     lambda: calls.append(1) or {"success": True, "post_id": "x"})
    assert calls == []
    assert res["error"] == "prepublish_gate:posted_text_truth_failed"
    assert any("anecdote" in i or "knock" in i for i in res["truth_issues"])


def test_publish_gate_blocks_linkedin_scrapped_jars(ledger):
    calls = []
    pack = _pack("linkedin_post", FX["linkedin"])
    res = ledger.publish_with_ledger("linkedin", pack, "generate", 346,
                                     lambda: calls.append(1) or {"success": True, "post_id": "x"})
    assert calls == [] and res["error"] == "prepublish_gate:posted_text_truth_failed"


def test_publish_gate_checks_saved_piece_when_outbound_text_is_clean(ledger):
    """growth_reel_fb evening Facebook: outbound caption clean, saved piece carries the knock."""
    calls = []
    pack = _pack("growth_reel_fb", FX["growth_reel_fb_evening"])
    pack["_posted_text"] = "Purity Beans Purista is freeze-dried pure Robusta. Read the jar."
    pack["_snapshot_label"] = "growth_reel_fb"
    res = ledger.publish_with_ledger("facebook", pack, "evening", 346,
                                     lambda: calls.append(1) or {"success": True, "post_id": "x"})
    assert calls == [] and res["error"] == "prepublish_gate:posted_text_truth_failed"
    assert any(i.startswith("posted_snapshot growth_reel_fb") for i in res["truth_issues"])


def test_publish_gate_blocks_growth_reel_fb_real_posted_text(ledger):
    calls = []
    pack = _pack("growth_reel_fb", FX["growth_reel_fb_evening"])
    pack["_posted_text"] = FX["growth_reel_fb_evening"]["posted_text"]
    pack["_snapshot_label"] = "growth_reel_fb"
    res = ledger.publish_with_ledger("facebook", pack, "evening", 346,
                                     lambda: calls.append(1) or {"success": True, "post_id": "x"})
    assert calls == [] and res["error"] == "prepublish_gate:posted_text_truth_failed"


def test_publish_gate_allows_clean_ultra_blend_fact(ledger):
    from content_generator.core.publish_truth_gate import check
    pack = {"date": "2026-12-13", "day_number": 346, "featured_product": "Ultra Blend",
            "facebook_post": {"hook": "Ultra Blend is 80% Arabica and 20% chicory.",
                              "caption": "A smooth milk-coffee cup. Ultra Blend is 80% Arabica and 20% chicory."}}
    res = check(pack, "facebook", "morning")
    assert res["allowed"], res["issues"]


# ── 2. static layout ────────────────────────────────────────────────────────
@pytest.mark.parametrize("size", [(1080, 1080), (1080, 1350), (1080, 1920)])
def test_hero_cards_big_jar_and_four_word_headline(tmp_path, size):
    from content_generator.creative import hero_cards as hc
    w, h = size
    for lay in hc.LAYOUTS:
        meta = hc.render("purista", "Your 3:15 PM crash is not the workload at all", width=w, height=h,
                         layout=lay, cta="FOLLOW @PUREPANTRYPROVISIONS", out_path=str(tmp_path / (lay + ".jpg")))
        jb = meta["jar_box"]
        assert (jb[3] - jb[1]) / h >= 0.50, (lay, size, jb)
        assert meta["hook_words"] <= 4, meta["hook"]


def test_held_instagram_post_render_regenerates_with_constraints(tmp_path, monkeypatch):
    from content_generator.creative import real_jar_composer as rjc
    from content_generator.creative import static_gate as sg
    held = tmp_path / "instagram_post_day346_2026-12-13.jpg"
    held.write_bytes(b"held")
    monkeypatch.setattr(rjc, "_compose_post_image_impl", lambda *a, **k: str(held))
    monkeypatch.setattr(sg, "gate_render", lambda path, label, meta=None: None)
    seen = {}

    def fake_retry(args, kwargs, label):
        seen["label"] = label
        return "/tmp/regen.jpg"
    monkeypatch.setattr(rjc, "_constrained_hero_retry", fake_retry)
    out = rjc.compose_post_image(headline="Read the jar", day=346, idx=1, label="instagram_post_day346")
    assert out == "/tmp/regen.jpg" and seen["label"] == "instagram_post_day346"


def test_constrained_retry_uses_four_word_hook(monkeypatch):
    from content_generator.creative import real_jar_composer as rjc
    from content_generator.creative import hero_cards as hc
    from content_generator.creative import static_gate as sg
    hooks = []

    def fake_fallback(headline, **kw):
        hooks.append(headline)
        return None
    monkeypatch.setattr(hc, "render_fallback", fake_fallback)
    monkeypatch.setattr(sg, "enabled", lambda: False)
    assert rjc._constrained_hero_retry(("Turn the jar around and read the label today",), {},
                                       "instagram_post_day346") is None
    assert hooks and all(len(h.split()) <= 4 for h in hooks)


# ── 3. growth_reel window ───────────────────────────────────────────────────
def test_growth_reel_early_publish_only_while_window_open(monkeypatch):
    from content_generator.scheduler import retry_unposted as ru
    from content_generator.scheduler import slots
    calls = []
    monkeypatch.setattr(slots, "run_publish_slot",
                        lambda slot, **kw: calls.append((slot, kw.get("only_asset"))) or {"status": "ok"})
    monkeypatch.setattr(ru, "growth_reel_window_open_now", lambda date, now_ist=None: date == "2026-12-13")
    approved = {"growth_reel": {"hook": "x"}}
    assert ru.publish_growth_reel_early({}, ["growth_reel"], approved, "2026-12-13") is not None
    assert calls == [("morning", "growth_reel")]
    assert ru.publish_growth_reel_early({}, ["growth_reel"], {}, "2026-12-13") is None
    assert ru.publish_growth_reel_early({}, ["ig_feed"], approved, "2026-12-13") is None
    assert ru.publish_growth_reel_early({}, ["growth_reel"], approved, "2026-12-13", only={"ig_feed"}) is None
    monkeypatch.setattr(ru, "growth_reel_window_open_now", lambda date, now_ist=None: False)
    assert ru.publish_growth_reel_early({}, ["growth_reel"], approved, "2026-12-13") is None
    assert len(calls) == 1


def test_growth_reel_window_closes_at_cutoff_and_for_past_days(monkeypatch):
    from content_generator.scheduler import retry_unposted as ru
    from content_generator.core import ist_dates
    from content_generator.core.reel_schedule import GROWTH_REEL_CUTOFF_IST, reel_window_open
    monkeypatch.setattr(ist_dates, "today_ist", lambda: dt.date(2026, 12, 13))
    ist = dt.timezone(dt.timedelta(hours=5, minutes=30))
    assert ru.growth_reel_window_open_now("2026-12-13", dt.datetime(2026, 12, 13, 21, 38, tzinfo=ist))
    assert not ru.growth_reel_window_open_now("2026-12-13", dt.datetime(2026, 12, 13, 22, 20, tzinfo=ist))
    assert not ru.growth_reel_window_open_now("2026-12-12", dt.datetime(2026, 12, 13, 12, 0, tzinfo=ist))
    assert reel_window_open("growth_reel", *GROWTH_REEL_CUTOFF_IST) is False


def test_growth_reel_is_a_retry_target_while_window_open():
    from content_generator.scheduler import retry_unposted as ru
    ist = dt.timezone(dt.timedelta(hours=5, minutes=30))
    assert "growth_reel" in ru.unposted_targets([], 15, dt.datetime(2026, 12, 13, 15, 0, tzinfo=ist))
    assert "growth_reel" not in ru.unposted_targets([], 23, dt.datetime(2026, 12, 13, 23, 56, tzinfo=ist))
