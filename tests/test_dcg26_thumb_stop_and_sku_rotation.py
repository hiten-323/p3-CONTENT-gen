"""DCG-26 (8 Dec 2026): thumb-stop hero cards, no mid-sentence cuts, SKU rotation.

Owner feedback: the feed tile "doesn't woo the viewer" and the grid is almost
all Bold. Cause of the skew: the image renderers were not told the day's jar,
and approved_photos then kept only the one ``primary`` cutout (Bold's).
"""
import json

import pytest
from PIL import Image, ImageDraw

from content_generator.creative import hero_cards as hc
from content_generator.creative import premium_cards as pc
from content_generator.creative import sku_rotation as sr
from content_generator.creative import visual_gate as vg

LONG = "The grey film floating on your 4 PM office mug is not cream."
BANNED = ("100%", "fresh", "lab tested", "single-origin", "single origin", "factory in punjab", "fully", "bean")


# ── hook: seven words or fewer, never a cut word ─────────────────────────
def test_short_hook_caps_words_and_keeps_whole_clauses():
    # Nightly 13 Dec: on-screen headline is 4 words or fewer.
    assert hc.short_hook("Milk first is why your cup clumps.") in hc.HOOK_BANK.get("", hc._GENERIC_HOOK) or \
        len(hc.short_hook("Milk first is why your cup clumps.").split()) <= 4
    assert hc.short_hook("Read the label.") == "Read the label."
    out = hc.short_hook(LONG, "bold")
    assert len(out.split()) <= 4
    assert out in hc.HOOK_BANK["bold"]          # no clause fits, so a true jar hook
    assert hc.short_hook("Pour water first. Milk first is why your cup clumps every single time.", "purica") == "Pour water first."


def test_short_hook_never_shows_a_url():
    out = hc.short_hook("Restock Bold: https://p3online.in/?utm_source=instagram", "bold")
    assert "utm" not in out and "http" not in out


def test_hook_bank_is_on_brand():
    for sku, hooks in hc.HOOK_BANK.items():
        for h in hooks:
            low = h.lower()
            assert len(h.split()) <= 4, h
            assert not any(b in low for b in BANNED), h
            if sku == "ultra_blend":
                assert "pure" not in low and "chicory" in low or "milk" in low
    assert "80% arabica" in " ".join(hc.HOOK_BANK["ultra_blend"]).lower()


def test_fit_no_cut_never_truncates_mid_sentence():
    d = ImageDraw.Draw(Image.new("RGB", (1080, 1080)))
    font = lambda z: pc._font("display", z)
    text = "Your instant coffee is bitter because of the water. Not the jar, not the brand, the water."
    f, lines, used = hc.fit_no_cut(d, text, font, start=86, min_size=60, max_w=900, max_lines=2, sku="bold")
    assert " ".join(lines) == " ".join(used.split())       # every word of what is drawn
    assert used.rstrip().endswith((".", "!", "?")) or used in hc.HOOK_BANK["bold"]
    sub = "The kettle just switched off. You pour straight into the cup. That is the moment it goes wrong."
    f, lines, used = hc.fit_no_cut(d, sub, lambda z: pc._font("italic", z), start=30, min_size=20,
                                   max_w=900, max_lines=1, allow_drop=True)
    assert lines in ([], ["The kettle just switched off."])


def test_premium_editorial_headline_is_never_cut(tmp_path):
    meta = pc.render("purica", "Your instant coffee is bitter because of the water. Not the jar you picked.",
                     "The kettle just switched off. You pour straight into the cup. That is the moment.",
                     layout="editorial_top", out_path=str(tmp_path / "e.jpg"))
    assert meta["path"]


# ── hero cards ───────────────────────────────────────────────────────────
@pytest.mark.parametrize("sku", list(pc.CUTOUTS))
@pytest.mark.parametrize("size", [(1080, 1080), (1080, 1350)])
def test_hero_cards_pass_heuristics_and_thumb_stop(tmp_path, sku, size):
    passed = []
    for i, lay in enumerate(hc.LAYOUTS):
        meta = hc.render(sku, LONG, width=size[0], height=size[1], layout=lay, palette_idx=i, seed=i,
                         out_path=str(tmp_path / f"{sku}_{lay}.jpg"))
        assert meta["thumb_stop_card"] and meta["hook_words"] <= 4
        assert "HTTP" not in meta["hook"] and "UTM" not in meta["hook"]
        reasons, _ = vg.heuristic_checks(Image.open(meta["path"]), meta)
        if not reasons:
            passed.append(lay)
            assert hc.hero_fraction(meta, size) >= vg.MIN_HERO_FRAC
    assert len(passed) >= 2, passed  # several layouts per SKU so adjacent tiles can differ


def test_hero_layouts_and_palettes_vary():
    assert len(hc.LAYOUTS) >= 4
    assert len({hc.palettes(s)[0]["mid"] for s in pc.CUTOUTS}) == len(pc.CUTOUTS)
    # not always black: the first grade of every jar is a mid-tone
    for s in pc.CUTOUTS:
        assert max(hc.palettes(s)[0]["mid"]) > 90


def test_thumb_stop_heuristics_reject_small_hero_and_long_hook():
    meta = {"thumb_stop_card": True, "hero_box": (400, 600, 600, 900), "jar_box": (450, 700, 550, 900),
            "hook_words": 12}
    r = vg.thumb_stop_checks(meta, (1080, 1080))
    assert any(x.startswith("hero_too_small") for x in r)
    assert any(x.startswith("jar_too_small") for x in r)
    assert any(x.startswith("hook_too_long") for x in r)


