"""On-image text guards: no URLs on screen, packshot must match the copy, no clipped words.

Rules (DCG-25):
  * Full or UTM URLs never appear on an image. The bare brand domain ``p3online.in``
    is the approved on-screen form. UTM links belong in captions and descriptions.
  * The jar on the image is the SKU the copy is about. Text that names one product
    never sits on another product's packshot.
  * A single unbroken word wider than the canvas is split, never clipped off the edges.

Pure functions, no I/O, so every render path and the provenance gate can share them.
"""
from __future__ import annotations

import os
import re

BRAND_DOMAIN = "p3online.in"

# A scheme, www., or a domain followed by a path/query/fragment, or any utm_ token.
# Truncated tails ("3online.in/?utm_source=...") are caught by the domain/utm rules.
_SCHEME = re.compile(r"(?i)\S*(?:https?://|www\.)\S*")
_DOMAIN_PATH = re.compile(r"(?i)\S*\b[a-z0-9][a-z0-9-]*(?:\.[a-z0-9-]+)*\.(?:in|com|co|org|net|io|shop|store)(?:[/?#]\S*)")
_UTM = re.compile(r"(?i)\S*(?:\?|&)?utm_\w*\S*")
_QUERY = re.compile(r"\S*[?&][a-z_]+=\S*", re.I)
_LEAD_DANGLE = re.compile(r"[\s:;,\-\u2013\u2014|/]+$")

_PATTERNS = (("scheme_or_www", _SCHEME), ("domain_with_path_or_query", _DOMAIN_PATH),
             ("utm", _UTM), ("query_string", _QUERY))


def url_findings(text: str) -> list[str]:
    """Reasons ``text`` must not be drawn on an image. Bare p3online.in is allowed."""
    t = str(text or "")
    return [name for name, rx in _PATTERNS if rx.search(t)]


def strip_urls(text: str) -> str:
    """Remove every URL / UTM fragment from on-image text; keep a bare brand domain."""
    t = str(text or "")
    for _, rx in _PATTERNS:
        t = rx.sub(" ", t)
    t = re.sub(r"\s{2,}", " ", t).strip()
    return _LEAD_DANGLE.sub("", t).strip()


def drop_url_lines(text: str) -> str:
    """Caption lines that carry a URL are CTA lines for the caption, not for the image."""
    keep = [ln for ln in str(text or "").splitlines() if ln.strip() and not url_findings(ln)]
    return "\n".join(keep)


def split_long_word(measure, word: str, max_w: float) -> list[str]:
    """Break one over-wide word into chunks that each fit ``max_w``.

    ``measure(s)`` returns the rendered width of ``s``.
    """
    if not word or measure(word) <= max_w:
        return [word] if word else []
    chunks, cur = [], ""
    for ch in word:
        if cur and measure(cur + ch) > max_w:
            chunks.append(cur)
            cur = ch
        else:
            cur += ch
    if cur:
        chunks.append(cur)
    return chunks


# ── product / packshot agreement ─────────────────────────────────────────────
_SKU_WORDS = (
    ("ultra_blend", re.compile(r"\bultra[\s_-]*blend\b|\bultra\b", re.I)),
    ("bold", re.compile(r"\bbold\b", re.I)),
    ("purista", re.compile(r"\bpurista\b", re.I)),
    ("purica", re.compile(r"\bpurica\b", re.I)),
    ("prima", re.compile(r"\bprima\b", re.I)),
)
SKUS = tuple(s for s, _ in _SKU_WORDS)


def resolve_sku(product) -> str | None:
    """Canonical SKU slug for a product name/slug/path, or None when it names none."""
    t = str(product or "")
    spaced = t.replace("_", " ")
    for sku, rx in _SKU_WORDS:
        if rx.search(t) or rx.search(spaced):
            return sku
    return None


def named_skus(text: str) -> set[str]:
    """Every SKU the on-image text names."""
    t = str(text or "")
    return {s for s, rx in _SKU_WORDS if rx.search(t)}


def jar_sku_from_path(path) -> str | None:
    """SKU of the jar photo a render used (``puritybeans_<sku>_100g_front.png`` or ``.../<sku>/...``)."""
    p = str(path or "").replace("\\", "/").lower()
    base = os.path.basename(p)
    for s in SKUS:
        if f"puritybeans_{s}_" in base:
            return s
    for s in SKUS:
        if f"/{s}/" in p:
            return s
        if re.search(rf"(?:^|[/_]){s}[_.]", base):
            return s
    return None


def product_mismatch(text: str, jar, expected_product=None) -> list[str]:
    """Findings when the packshot is not the product the copy is about.

    ``jar`` is a jar-photo path or a SKU slug. ``expected_product`` is the piece's
    resolved SKU (featured_product). Text naming several SKUs (a range line) is fine
    as long as the packshot is one of them.
    """
    jar_sku = jar_sku_from_path(jar) or resolve_sku(jar)
    if not jar_sku:
        return []
    out = []
    want = resolve_sku(expected_product)
    if want and want != jar_sku:
        out.append(f"packshot_{jar_sku}_but_piece_is_{want}")
    named = named_skus(text)
    if named and jar_sku not in named:
        out.append(f"packshot_{jar_sku}_but_text_names_{'+'.join(sorted(named))}")
    return out
