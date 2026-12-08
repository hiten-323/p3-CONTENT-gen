"""DCG-28: continuation headlines, counters after a skipped slide, blanket-distrust rewrite."""
import os
import re

import pytest

from content_generator.core import product_truth as PT
from content_generator.creative import idea_slides as I
from content_generator.creative import render_claims as RC

DEC8 = [
    {"heading": "YOU STIRRED FOR A MINUTE. STILL CLUMPS.", "body": "The spoon hits the bottom and you feel it — grit. The milk was never the problem. The order was."},
    {"heading": "MILK DOES NOT DISSOLVE COFFEE", "body": "Milk is mostly fat and protein. Coffee granules need water to break down."},
    {"heading": "SPOON IT IN. ADD A SPLASH OF WATER.", "body": "Just enough hot water to cover the granules. Not a full cup. Two tablespoons is plenty. This is the step everyone skips."},
    {"heading": "STIR IT INTO A PASTE. NOT A DRINK.", "body": "This takes about ten seconds. Do not rush it."},
    {"heading": "THEN POUR THE MILK. HOT OR COLD.", "body": "Now the coffee is already dissolved. The milk has nothing to clump against. The cup comes out smooth every single time."},
    {"heading": "WHY THIS WORKS — AND WHAT TO CHECK", "body": "Coffee dissolves in water, not in fat."},
]
MYTHS = [
    {"heading": "5 COFFEE MYTHS YOUR OFFICE STILL BELIEVES", "body": "Swipe to see."},
    {"heading": "MYTH 2: ALL PROCESSES TASTE THE SAME", "body": "Understanding the method changes everything. Purica is freeze-dried pure Arabica granules. Purista is freeze-dried pure Robusta. Bold is agglomerated pure coffee."},
    {"heading": "MYTH 5: YOU CANNOT TRUST AN INDIAN JAR", "body": "Packed in food-grade glass jars."},
    {"heading": "SAVE FOR YOUR NEXT COFFEE RUN", "body": "Save this."},
]


def _key(item):
    return I._norm_key(f"{item.get('kicker') or ''} {item.get('heading') or ''}")


# ── 1. continuation headlines ────────────────────────────────────────────────
def test_continuation_gets_its_own_headline_from_its_support_line():
    ideas = I.plan_middle("SPOON IT IN. ADD A SPLASH OF WATER.",
                          "Just enough hot water to cover the granules. Not a full cup. "
                          "Two tablespoons is plenty. This is the step everyone skips.", "bold")
    assert len(ideas) == 2
    assert ideas[0]["heading"] == "SPOON IT IN. ADD A SPLASH OF WATER."
    assert ideas[1]["continuation"] is True
    assert I._norm_key(ideas[1]["heading"]) == I._norm_key("Two tablespoons is plenty")
    assert ideas[1]["support"] == ["This is the step everyone skips."]


def test_continuation_merges_back_when_parent_has_room():
    ideas = I.plan_middle("ONE IDEA", "First short line.", "bold")
    assert len(ideas) == 1
    # A one-line parent plus a one-line continuation fit together within 2 support lines.
    merged = I.plan_middle("ONE IDEA", "First short line. Second short line.", "bold")
    assert len(merged) == 1 and len(merged[0]["support"]) == 2


def test_continuation_without_own_headline_goes_to_caption_not_repeat():
    long_a = "Keep working the spoon until it looks like melted chocolate and there is nothing grainy left."
    ideas = I.plan_middle("STIR IT", "Short one here. Short two here. " + long_a + " " + long_a.replace("spoon", "whisk"), "bold")
    heads = [I._norm_key(x["heading"]) for x in ideas]
    assert len(heads) == len(set(heads))


@pytest.mark.parametrize("slides,sku", [(DEC8, "bold"), (MYTHS, "purica")])
def test_no_two_consecutive_slides_share_a_headline(slides, sku):
    plan, _ = I.plan_carousel(slides, sku)
    keys = [_key(p) for p in plan]
    for a, b in zip(keys, keys[1:]):
        assert a != b, (a, b)