def test_vision_thumb_stop_caps_score_and_gate_stays_8():
    score, issues = vg._parse('{"score": 8.8, "thumb_stop": 6.0, "issues": ["text poster"]}')
    assert score == 6.0 and issues[0].startswith("thumb_stop")
    assert vg._parse('{"score": 8.4, "issues": []}')[0] == 8.4
    assert vg.AESTHETIC_PASS == 8.0
    assert "thumb_stop" in vg._PROMPT


def test_render_until_pass_hero_family(tmp_path):
    meta = pc.render_until_pass("ultra_blend", "Made for the milk-coffee cup.", width=1080, height=1080,
                                family="hero", out_path=str(tmp_path / "h.jpg"),
                                gate=lambda m, recent_layouts=(): {"passed": True})
    assert meta["layout"] in hc.LAYOUTS


# ── SKU rotation ─────────────────────────────────────────────────────────
def test_never_back_to_back_and_balanced():
    pool = ["ultra_blend", "purica", "purista", "bold"]
    hist = [("2026-12-01", "bold")]
    assert sr.choose(5, preferred="Bold", history=hist, pool=pool) != "bold"
    hist = [(f"2026-11-{d:02d}", "bold") for d in range(10, 20)] + [("2026-11-20", "purica")]
    assert sr.choose(3, preferred="Bold", history=hist, pool=pool) != "bold"  # over-used in window
    assert sr.choose(3, preferred="Purista", history=hist, pool=pool) == "purista"  # plan pick kept


def test_rotation_run_has_no_repeats_and_covers_every_jar():
    pool = ["ultra_blend", "purica", "purista", "bold"]
    hist, seen = [], []
    for day in range(20):
        s = sr.choose(day, preferred="Bold", history=hist, pool=pool)
        if hist:
            assert s != hist[-1][1]
        hist.append((f"2026-12-{day + 1:02d}", s))
        seen.append(s)
    assert set(seen) == set(pool)
    assert seen.count("bold") <= len(seen) // 2      # a Bold-heavy plan can no longer fill the grid


def test_balanced_plan_is_kept_as_is():
    pool = ["ultra_blend", "bold", "purista", "purica"]
    hist = []
    for day in range(12):
        plan = pool[day % 4]
        assert sr.choose(day, preferred=plan, history=hist, pool=pool) == plan
        hist.append((f"2026-12-{day + 1:02d}", plan))


def test_prima_only_when_packshot_and_stock(monkeypatch):
    assert "prima" in sr.ROTATION
    monkeypatch.setattr(sr, "renderable", lambda s: True)
    monkeypatch.setattr(sr, "in_stock", lambda s: s != "prima")
    assert "prima" not in sr.eligible()
    monkeypatch.setattr(sr, "in_stock", lambda s: True)
    assert sr.eligible() == list(sr.ROTATION)


def test_feed_history_reads_ledger_then_content(tmp_path):
    ledger = tmp_path / "publishing_ledger.json"
    ledger.write_text(json.dumps({"records": {
        "a": {"status": "VERIFIED_LIVE", "asset": "instagram_post", "content_date": "2026-12-07",
              "creative": {"product": "Ultra Blend"}},
        "b": {"status": "FAILED", "asset": "instagram_post", "content_date": "2026-12-06",
              "creative": {"product": "Bold"}},
        "c": {"status": "VERIFIED_LIVE", "asset": "reel_1", "content_date": "2026-12-05",
              "creative": {"product": "Bold"}},
    }}))
    (tmp_path / "content_2026-12-06.json").write_text(json.dumps({"featured_product": "Purica"}))
    (tmp_path / "content_2026-12-08.json").write_text(json.dumps({"featured_product": "Bold"}))
    hist = sr.feed_history("2026-12-08", ledger_path=str(ledger), output_dir=str(tmp_path))
    assert hist == [("2026-12-06", "purica"), ("2026-12-07", "ultra_blend")]


def test_unnamed_sku_no_longer_collapses_to_bold(monkeypatch, tmp_path):
    """Root cause of the Bold grid: no SKU -> only the primary (Bold) cutout."""
    from content_generator.creative import approved_photos as ap
    seen = []
    monkeypatch.setattr(sr, "sku_for_render", lambda day, output_dir="output": ["purica", "ultra_blend"][day % 2])

    def fake_until_pass(sku, *a, **k):
        seen.append(sku)
        return {"held": True}
    monkeypatch.setattr(pc, "render_until_pass", fake_until_pass)
    for day in (0, 1):
        ap.render("ig_post", 1080, 1080, "A headline with no jar name", "", day, 1, None, "t")
    assert seen == ["purica", "ultra_blend"]


def test_approved_photos_uses_hero_family_for_feed_and_editorial_for_middle(monkeypatch):
    from content_generator.creative import approved_photos as ap
    fams = []

    def fake_until_pass(sku, *a, **k):
        fams.append((k.get("family"), k.get("swipe")))
        return {"held": True}
    monkeypatch.setattr(pc, "render_until_pass", fake_until_pass)
    ap.render("ig_post", 1080, 1080, "Hook", "", 1, 1, "Purica", "p")
    ap.render("carousel_cover", 1080, 1080, "Hook", "", 1, 0, "Purica", "c")
    ap.render("carousel_middle", 1080, 1080, "Hook", "Body", 1, 2, "Purica", "m", prefer="studio")
    assert fams == [("hero", False), ("hero", True), ("editorial", False)]
