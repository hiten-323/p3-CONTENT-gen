"""DCG-27: bold idea cards for carousel middle slides (follow-up to #218)."""
import os
import re

import pytest
from PIL import Image

from content_generator.creative import idea_slides as I

SKUS = ("bold", "purica", "ultra_blend", "purista")
DOC_MARKERS = ("CHAPTER", "KEY INSIGHT", "CHECKLIST", "WHAT THIS MEANS", "TRUTH & TRANSPARENCY")

DEC8 = [
    {"heading": "YOU STIRRED FOR A MINUTE. STILL CLUMPS.", "body": "The spoon hits the bottom and you feel it — grit. The milk was never the problem. The order was."},
    {"heading": "MILK DOES NOT DISSOLVE COFFEE", "body": "Milk is mostly fat and protein. Coffee granules need water to break down. Drop granules into hot milk and they coat themselves in fat and stay whole."},
    {"heading": "SPOON IT IN. ADD A SPLASH OF WATER.", "body": "Just enough hot water to cover the granules. Not a full cup. Two tablespoons is plenty. This is the step everyone skips."},
    {"heading": "STIR IT INTO A PASTE. NOT A DRINK.", "body": "Keep working the spoon until it looks like melted chocolate and there is nothing grainy left. This takes about ten seconds. Do not rush it."},
    {"heading": "THEN POUR THE MILK. HOT OR COLD.", "body": "Now the coffee is already dissolved. The milk has nothing to clump against. The cup comes out smooth every single time."},
    {"heading": "WHY THIS WORKS — AND WHAT TO CHECK", "body": "Coffee dissolves in water, not in fat. That is the whole science."},
]


@pytest.fixture
def out(tmp_path, monkeypatch):
    monkeypatch.setenv("CREATIVE_OUTPUT_DIR", str(tmp_path))
    monkeypatch.setenv("CREATIVE_ASSET_DATE", "2026-12-09")
    return tmp_path


def _words(s):
    return [w for w in re.split(r"\s+", s.strip()) if w]


def test_heading_is_eight_words_or_fewer_and_never_a_bare_label():
    assert I.split_heading("MYTH 1: THE FRONT LABEL TELLS THE WHOLE STORY") == ("MYTH 1", "THE FRONT LABEL TELLS THE WHOLE STORY")
    for h in ("SPOON IT IN. ADD A SPLASH OF WATER.", "WHY THIS WORKS — AND WHAT TO CHECK",
              "5 COFFEE MYTHS YOUR OFFICE STILL BELIEVES"):
        _k, head = I.split_heading(h)
        assert len(_words(head)) <= I.MAX_HEADLINE_WORDS


@pytest.mark.parametrize("sku", SKUS)
@pytest.mark.parametrize("layout", I.LAYOUTS)
def test_idea_card_is_bold_readable_and_clear_of_the_jar(out, sku, layout):
    from content_generator.creative import visual_gate
    meta = I.render_idea(sku, "MILK DOES NOT DISSOLVE COFFEE",
                         ["Milk is mostly fat and protein.", "Coffee granules need water to break down."],
                         layout=layout, counter="02 / 06", out_path=str(out / f"{sku}_{layout}.jpg"))
    meta["requires_jar"] = False
    assert meta["headline_words"] <= 8
    assert meta["support_lines"] <= 2
    assert meta["dropped_support"] == []
    assert meta["headline_px"] >= 0.070 * 1080
    if meta["body_px"]:
        assert meta["body_px"] >= 0.044 * 1080
    reasons, _ = visual_gate.heuristic_checks(Image.open(meta["path"]), meta, ())
    assert reasons == []
    for marker in DOC_MARKERS:
        assert marker not in meta["drawn_text"].upper()


def test_middle_slides_take_the_sku_palette(out):
    colours = {}
    for sku in SKUS:
        m = I.render_idea(sku, "POUR ORDER MATTERS", ["Water first, then milk."], layout="idea_type",
                          out_path=str(out / f"pal_{sku}.jpg"))
        px = list(Image.open(m["path"]).convert("RGB").resize((40, 40)).getdata())
        colours[sku] = tuple(sum(c[i] for c in px) / len(px) for i in range(3))
    skus = list(colours)
    for i, a in enumerate(skus):
        for b in skus[i + 1:]:
            dist = sum(abs(x - y) for x, y in zip(colours[a], colours[b]))
            assert dist > 40, (a, b, colours)


def test_plan_splits_extra_sentences_and_keeps_cover_and_cta():
    plan, overflow = I.plan_carousel(DEC8, "bold")
    assert plan[0]["kind"] == "cover" and plan[-1]["kind"] == "cta"
    assert plan[0]["heading"] == DEC8[0]["heading"] and plan[-1]["heading"] == DEC8[-1]["heading"]
    middles = [p for p in plan if p["kind"] == "idea"]
    assert len(middles) > 4
    for m in middles:
        assert len(_words(m["heading"])) <= 8
        assert len(m["support"]) <= 2
    # DCG-28: a continuation may carry its own support line as its headline.
    placed = {I._norm_key(s) for m in middles for s in m["support"]} | {I._norm_key(s) for s in overflow}
    placed |= {I._norm_key(m["heading"]) for m in middles if m.get("continuation")}
    for s in DEC8[1:-1]:
        for sent in I.sentences(s["body"]):
            if len(_words(sent)) <= I.MAX_SUPPORT_WORDS:
                assert I._norm_key(sent) in placed, sent


def test_plan_never_exceeds_instagram_limit_and_overflows_to_caption():
    slides = [DEC8[0]] + [{"heading": f"STEP {i}", "body": "One short line. Two short lines. Three short lines. Four short lines."}
                          for i in range(7)] + [DEC8[-1]]
    plan, overflow = I.plan_carousel(slides, "bold")
    assert len(plan) <= 10
    assert overflow


def test_wrong_blend_ratio_never_goes_on_a_slide_or_caption():
    body = "Ultra Blend is a smooth 70% coffee and 30% chicory milk coffee. Exactly as printed on the back panel."
    usable, overflow = I.units_for(body)
    assert usable == ["Exactly as printed on the back panel."]
    assert overflow == []
    cap = I.append_overflow_to_caption("Base caption.", ["Ultra Blend is 70% coffee and 30% chicory."])
    assert cap == "Base caption."


def test_caption_overflow_inserted_once_before_hashtags():
    cap = "Read the jar.\n\n#Coffee #PurityBeans"
    new = I.append_overflow_to_caption(cap, ["Two tablespoons is plenty.", "Read the jar."])
    assert new.index("Two tablespoons is plenty.") < new.index("#Coffee")
    assert new.count("Read the jar.") == 1
    assert I.append_overflow_to_caption(new, ["Two tablespoons is plenty."]) == new


def test_carousel_middles_are_idea_cards_numbered_in_order(out):
    from content_generator.creative.real_jar_composer import compose_carousel_slides, carousel_caption_overflow
    paths = compose_carousel_slides(DEC8, 346, product="Bold")
    assert len(DEC8) <= len(paths) <= 10
    for p in paths:
        assert os.path.isfile(p)
    nums = [int(re.search(r"carousel_slide_(\d+)", os.path.basename(p)).group(1)) for p in paths]
    assert nums == list(range(1, len(paths) + 1))
    assert isinstance(carousel_caption_overflow(), list)


def test_jar_only_when_text_is_about_that_jar():
    assert I.jar_allowed("bold", "Milk does not dissolve coffee")
    assert not I.jar_allowed("bold", "Purica is freeze-dried pure Arabica.")
