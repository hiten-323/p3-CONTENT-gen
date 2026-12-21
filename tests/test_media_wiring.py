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
    assert len(items) == 4
    assert all(i.source_png.startswith("brand_assets/approved_photos/")
               for i in items)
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
