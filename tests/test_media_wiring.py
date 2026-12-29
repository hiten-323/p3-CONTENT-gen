"""Approved-media wiring contracts: fail-closed, pinned, HEAD-checked."""
from datetime import date

from engine_v2.media import (MediaItem, head_ok, load_manifest, media_url,
                             resolve_media_url, select_media)

SHA = "a" * 40
ITEM = MediaItem("bold",
                 "brand_assets/approved_photos/bold/x.png",
                 "brand_assets/media/bold_100g.jpg", "Bold jar")


def test_manifest_loads_only_approved_paths():
    items = load_manifest()
    assert len(items) == 8
    assert all(i.source_png.startswith("brand_assets/approved_photos/")
               or i.source_png == "store-cdn" for i in items)
    assert all(i.jpeg_path.endswith(".jpg") for i in items)


def test_selection_deterministic_and_rotates():
    a = select_media(date(2026, 12, 22))
    b = select_media(date(2026, 12, 22))
    c = select_media(date(2026, 12, 23))
    assert a == b and a.sku != c.sku


def test_url_pinned_and_sha_validated():
    assert media_url(ITEM, SHA).endswith(
        f"/{SHA}/brand_assets/media/bold_100g.jpg")
    assert media_url(ITEM, "main") == ""
    assert media_url(ITEM, "") == ""


def test_head_check_requires_200_jpeg():
    url = media_url(ITEM, SHA)
    assert head_ok(url, opener=lambda u: (200, "image/jpeg"))
    assert not head_ok(url, opener=lambda u: (200, "image/png"))
    assert not head_ok(url, opener=lambda u: (404, "image/jpeg"))
    assert not head_ok("https://evil.example/x.jpg",
                       opener=lambda u: (200, "image/jpeg"))


def test_resolve_fails_closed():
    day = date(2026, 12, 22)
    assert resolve_media_url(day, "", items=[ITEM]) == ""
    assert resolve_media_url(day, SHA, items=[]) == ""
    assert resolve_media_url(day, SHA, items=[ITEM],
                             opener=lambda u: (404, "text/html")) == ""
    ok = resolve_media_url(day, SHA, items=[ITEM],
                           opener=lambda u: (200, "image/jpeg"))
    assert ok.startswith("https://raw.githubusercontent.com/")


def test_manifest_public_urls_official_cdn():
    items = load_manifest()
    assert all(i.public_url.startswith(
        "https://cdn.shopify.com/s/files/1/0712/6315/8459/files/")
               for i in items)
    # External route needs no commit SHA and passes HEAD gate.
    assert media_url(items[0], "") == items[0].public_url
    assert head_ok(items[0].public_url,
                   opener=lambda u: (200, "image/jpeg"))
    assert not head_ok("https://cdn.shopify.com.evil.example/x.jpg",
                       opener=lambda u: (200, "image/jpeg"))


def test_ensure_jpegs_external_route_prepares_tin_images(tmp_path, monkeypatch):
    import io
    import shutil
    from pathlib import Path
    from PIL import Image
    from engine_v2 import media
    (tmp_path / "config").mkdir()
    shutil.copy("config/media.json", tmp_path / "config/media.json")
    buf = io.BytesIO()
    Image.new("RGB", (32, 32), "white").save(buf, "JPEG")
    monkeypatch.setattr(media, "_download_cdn", lambda item: buf.getvalue())
    out = media.ensure_jpegs(tmp_path)
    assert len(out) == 8 and all(u.startswith("https://") for u in out)
    assert (tmp_path / "brand_assets/media").is_dir()
    items = media.load_manifest(tmp_path / "config/media.json")
    tins = [i for i in items if i.source_png == "store-cdn"]
    assert len(list((tmp_path / "brand_assets/media").glob("*.jpg"))) == len(tins)
    for item in tins:
        assert media.verified_cdn_image(item, tmp_path) == (
            tmp_path / item.jpeg_path, "")