def test_dedupe_pass_merges_or_drops_repeated_idea_slides():
    out = [
        {"kind": "cover", "heading": "COVER"},
        {"kind": "idea", "heading": "SAME LINE", "support": ["A short support."]},
        {"kind": "idea", "heading": "Same line.", "support": ["Another short support."]},
        {"kind": "idea", "heading": "SAME LINE", "support": ["Third one.", "Fourth one."]},
        {"kind": "cta", "heading": "CTA"},
    ]
    kept, overflow = I._dedupe_consecutive_headlines(out)
    assert [k["heading"] for k in kept] == ["COVER", "SAME LINE", "CTA"]
    assert kept[1]["support"] == ["A short support.", "Another short support."]
    assert "Third one." in overflow and "SAME LINE" in overflow


# ── 2. counter after a skipped slide ─────────────────────────────────────────
def test_counter_is_redrawn_after_a_skipped_slide(tmp_path, monkeypatch):
    monkeypatch.setenv("CREATIVE_OUTPUT_DIR", str(tmp_path))
    monkeypatch.setenv("CREATIVE_ASSET_DATE", "2026-12-09")
    monkeypatch.setenv("VISION_HTTP_TIMEOUT_S", "1")
    from content_generator.creative import real_jar_composer as R
    plan, _ = I.plan_carousel(DEC8, "bold")
    drawn = []          # (out_path, counter) for every idea render
    orig_render = I.render_idea

    def spy_render(*a, **k):
        m = orig_render(*a, **k)
        drawn.append((k.get("out_path"), k.get("counter")))
        return m

    monkeypatch.setattr(I, "render_idea", spy_render)
    orig_slide = R._render_idea_slide
    seen = {"n": 0}

    def flaky(idea, *a, **k):
        seen["n"] += 1
        if seen["n"] == 2:
            return None
        return orig_slide(idea, *a, **k)

    monkeypatch.setattr(R, "_render_idea_slide", flaky)
    paths = R.compose_carousel_slides(DEC8, 350, product="Bold")
    assert len(paths) == len(plan) - 1
    nums = [int(re.search(r"carousel_slide_(\d+)", os.path.basename(p)).group(1)) for p in paths]
    assert nums == list(range(1, len(paths) + 1))
    total = len(paths)
    # Every idea file that survives was last drawn with its final "NN / TT".
    last = {}
    for out_path, counter in drawn:
        if out_path:
            last[os.path.basename(out_path).split("__")[0]] = counter
    checked = 0
    for pos, p in enumerate(paths[1:-1], start=2):
        stem = os.path.splitext(os.path.basename(p))[0]
        if stem in last:
            assert last[stem] == f"{pos:02d} / {total:02d}", (stem, last[stem])
            checked += 1
    assert checked >= 3


def test_redraw_uses_final_count_for_slides_before_the_gap(tmp_path):
    from content_generator.creative import real_jar_composer as R
    calls = []
    orig = I.render_idea

    def spy(*a, **k):
        calls.append(k.get("counter"))
        return orig(*a, **k)

    I.render_idea = spy
    try:
        p1 = str(tmp_path / "carousel_slide_2_day1.jpg")
        meta = orig("bold", "SPOON IT IN", ["Not a full cup."], layout="idea_left", counter="02 / 08", out_path=p1)
        meta["counter"] = "02 / 08"
        paths = [str(tmp_path / "cover.jpg"), p1, str(tmp_path / "cta.jpg")]
        records = [{}, {"idea": {"heading": "SPOON IT IN", "support": ["Not a full cup."], "kicker": ""},
                        "meta": meta, "idx": 1}, {}]
        assert R._redraw_idea_counters(paths, records, 1) == 1
    finally:
        I.render_idea = orig
    assert calls[-1] == "02 / 03"


