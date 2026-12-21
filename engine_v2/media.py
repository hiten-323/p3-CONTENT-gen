"""Approved-media selection for IG/FB publishing. Fail-closed.

Only owner-approved real jar photos listed in config/media.json may be
used. The manifest points at the approved PNG sources already in
brand_assets/approved_photos/ (manifest.json there: not blocked,
ig_post/fb allowed). Instagram containers require JPEG, so the daily
workflow converts the approved PNGs to brand_assets/media/*.jpg and
commits them before publishing; the public URL is pinned to that
commit on raw.githubusercontent.com. No AI-invented packaging, no
unapproved image, no secret needed.

Selection is deterministic by date (rotation across approved SKUs).
Missing/invalid manifest, missing commit SHA, or a HEAD check that is
not 200 image/jpeg -> no media URL -> pieces hold
safety_gate:media_url_required (held, not failed).
"""
from __future__ import annotations

import json
import re
import urllib.request
from dataclasses import dataclass
from datetime import date
from pathlib import Path

MANIFEST_PATH = Path("config/media.json")
RAW_BASE = "https://raw.githubusercontent.com/hiten-323/p3-CONTENT-gen"
_SHA_RE = re.compile(r"^[0-9a-f]{40}$")


@dataclass(frozen=True)
class MediaItem:
    sku: str
    source_png: str   # approved source already in repo
    jpeg_path: str    # converted JPEG committed by workflow
    alt: str


def load_manifest(path: Path = MANIFEST_PATH) -> list[MediaItem]:
    """Return approved items; any problem -> empty list (fail closed)."""
    try:
        data = json.loads(Path(path).read_text())
        items = []
        for raw in data["items"]:
            item = MediaItem(sku=str(raw["sku"]),
                             source_png=str(raw["source_png"]),
                             jpeg_path=str(raw["jpeg_path"]),
                             alt=str(raw["alt"]))
            if not item.source_png.startswith("brand_assets/approved_photos/"):
                return []
            if not item.jpeg_path.startswith("brand_assets/media/") \
                    or not item.jpeg_path.endswith(".jpg"):
                return []
            items.append(item)
        return items
    except Exception:
        return []


def select_media(day: date, items: list[MediaItem] | None = None) -> MediaItem | None:
    pool = load_manifest() if items is None else items
    if not pool:
        return None
    return pool[day.toordinal() % len(pool)]


def media_url(item: MediaItem, commit_sha: str) -> str:
    """Commit-pinned public URL; invalid SHA -> empty (fail closed)."""
    if not _SHA_RE.match(commit_sha or ""):
        return ""
    return f"{RAW_BASE}/{commit_sha}/{item.jpeg_path}"


def head_ok(url: str, opener=None) -> bool:
    """True only for HTTP 200 with an image/jpeg content type."""
    if not url.startswith("https://raw.githubusercontent.com/"):
        return False
    try:
        if opener is not None:
            status, ctype = opener(url)
        else:
            req = urllib.request.Request(url, method="HEAD")
            with urllib.request.urlopen(req, timeout=15) as resp:  # noqa: S310
                status = resp.status
                ctype = resp.headers.get_content_type()
        return status == 200 and ctype == "image/jpeg"
    except Exception:
        return False


def resolve_media_url(day: date, commit_sha: str, *, check: bool = True,
                      opener=None, items: list[MediaItem] | None = None) -> str:
    """Selected, pinned, HEAD-checked media URL or '' (hold)."""
    item = select_media(day, items)
    if item is None:
        return ""
    url = media_url(item, commit_sha)
    if not url:
        return ""
    if check and not head_ok(url, opener=opener):
        return ""
    return url


def ensure_jpegs(root: Path = Path(".")) -> list[str]:
    """Convert approved PNG sources to JPEGs (workflow step, needs Pillow).

    Resize only, white background, quality 90, max 1440px. Returns the
    jpeg paths written/present. Raises on missing source so the
    workflow fails closed before any publish attempt.
    """
    from PIL import Image  # workflow installs Pillow; not a runtime dep

    written = []
    for item in load_manifest(root / MANIFEST_PATH):
        src = root / item.source_png
        dst = root / item.jpeg_path
        if dst.exists():
            written.append(item.jpeg_path)
            continue
        if not src.exists():
            raise FileNotFoundError(item.source_png)
        dst.parent.mkdir(parents=True, exist_ok=True)
        with Image.open(src) as img:
            img = img.convert("RGBA")
            bg = Image.new("RGB", img.size, (255, 255, 255))
            bg.paste(img, mask=img.split()[3])
            bg.thumbnail((1440, 1440))
            bg.save(dst, "JPEG", quality=90)
        written.append(item.jpeg_path)
    if not written:
        raise RuntimeError("no approved media in manifest")
    return written


if __name__ == "__main__":  # workflow: python -m engine_v2.media ensure-jpegs
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "ensure-jpegs":
        for p in ensure_jpegs():
            print(p)
    else:
        print("usage: python -m engine_v2.media ensure-jpegs")
        raise SystemExit(2)
