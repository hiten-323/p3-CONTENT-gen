"""DCG-25: no URLs on images, packshot must match the copy, no clipped words.

Regression for the live 8 Dec instagram_post: the image carried the caption's
"Restock Bold: https://p3online.in/?utm_..." CTA line (clipped off both edges) over a
Purica packshot while the copy was about Bold. Mocked / offline: no network, no LLM.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from content_generator.creative import onscreen_guard as og  # noqa: E402

LIVE_CTA = "Restock Bold: https://p3online.in/?utm_source=instagram&utm_medium=post&utm_campaign=202610"
LIVE_CAPTION = (
    "The grey film floating on your 4 PM office mug is not cream. It is undissolved granules.\n\n"
    "Comment BOLD if you have been doing milk-first this whole time.\n\n"
    "Follow @purepantryprovisions for the small order-of-operations fixes that change your daily cup.\n\n"
    + LIVE_CTA
)
HEADLINE = "The grey film floating on your 4 PM office mug is not cream."


# ── URL guard ────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("text", [
    LIVE_CTA,
    "https://p3online.in/?utm_source=instagram",
    "http://p3online.in",
    "www.p3online.in",
    "3online.in/?utm_source=instagram&utm_medium=post&utm_campaign=",   # clipped tail seen on the live post
    "p3online.in/products/bold",
    "p3online.in?utm_campaign=x",
    "utm_source=instagram",
    "shop.example.com/page",
])
def test_urls_are_found_and_stripped(text):
    assert og.url_findings(text)
    cleaned = og.strip_urls(text)
    assert not og.url_findings(cleaned)
    for bad in ("http", "www", "utm_", "?utm", "/?", "="):
        assert bad not in cleaned


@pytest.mark.parametrize("text", [
    "p3online.in",
    "PURITY BEANS  |  PURE COFFEE  |  p3online.in",
    "Shop p3online.in today.",
    "Follow @purepantryprovisions",
    "Wait 90 seconds. Water drops to roughly 82.",
])
def test_bare_brand_domain_and_plain_text_are_allowed(text):
    assert og.url_findings(text) == []
    assert " ".join(og.strip_urls(text).split()) == " ".join(text.split())


def test_live_cta_loses_the_link_and_the_dangling_colon():
    assert og.strip_urls(LIVE_CTA) == "Restock Bold"


def test_url_lines_are_dropped_before_the_on_image_subtext_is_chosen():
    kept = og.drop_url_lines(LIVE_CAPTION)
    assert "utm_" not in kept and "http" not in kept
    assert kept.split("\n")[-1].startswith("Follow @purepantryprovisions")


# ── overflow ─────────────────────────────────────────────────────────────────
def test_over_wide_word_is_split_to_fit():
    measure = lambda s: 10 * len(s)  # noqa: E731
    chunks = og.split_long_word(measure, "ABCDEFGHIJKLMNOP", 55)
    assert "".join(chunks) == "ABCDEFGHIJKLMNOP"
    assert all(measure(c) <= 55 for c in chunks) and len(chunks) > 1
    assert og.split_long_word(measure, "short", 100) == ["short"]
    assert og.split_long_word(measure, "", 100) == []


def test_composer_wrap_never_returns_a_line_wider_than_the_canvas():
    from PIL import Image, ImageDraw
    from content_generator.creative.real_jar_composer import _font, _wrap, _wrap_lines
    draw = ImageDraw.Draw(Image.new("RGB", (1080, 1080)))
    font = _font("body", 30)
    token = "Supercalifragilisticexpialidocious" * 4
    for fn in (_wrap, _wrap_lines):
        lines = fn(draw, f"Short {token} end", font, 900)
        assert lines and all(draw.textlength(ln, font=font) <= 900 + 1 for ln in lines)


def test_approved_photos_wrap_and_clean():
    from PIL import Image, ImageDraw
    from content_generator.creative import approved_photos as ap
    from content_generator.creative.real_jar_composer import _font
    draw = ImageDraw.Draw(Image.new("RGB", (1080, 1080)))
    font = _font("body", 30)
    lines = ap._wrap(draw, "x" * 200, font, 800)
    assert all(draw.textlength(ln, font=font) <= 801 for ln in lines)
    assert not og.url_findings(ap._clean(LIVE_CTA))


# ── packshot / copy agreement ────────────────────────────────────────────────
def test_resolve_sku_and_jar_sku():
    assert og.resolve_sku("Bold") == "bold"
    assert og.resolve_sku("Purity Beans Purica 100g") == "purica"
    assert og.resolve_sku("ultra_blend") == "ultra_blend"
    assert og.resolve_sku("gourmet_duo") is None
    assert og.jar_sku_from_path("brand_assets/puritybeans_purica_100g_front.png") == "purica"
    assert og.jar_sku_from_path("brand_assets/approved_photos/bold/bold_100g_cutout_wide_hires.png") == "bold"
    assert og.jar_sku_from_path("brand_assets/puritybeans_ultra_blend_50g_side.png") == "ultra_blend"


def test_text_naming_bold_on_a_purica_packshot_is_rejected():
    purica = "brand_assets/puritybeans_purica_100g_front.png"
    bad = og.product_mismatch(f"{HEADLINE} Restock Bold", purica, "Bold")
    assert any("packshot_purica_but_piece_is_bold" in b for b in bad)
    assert any("packshot_purica_but_text_names_bold" in b for b in bad)
    # matching jar, a range line naming several SKUs, and copy naming no SKU all pass
    bold = "brand_assets/puritybeans_bold_100g_front.png"
    assert og.product_mismatch(f"{HEADLINE} Restock Bold", bold, "Bold") == []
    assert og.product_mismatch("Bold, Purista, Purica and Prima are pure coffee", bold, "Bold") == []
    assert og.product_mismatch(HEADLINE, bold, None) == []
    assert og.product_mismatch("Purica is freeze-dried", bold, None)


# ── real renders (offline) ───────────────────────────────────────────────────
@pytest.fixture
def render_env(monkeypatch, tmp_path):
    from content_generator.creative import jar_provenance as jp
    from content_generator.creative import real_jar_composer as rjc
    monkeypatch.setenv("APPROVED_PHOTOS_ONLY", "0")           # exercise the composer path the live post used
    monkeypatch.setenv("CREATIVE_ASSET_DATE", "2026-12-08")
    monkeypatch.setattr(rjc, "_OUT_DIR", str(tmp_path))
    monkeypatch.setattr(jp, "_OUT_DIR", str(tmp_path))
    monkeypatch.setattr(jp, "_PROVENANCE_FILE", str(tmp_path / "jar_provenance.json"))
    monkeypatch.setattr(jp, "_MEMORY_REGISTRY", {})
    return jp, rjc


def _spy_text(monkeypatch):
    from PIL import ImageDraw
    seen = []
    orig = ImageDraw.ImageDraw.text

    def spy(self, xy, text, *a, **k):
        seen.append(str(text))
        return orig(self, xy, text, *a, **k)
    monkeypatch.setattr(ImageDraw.ImageDraw, "text", spy)
    return seen


def test_live_instagram_post_case_renders_no_url_and_the_bold_jar(render_env, monkeypatch):
    jp, rjc = render_env
    seen = _spy_text(monkeypatch)
    path = rjc.compose_post_image(headline=HEADLINE, body=LIVE_CTA, day=341, idx=1, width=1080,
                                  height=1080, product="Bold", label="instagram_post_day341")
    assert path and os.path.exists(path)
    assert seen and not [t for t in seen if og.url_findings(t)], seen
    assert "p3online.in" in " ".join(seen)                    # the plain footer domain stays
    entry = jp._load_registry()[jp._canonical_key(path)]
    assert og.jar_sku_from_path(entry["jar_asset_id"]) == "bold"
    assert entry["expected_product"] == "bold" and not og.url_findings(entry["on_image_text"])
    assert jp.verify_jar_provenance(path)["verified"] is True


def test_live_case_without_a_product_is_rejected_instead_of_posting_the_wrong_jar(render_env):
    jp, rjc = render_env
    # the day/idx of the live post: the rotation lands on Purica
    first = rjc.pick_jar_photo(341, 1, None, overlay_safe=True)
    assert og.jar_sku_from_path(first) == "purica"
    out = rjc.compose_post_image(headline=HEADLINE, body="Restock Bold", day=341, idx=1,
                                 width=1080, height=1080, label="instagram_post_day341")
    assert out is None


@pytest.mark.parametrize("product,sku", [("Bold", "bold"), ("purica", "purica"), ("Purista", "purista"),
                                         ("ultra_blend", "ultra_blend")])
@pytest.mark.parametrize("safe", [True, False])
def test_jar_pick_keeps_the_copys_sku(render_env, product, sku, safe):
    _, rjc = render_env
    for day in range(0, 12):
        for idx in range(3):
            assert og.jar_sku_from_path(rjc.pick_jar_photo(day, idx, product, overlay_safe=safe)) == sku


# ── provenance gate ──────────────────────────────────────────────────────────
def _fake_render(tmp_path, name="a.jpg"):
    from PIL import Image
    p = tmp_path / name
    Image.new("RGB", (64, 64), (10, 20, 30)).save(p)
    return str(p)


def test_gate_rejects_url_text_wrong_packshot_and_passes_legacy_entries(render_env, tmp_path):
    jp, _ = render_env
    purica = os.path.join("brand_assets", "puritybeans_purica_100g_front.png")
    img = _fake_render(tmp_path, "url.jpg")
    jp.record_jar_provenance(img, purica, "real_jar", on_image_text=LIVE_CTA)
    res = jp.verify_jar_provenance(img)
    assert res["verified"] is False and res["reason"].startswith("on_image_url:")

    img2 = _fake_render(tmp_path, "mismatch.jpg")
    jp.record_jar_provenance(img2, purica, "real_jar", on_image_text="Restock Bold", expected_product="bold")
    res = jp.verify_jar_provenance(img2)
    assert res["verified"] is False and res["reason"].startswith("packshot_product_mismatch:")

    img3 = _fake_render(tmp_path, "ok.jpg")
    jp.record_jar_provenance(img3, purica, "real_jar", on_image_text="Purica is freeze-dried", expected_product="purica")
    assert jp.verify_jar_provenance(img3)["verified"] is True

    img4 = _fake_render(tmp_path, "legacy.jpg")      # recorded before DCG-25: no text fields
    jp.record_jar_provenance(img4, purica, "real_jar")
    assert jp.verify_jar_provenance(img4)["verified"] is True


def test_text_card_slides_skip_the_packshot_check_but_not_the_url_check(render_env, tmp_path):
    jp, _ = render_env
    purista = os.path.join("brand_assets", "puritybeans_purista_100g_front.png")
    card = _fake_render(tmp_path, "card.jpg")
    jp.record_jar_provenance(card, purista, "real_jar", on_image_text="Purity Beans Bold is one ingredient",
                             jar_visible=False)
    assert jp.verify_jar_provenance(card)["verified"] is True
    leak = _fake_render(tmp_path, "leak.jpg")
    jp.record_jar_provenance(leak, purista, "real_jar", on_image_text=LIVE_CTA, jar_visible=False)
    assert jp.verify_jar_provenance(leak)["reason"].startswith("on_image_url:")


def test_suite_check_used_before_posting_reports_the_reason(render_env, tmp_path):
    jp, _ = render_env
    purica = os.path.join("brand_assets", "puritybeans_purica_100g_front.png")
    img = _fake_render(tmp_path, "s.jpg")
    jp.record_jar_provenance(img, purica, "real_jar", on_image_text="Restock Bold", expected_product="bold")
    ok, issues = jp.verify_creative_suite([img])
    assert ok is False and "packshot_product_mismatch" in issues[0]


def test_derived_crops_inherit_the_text_checks(render_env, tmp_path):
    jp, _ = render_env
    bold = os.path.join("brand_assets", "puritybeans_bold_100g_front.png")
    src = _fake_render(tmp_path, "src.jpg")
    jp.record_jar_provenance(src, bold, "real_jar", on_image_text="Restock Bold", expected_product="bold")
    derived = _fake_render(tmp_path, "crop.jpg")
    assert jp.inherit_provenance(derived, src)["asset_real_jar_verified"]
    entry = jp._load_registry()[jp._canonical_key(derived)]
    assert entry["on_image_text"] == "Restock Bold" and entry["expected_product"] == "bold"


# ── daily wiring ─────────────────────────────────────────────────────────────
def test_daily_instagram_post_uses_url_free_subtext_and_the_pieces_sku():
    src = open(os.path.join(os.path.dirname(__file__), "..", "content_generator", "scheduler", "daily.py"),
               encoding="utf-8").read()
    block = src[src.index("# Instagram feed post image"):src.index("# Facebook post image")]
    assert "drop_url_lines" in block
    assert block.count("product=ig_product or None") == 2     # Gemini scene and the card composer
    assert '_caption_text.split("\\n")[-1]' in block