# ── 3. blanket distrust ──────────────────────────────────────────────────────
DISTRUST = [
    "You cannot trust an Indian jar",
    "MYTH 5: YOU CANNOT TRUST AN INDIAN JAR",
    "You can't trust Indian brands.",
    "Don't trust other brands",
    "Indian jars cannot be trusted.",
    "Other brands are dishonest",
    "Never trust supermarket coffee",
    "Most local coffee brands are fake",
]
FINE = [
    "Read the label, then trust the jar",
    "Don't trust the front label alone",
    "Trust the label on an Indian jar",
    "Indian coffee is loved across the country",
]


@pytest.mark.parametrize("text", DISTRUST)
def test_blanket_distrust_is_flagged_by_the_knock_guard(text):
    assert PT.is_blanket_distrust(text)
    assert any("distrust" in str(f) for f in PT.product_truth_findings(text))


@pytest.mark.parametrize("text", FINE)
def test_positive_or_neutral_lines_are_not_flagged(text):
    assert not PT.is_blanket_distrust(text)


def test_blanket_distrust_is_rewritten_positively():
    assert PT.rewrite_blanket_distrust("You cannot trust an Indian jar.") == "Read the label, then trust the jar."
    # DCG-28b: a "MYTH N" label becomes "FACT" so the positive line never sits under MYTH.
    assert PT.rewrite_blanket_distrust("MYTH 5: YOU CANNOT TRUST AN INDIAN JAR") == "FACT: Read the label, then trust the jar"
    assert PT.repair_text("Don't trust other brands. Read the back panel.", chicory_scope=False) == \
        "Read the label, then trust the jar. Read the back panel."
    # The gate is not lowered: unrewritten text is still flagged.
    assert PT.product_truth_findings("You cannot trust an Indian jar")


def test_on_image_guard_rewrites_distrust_and_reports_it():
    assert RC.guard("YOU CANNOT TRUST AN INDIAN JAR") == "Read the label, then trust the jar"
    assert "on_image_blanket_distrust" in RC.violations("You cannot trust an Indian jar")
    assert RC.violations("Read the label, then trust the jar") == []


def test_idea_slide_plan_shows_positive_myth_headline():
    plan, _ = I.plan_carousel(MYTHS, "purica")
    heads = [f"{p.get('kicker') or ''} {p['heading']}".strip() for p in plan]
    assert not any(PT.is_blanket_distrust(h) for h in heads)
    assert any(p.get("kicker") == "FACT" and "trust the jar" in p["heading"].lower() for p in plan)


# ── DCG-28b: MYTH kicker becomes FACT on a rewritten distrust line ───────────
@pytest.mark.parametrize("text,expected", [
    ("MYTH 5: YOU CANNOT TRUST AN INDIAN JAR", "FACT: Read the label, then trust the jar"),
    ("myth 2: you can't trust indian brands.", "fact: Read the label, then trust the jar."),
    ("Myth: Indian jars cannot be trusted", "FACT: Read the label, then trust the jar"),
    ("You cannot trust an Indian jar.", "Read the label, then trust the jar."),
])
def test_myth_label_becomes_fact_when_distrust_is_rewritten(text, expected):
    assert PT.rewrite_blanket_distrust(text) == expected
    assert "myth" not in PT.rewrite_blanket_distrust(text).lower()


def test_idea_slide_kicker_is_fact_after_distrust_rewrite():
    plan, _ = I.plan_carousel(MYTHS, "purica")
    rewritten = [p for p in plan if "trust the jar" in p["heading"].lower()]
    assert rewritten
    for p in rewritten:
        assert (p.get("kicker") or "").upper() == "FACT"
    assert not any("myth" in f"{p.get('kicker') or ''}".lower() and "trust the jar" in p["heading"].lower()
                   for p in plan)
