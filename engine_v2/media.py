"""Approved-media selection for IG/FB publishing. Fail-closed.

Only owner-approved product photos listed in config/media.json may be
used. Each item carries a public_url on the official Shopify CDN
(p3online.in store files), which serves JPEG. Packaging (2026-12-27):
Ultra Blend, Prima and Purica photos show the premium tin can with gold
lid (tall 100g / short 50g, exact PSD label artwork); Bold and Purista
photos show the lead-free glass jar. Old jar photos of tin SKUs are not
in the manifest, so they can never be selected again.
Selection follows the product named in the day's idea: only a photo that
shows that product (and no other product) may be used. If the idea names
a product with no matching approved photo, no URL is returned and IG/FB
hold safety_gate:media_url_required rather than post the wrong product.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import urllib.request
from dataclasses import dataclass
from datetime import date
from pathlib import Path

MANIFEST_PATH = Path("config/media.json")
RAW_BASE = "https://raw.githubusercontent.com/hiten-323/p3-CONTENT-gen"
_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
PUBLIC_URL_PREFIX = "https://cdn.shopify.com/s/files/1/0712/6315/8459/files/"


@dataclass(frozen=True)
class MediaItem:
    sku: str
    source_png: str
    jpeg_path: str
    alt: str
    public_url: str = ""


def load_manifest(path: Path = MANIFEST_PATH) -> list[MediaItem]:
    """Return approved items; any problem -> empty list (fail closed)."""
    try:
        data = json.loads(Path(path).read_text())
        items = []
        for raw in data["items"]:
            item = MediaItem(sku=str(raw["sku"]),
                             source_png=str(raw["source_png"]),
                             jpeg_path=str(raw["jpeg_path"]),
                             alt=str(raw["alt"]),
                             public_url=str(raw.get("public_url", "")))
            if item.public_url and not item.public_url.startswith(
                    PUBLIC_URL_PREFIX):
                return []
            # Provenance: an approved PNG already in the repo, or the
            # official store CDN itself for the 2026-12-27 tin photos.
            if not (item.source_png.startswith("brand_assets/approved_photos/")
                    or (item.source_png == "store-cdn" and item.public_url)):
                return []
            if not item.jpeg_path.startswith("brand_assets/media/") \
                    or not item.jpeg_path.endswith(".jpg"):
                return []
            items.append(item)
        return items
    except Exception:
        return []


SKU_PRODUCTS: dict[str, frozenset[str]] = {
    "bold": frozenset({"bold"}),
    "prima": frozenset({"prima"}),
    "purista": frozenset({"purista"}),
    "purica": frozenset({"purica"}),
    "ultra_blend": frozenset({"ultra_blend"}),
}
_PRODUCT_PATTERNS = (
    ("ultra_blend", re.compile(r"\bultra[\s_-]*blend\b", re.I)),
    ("bold", re.compile(r"\bbold\b", re.I)),
    ("prima", re.compile(r"\bprima\b", re.I)),
    ("purista", re.compile(r"\bpurista\b", re.I)),
    ("purica", re.compile(r"\bpurica\b", re.I)),
)


def products_named(text: str) -> frozenset[str]:
    found = {sku for sku, pat in _PRODUCT_PATTERNS if pat.search(text or "")}
    return frozenset(found)


def matching_media(text: str, pool: list[MediaItem]) -> list[MediaItem]:
    named = products_named(text)
    if not named:
        return list(pool)
    fits = [i for i in pool
            if SKU_PRODUCTS.get(i.sku) and SKU_PRODUCTS[i.sku] <= named]
    return sorted(fits, key=lambda i: -len(SKU_PRODUCTS[i.sku]))


def select_media(day: date, items: list[MediaItem] | None = None,
                 idea_text: str = "") -> MediaItem | None:
    pool = load_manifest() if items is None else items
    if not pool:
        return None
    pool = matching_media(idea_text, pool)
    if not pool:
        return None
    if products_named(idea_text):
        best = len(SKU_PRODUCTS[pool[0].sku])
        pool = [i for i in pool if len(SKU_PRODUCTS[i.sku]) == best]
    # Rotate by SKU first (adjacent days never repeat a product), then by
    # variant (e.g. tall 100g / short 50g tin) on later cycles.
    skus = list(dict.fromkeys(i.sku for i in pool))
    sku = skus[day.toordinal() % len(skus)]
    variants = [i for i in pool if i.sku == sku]
    return variants[(day.toordinal() // len(skus)) % len(variants)]


def media_url(item: MediaItem, commit_sha: str) -> str:
    if item.public_url:
        return item.public_url if item.public_url.startswith(
            PUBLIC_URL_PREFIX) else ""
    if not _SHA_RE.match(commit_sha or ""):
        return ""
    return f"{RAW_BASE}/{commit_sha}/{item.jpeg_path}"


def head_ok(url: str, opener=None) -> bool:
    if not (url.startswith("https://raw.githubusercontent.com/")
            or url.startswith(PUBLIC_URL_PREFIX)):
        return False
    try:
        if opener is not None:
            status, ctype = opener(url)
        else:
            req = urllib.request.Request(url, method="HEAD", headers={
                "User-Agent": "Mozilla/5.0 (PurePantryContentEngine)",
                "Accept": "image/jpeg, */*;q=0.8"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                status = resp.status
                ctype = resp.headers.get_content_type()
        return status == 200 and ctype == "image/jpeg"
    except Exception:
        return False


def resolve_media_url(day: date, commit_sha: str, *, check: bool = True,
                      opener=None, items: list[MediaItem] | None = None,
                      idea_text: str = "") -> str:
    pool = load_manifest() if items is None else items
    if not pool:
        return ""
    pool = matching_media(idea_text, pool)
    if not pool:
        return ""
    top = len(SKU_PRODUCTS.get(pool[0].sku, ())) if products_named(idea_text) else 0
    tier = ([i for i in pool if len(SKU_PRODUCTS.get(i.sku, ())) == top]
            if products_named(idea_text) else pool)
    rest = [i for i in pool if i not in tier]
    start = day.toordinal() % len(tier)
    order = [tier[(start + o) % len(tier)] for o in range(len(tier))] + rest
    for item in order:
        url = media_url(item, commit_sha)
        if not url:
            continue
        if check and not head_ok(url, opener=opener):
            continue
        return url
    return ""


CDN_MAX_BYTES = 15 * 1024 * 1024
CDN_CONTENT_TYPES = {"image/jpeg": "JPEG", "image/png": "PNG", "image/webp": "WEBP"}


class _NoCDNRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _cdn_path(root: Path, item: MediaItem) -> Path:
    if not re.fullmatch(r"brand_assets/media/[A-Za-z0-9_-]+\.jpg", item.jpeg_path):
        raise ValueError("unsafe cdn media path")
    if item.source_png != "store-cdn" or not item.public_url.startswith(PUBLIC_URL_PREFIX):
        raise ValueError("unapproved cdn media")
    path = root / item.jpeg_path
    record = _cdn_record(path)
    expected = (root / "brand_assets/media")
    if (expected.resolve() != root.resolve() / "brand_assets/media"
            or path.is_symlink() or record.is_symlink()):
        raise ValueError("unsafe cdn media path")
    return path


def _cdn_record(path: Path) -> Path:
    return path.with_name(path.name + ".verified.json")


def _cdn_identity(item: MediaItem) -> dict:
    return {"sku": item.sku, "public_url": item.public_url,
            "jpeg_path": item.jpeg_path}


def _download_cdn(item: MediaItem) -> bytes:
    """Download only an official store CDN image and normalize it to JPEG."""
    from PIL import Image

    if (item.source_png != "store-cdn"
            or not item.public_url.startswith(PUBLIC_URL_PREFIX)):
        raise ValueError("unapproved cdn url")
    req = urllib.request.Request(item.public_url, headers={
        "User-Agent": "Mozilla/5.0 (PurePantryContentEngine)",
        "Accept": "image/jpeg, */*;q=0.8"})
    opener = urllib.request.build_opener(_NoCDNRedirect())
    with opener.open(req, timeout=15) as resp:
        ctype = resp.headers.get_content_type()
        if resp.status != 200 or resp.geturl() != item.public_url:
            raise ValueError("unexpected cdn response")
        if ctype not in CDN_CONTENT_TYPES:
            raise ValueError("cdn response is not an image")
        data = resp.read(CDN_MAX_BYTES + 1)
    if not data or len(data) > CDN_MAX_BYTES:
        raise ValueError("invalid cdn image size")
    with Image.open(io.BytesIO(data)) as img:
        if img.format != CDN_CONTENT_TYPES[ctype]:
            raise ValueError("cdn image format mismatch")
        img.load()
        rgba = img.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.split()[3])
        bg.thumbnail((1440, 1440))
        out = io.BytesIO()
        bg.save(out, "JPEG", quality=90)
        return out.getvalue()


def _prepare_cdn_images(root: Path, items: list[MediaItem]) -> None:
    """Prepare tin images; a failure holds only the affected video."""
    import sys

    for item in items:
        if item.source_png != "store-cdn":
            continue
        try:
            path = _cdn_path(root, item)
            record = _cdn_record(path)
            # Invalidate previous preparation before attempting a new download.
            record.unlink(missing_ok=True)
            path.unlink(missing_ok=True)
        except Exception as exc:
            print(f"cdn media held: unsafe local path ({type(exc).__name__})",
                  file=sys.stderr)
            continue
        try:
            data = _download_cdn(item)
            path.write_bytes(data)
            record.write_text(json.dumps({
                **_cdn_identity(item),
                "sha256": hashlib.sha256(data).hexdigest(),
            }))
        except Exception as exc:
            for p in (record, path):
                try:
                    p.unlink(missing_ok=True)
                except OSError:
                    pass
            print(f"cdn media held: {item.jpeg_path} ({type(exc).__name__})",
                  file=sys.stderr)


def verified_cdn_image(item: MediaItem, root: Path = Path(".")) -> tuple[Path | None, str]:
    """Return the prepared image only if it still matches its manifest record."""
    try:
        root = Path(root)
        if item.source_png != "store-cdn" or item not in load_manifest(root / MANIFEST_PATH):
            return None, "video:media_not_in_approved_manifest"
        path = _cdn_path(root, item)
        if not path.is_file():
            return None, "video:cdn_media_missing"
        record = _cdn_record(path)
        if not record.is_file():
            return None, "video:cdn_media_unverified"
        saved = json.loads(record.read_text())
        data = path.read_bytes()
        expected = {**_cdn_identity(item),
                    "sha256": hashlib.sha256(data).hexdigest()}
        if saved != expected:
            return None, "video:cdn_media_unverified"
        from PIL import Image
        with Image.open(io.BytesIO(data)) as img:
            if img.format != "JPEG":
                return None, "video:cdn_media_unverified"
            img.load()
        return path, ""
    except Exception:
        return None, "video:cdn_media_unverified"


def ensure_jpegs(root: Path = Path(".")) -> list[str]:
    items = load_manifest(root / MANIFEST_PATH)
    if items and all(i.public_url for i in items):
        (root / "brand_assets/media").mkdir(parents=True, exist_ok=True)
        _prepare_cdn_images(root, items)
        return [i.public_url for i in items]
    from PIL import Image

    written = []
    for item in items:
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


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "ensure-jpegs":
        for p in ensure_jpegs():
            print(p)
    else:
        print("usage: python -m engine_v2.media ensure-jpegs")
        raise SystemExit(2)
