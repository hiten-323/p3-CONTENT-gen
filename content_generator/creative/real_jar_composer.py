"""
Real Jar Composer — brand images built FROM actual jar photos, not AI guesses.

Why this exists:
  FLUX / Pollinations are text-to-image APIs. They cannot see reference
  images — listing file paths in the prompt does nothing. Result: invented
  jars with gibberish labels posted to Instagram.

This module guarantees the real product:
  - Base: an actual photo from brand_assets/puritybeans_*.png
    (product-aware, rotates through products/sizes/angles by day+slide
    so no two posts look the same)
  - Canvas: brand palette (#0D0905 espresso, #C8962E gold, #F5EED8 cream)
  - Overlay: slide headline + body + Purity Beans / p3online.in footer
  - Pillow only — works on any runner, zero API calls, zero hallucination.
"""
from __future__ import annotations
import logging
import os
import re
import unicodedata

logger = logging.getLogger(__name__)

_OUT_DIR = os.getenv("CREATIVE_OUTPUT_DIR", os.path.join("output", "creative"))
_ASSETS  = "brand_assets"

_BG     = (13, 9, 5)        # #0D0905 espresso black
_GOLD   = (200, 150, 46)    # #C8962E
_CREAM  = (245, 238, 216)   # #F5EED8
_MUTED  = (170, 150, 120)

_THEMES = [
    # 0: Espresso Obsidian (Deep roast espresso dark canvas, warm amber softbox glow, gold accents)
    {
        "bg": (13, 9, 6),
        "bg_top": (13, 9, 6),
        "bg_mid": (22, 15, 10),
        "table_top": (28, 19, 13),
        "table_bot": (16, 11, 8),
        "horizon": (140, 95, 45),
        "spotlight": (105, 68, 28),
        "pill_bg": (22, 15, 10, 220),
        "pill_border": (212, 163, 64, 230),
        "pill_text": (245, 225, 175),
        "accent": (212, 163, 64),
        "text_primary": (255, 248, 238),
        "text_body": (225, 208, 182),
        "footer_bg": (14, 10, 7),
    },
    # 1: Roasted Mocha & Velvet Walnut (Rich dark cocoa tone, warm honey studio light)
    {
        "bg": (18, 11, 8),
        "bg_top": (18, 11, 8),
        "bg_mid": (32, 20, 14),
        "table_top": (38, 24, 16),
        "table_bot": (22, 14, 10),
        "horizon": (160, 110, 55),
        "spotlight": (120, 75, 32),
        "pill_bg": (26, 17, 12, 220),
        "pill_border": (225, 175, 75, 230),
        "pill_text": (250, 232, 185),
        "accent": (225, 175, 75),
        "text_primary": (255, 250, 242),
        "text_body": (230, 215, 190),
        "footer_bg": (18, 12, 8),
    },
    # 2: Artisan Cafe Copper (Warm roasted hazelnut with copper-amber directional studio lighting)
    {
        "bg": (20, 13, 10),
        "bg_top": (20, 13, 10),
        "bg_mid": (36, 22, 16),
        "table_top": (32, 21, 15),
        "table_bot": (18, 12, 8),
        "horizon": (150, 100, 50),
        "spotlight": (115, 70, 30),
        "pill_bg": (28, 18, 12, 220),
        "pill_border": (205, 155, 60, 230),
        "pill_text": (245, 225, 180),
        "accent": (205, 155, 60),
        "text_primary": (252, 246, 236),
        "text_body": (220, 205, 180),
        "footer_bg": (16, 11, 7),
    },
    # 3: Alabaster Latte Luxury (Warm ivory/latte studio wall with dark espresso table contrast)
    {
        "bg": (244, 238, 228),
        "bg_top": (244, 238, 228),
        "bg_mid": (235, 225, 210),
        "table_top": (42, 28, 18),
        "table_bot": (26, 17, 11),
        "horizon": (180, 130, 70),
        "spotlight": (255, 248, 235),
        "pill_bg": (32, 22, 15, 230),
        "pill_border": (195, 145, 45, 230),
        "pill_text": (245, 230, 195),
        "accent": (195, 145, 45),
        "text_primary": (24, 16, 11),
        "text_body": (65, 48, 35),
        "footer_bg": (22, 15, 10),
    },
]

_PRODUCTS = ["ultra_blend", "bold", "purista", "purica"]
_SIZES    = ["100g", "50g"]
_ANGLES   = ["front", "lifestyle", "side", "variant"]



import contextvars as _cv

# The day's featured jar for every slide of one carousel (DCG-26). Unset means
# each renderer falls back to the day's rotation, never a fixed jar.
_carousel_product: _cv.ContextVar = _cv.ContextVar("carousel_product", default="")
# DCG-27: the planned idea card for the middle slide being rendered (None = cover/CTA).
_idea_spec: _cv.ContextVar = _cv.ContextVar("idea_spec", default=None)
_prev_idea_layout: _cv.ContextVar = _cv.ContextVar("prev_idea_layout", default=None)
_idea_result: _cv.ContextVar = _cv.ContextVar("idea_result", default=None)
_carousel_overflow: _cv.ContextVar = _cv.ContextVar("carousel_overflow", default=[])


def carousel_caption_overflow() -> list[str]:
    """Sentences from middle slides that did not make it onto a slide (DCG-27)."""
    return list(_carousel_overflow.get() or [])


def compose_carousel_slides(slides: list[dict], day: int, product: str | None = None) -> list[str]:
    """
    Renders high-converting, professional 1080x1080 carousel slides:
      - Slide 1: Hero Cover with hook badge, headline, authentic jar, and 'SWIPE ->' cue.
      - Middle Slides: Editorial informational & comparison cards with slide numbers and progress tracking.
      - Final Slide: Outro CTA with Save & Share prompts and product staging.
    """
    paths = []
    total_slides = len(slides)
    _tok = _carousel_product.set(str(product or ""))
    try:
        return _compose_slides(slides, day, total_slides, paths, product)
    finally:
        _carousel_product.reset(_tok)


def _render_idea_slide(idea, day, idx, total_slides, width, height, label):
    from content_generator.creative import idea_slides as _is
    from content_generator.creative.sku_rotation import norm as _norm, sku_for_render as _sfr
    from content_generator.core.ist_dates import today_ist
    sku = _norm(_carousel_product.get()) or _sfr(day)
    date_str = (os.getenv("CREATIVE_ASSET_DATE") or "").strip()[:10] or today_ist().isoformat()
    out_dir = os.getenv("CREATIVE_OUTPUT_DIR", os.path.join("output", "creative"))
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"{label}_{date_str}.jpg")
    prev = _prev_idea_layout.get()
    meta = _is.choose_and_render(sku, idea["heading"], idea.get("support") or [], kicker=idea.get("kicker") or "",
                                 width=width, height=height, seed=day * 3 + idx, previous_layout=prev,
                                 counter=f"{idx + 1:02d} / {total_slides:02d}", out_path=path)
    if not meta:
        return None
    meta["counter"] = f"{idx + 1:02d} / {total_slides:02d}"
    meta["seed"] = day * 3 + idx
    _prev_idea_layout.set(meta["layout"])
    _idea_result.set(meta)
    try:
        from content_generator.creative.jar_provenance import record_jar_provenance
        from content_generator.creative import premium_cards as _pc
        jar_asset = _pc.official_jar_asset(sku) if sku in _pc.CUTOUTS else None
        if jar_asset:
            record_jar_provenance(path, jar_asset_id=jar_asset, render_source="approved_photo",
                                  on_image_text=meta.get("drawn_text", ""), expected_product=sku,
                                  jar_visible=bool(meta.get("jar_drawn")))
    except Exception as e:
        logger.debug("[idea] provenance skipped: %s", e)
    return path


def _compose_slides(slides, day, total_slides, paths, product):
    from content_generator.creative import idea_slides as _is
    from content_generator.creative.sku_rotation import norm as _norm
    planned = None
    if os.getenv("IDEA_SLIDES", "1") != "0" and len([x for x in slides if (x if isinstance(x, str) else (x.get("heading") or x.get("title")))]) >= 3:
        try:
            planned, overflow = _is.plan_carousel(slides, _norm(product) or None)
            _carousel_overflow.set(list(overflow))
        except Exception as e:
            logger.warning("[idea] planning failed, rendering slides as given: %s", e)
            planned = None
    if planned:
        _prev_idea_layout.set(None)
        total_slides = len(planned)
        overflow = list(_carousel_overflow.get())
        records = []  # DCG-28: per rendered path, so a skipped slide's counter can be redrawn
        for i, item in enumerate(planned):
            idea = item if item["kind"] == "idea" else None
            if idea is not None:
                idea = dict(idea)
            tok = _idea_spec.set(idea)
            rtok = _idea_result.set(None)
            try:
                p = compose_carousel_slide(
                    product=product or None, heading=item["heading"],
                    body=item["body"], day=day, idx=i, total_slides=total_slides, width=1080, height=1080,
                    label=f"carousel_slide_{i+1}_day{day}")
                res = _idea_result.get()
            finally:
                _idea_spec.reset(tok)
                _idea_result.reset(rtok)
            if i == 0 and idea is None and not p and _static_gate_on():
                logger.error("[real_jar] carousel held: cover slide did not clear the 8.0 visual gate")
                return []
            if idea is not None:
                if p and res:
                    overflow.extend(res.get("dropped_support") or [])
                elif not p:
                    # No idea layout passed: keep the copy for the caption rather than
                    # falling back to the old document-style middle card.
                    overflow.extend([idea["heading"]] + list(idea.get("support") or []))
                    continue
            if p:
                paths.append(p)
                records.append({"idea": idea, "meta": res, "idx": i})
        _carousel_overflow.set(overflow)
        if len(paths) != len(planned):
            paths, records = _close_slide_gaps(paths, day, records)
            _redraw_idea_counters(paths, records, day)
        return paths
    for i, slide in enumerate(slides):
        if isinstance(slide, str):
            heading, body = slide, ""
        else:
            heading = str(slide.get("heading") or slide.get("title") or "")
            body = str(slide.get("body") or "")
        if not heading:
            continue
        p = compose_carousel_slide(
            product=product or None,
            heading=heading,
            body=body,
            day=day,
            idx=i,
            total_slides=total_slides,
            width=1080,
            height=1080,
            label=f"carousel_slide_{i+1}_day{day}",
        )
        if not p and not paths and _static_gate_on():
            logger.error("[real_jar] carousel held: cover slide did not clear the 8.0 visual gate")
            return []
        if p:
            paths.append(p)
    return paths


def _static_gate_on() -> bool:
    from content_generator.creative import static_gate as _sg
    return _sg.enabled()


def _redraw_idea_counters(paths, records, day):
    """DCG-28: redraw each idea slide's "NN / TT" counter with the final position and total.

    Only runs after a slide was skipped. Each idea slide is re-rendered in place with the
    layout and palette it already had, so only the counter text changes. Returns the number
    of slides redrawn.
    """
    from content_generator.creative import idea_slides as _is
    total = len(paths)
    redrawn = 0
    for pos, (path, rec) in enumerate(zip(paths, records)):
        idea, meta = rec.get("idea"), rec.get("meta")
        if idea is None or not meta:
            continue
        counter = f"{pos + 1:02d} / {total:02d}"
        if meta.get("counter") == counter:
            continue
        support = list(meta.get("support") or idea.get("support") or [])
        tmp = f"{os.path.splitext(path)[0]}__recount{os.path.splitext(path)[1]}"
        try:
            new_meta = _is.render_idea(
                meta["sku"], idea["heading"], support, kicker=idea.get("kicker") or "",
                layout=meta["layout"], palette_idx=meta.get("palette", 0),
                seed=meta.get("seed", day * 3 + rec["idx"]), counter=counter,
                show_jar=_is.jar_allowed(
                    meta["sku"], f"{idea.get('kicker') or ''} {idea['heading']} {' '.join(support)}"),
                out_path=tmp)
        except Exception as e:
            logger.warning("[idea] counter redraw failed for %s: %s", path, e)
            continue
        import shutil
        shutil.move(tmp, path)
        try:
            from content_generator.creative.jar_provenance import record_jar_provenance
            from content_generator.creative import premium_cards as _pc
            jar_asset = _pc.official_jar_asset(meta["sku"]) if meta["sku"] in _pc.CUTOUTS else None
            if jar_asset:
                record_jar_provenance(path, jar_asset_id=jar_asset, render_source="approved_photo",
                                      on_image_text=new_meta.get("drawn_text", ""), expected_product=meta["sku"],
                                      jar_visible=bool(new_meta.get("jar_drawn")))
        except Exception as e:
            logger.debug("[idea] provenance skipped: %s", e)
        new_meta["counter"] = counter
        rec["meta"] = new_meta
        redrawn += 1
    return redrawn


def _close_slide_gaps(paths, day, records=None):
    """Rename rendered slides to consecutive numbers when an idea slide was skipped.

    The publisher groups files by the number in ``carousel_slide_N``; a gap is harmless
    but a CTA numbered higher than the deck is confusing. Provenance is inherited.
    """
    import shutil
    out = []
    for new_pos, path in enumerate(paths, start=1):
        base = os.path.basename(path)
        m = re.search(r"carousel_slide_(\d+)", base)
        if not m or int(m.group(1)) == new_pos:
            out.append(path)
            continue
        new_path = os.path.join(os.path.dirname(path), base[:m.start(1)] + str(new_pos) + base[m.end(1):])
        shutil.copyfile(path, new_path)
        try:
            from content_generator.creative.jar_provenance import inherit_provenance
            inherit_provenance(new_path, path)
        except Exception as e:
            logger.debug("[idea] provenance inherit skipped: %s", e)
        try:
            os.remove(path)
        except OSError:
            pass
        out.append(new_path)
    if records is not None:
        return out, list(records)
    return out



def _all_jar_photos() -> list[str]:
    paths = []
    for p in _PRODUCTS:
        for s in _SIZES:
            for a in _ANGLES:
                fp = os.path.join(_ASSETS, f"puritybeans_{p}_{s}_{a}.png")
                if os.path.exists(fp):
                    paths.append(fp)
    return paths


# ── Overlay safety ────────────────────────────────────────────────────────────
# brand_assets/ holds two different kinds of file under the same naming scheme:
#
#   1. studio shots  — jar on a white sweep. The composer owns the whole canvas,
#                      so a headline can go anywhere. Detectable with certainty.
#   2. finished creatives — full-bleed images that ALREADY carry their own
#                      headline, feature bullets and footer (the agency deliverables).
#                      Drawing our headline on top collides with theirs.
#
# The filename says nothing about which is which — puritybeans_bold_50g_lifestyle
# is a finished creative, puritybeans_bold_100g_lifestyle is a clean photo. So the
# rule is safe-by-default: only provably-clean assets receive text. A full-bleed
# photo the founder KNOWS is text-free can be opted in via brand_assets/overlay_safe.txt.
_OVERLAY_SAFE_LIST = os.path.join(_ASSETS, "overlay_safe.txt")
_overlay_safe_cache: dict[str, bool] = {}


def _explicit_overlay_safe() -> set[str]:
    """Filenames the founder has opted in (one per line, '#' comments allowed)."""
    names: set[str] = set()
    if not os.path.exists(_OVERLAY_SAFE_LIST):
        return names
    try:
        with open(_OVERLAY_SAFE_LIST, "r", encoding="utf-8") as f:
            for line in f:
                line = line.split("#", 1)[0].strip()
                if line:
                    names.add(line)
    except Exception as e:
        logger.warning("[real_jar] could not read %s: %s", _OVERLAY_SAFE_LIST, e)
    return names


def _has_white_background(path: str) -> bool:
    """True when all four corners are white — i.e. a studio sweep, not full-bleed."""
    try:
        from PIL import Image
        im = Image.open(path).convert("RGB")
        w, h = im.size
        for (x, y) in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)):
            bx = max(0, min(x - 12, w - 24))
            by = max(0, min(y - 12, h - 24))
            patch = im.crop((bx, by, bx + 24, by + 24)).resize((1, 1)).getpixel((0, 0))
            if min(patch) <= 235:
                return False
        return True
    except Exception as e:
        logger.debug("[real_jar] background probe failed for %s: %s", path, e)
        return False


def is_overlay_safe(path: str) -> bool:
    """Can we draw a headline over this asset without colliding with baked-in copy?"""
    key = os.path.basename(path)
    if key not in _overlay_safe_cache:
        _overlay_safe_cache[key] = key in _explicit_overlay_safe() or _has_white_background(path)
    return _overlay_safe_cache[key]


def pick_jar_photo(day: int, idx: int = 0, product: str | None = None,
                   overlay_safe: bool = False, prefer_front: bool = True) -> str | None:
    """
    Deterministically rotate through real jar photos so posts differ daily.

    overlay_safe=True restricts the pool to assets that carry no copy of their own.
    prefer_front=False opts back into the rear label — the only slide that wants
    it is one arguing the ingredient panel ("read the label, no chicory").
    """
    from content_generator.creative import onscreen_guard as _og
    everything = _all_jar_photos()
    pool = everything
    sku = _og.resolve_sku(product)
    matched = False
    if product:
        slug = sku or str(product)
        own = [p for p in pool if f"_{slug}_" in os.path.basename(p)]
        matched = bool(own) and bool(sku)
        pool = own or everything

    if overlay_safe:
        safe = [p for p in pool if is_overlay_safe(p)]
        if not safe and not matched:
            # Widen before giving up: a different product still beats overlaying
            # a headline onto a finished creative. Never when the copy names a
            # SKU we have photos for: that jar must stay that SKU's jar.
            safe = [p for p in everything if is_overlay_safe(p)]
        # Prefer front-facing hero presentations (front shots or clean lifestyle hero photos).
        # Exclude rear label side shots (barcode, batch number, directions for use).
        if prefer_front:
            heroes = [p for p in safe if "_side" not in os.path.basename(p).lower()]
            safe = heroes or safe
        if safe:
            pool = safe
        else:
            logger.warning(
                "[real_jar] No overlay-safe asset available — falling back to %s. "
                "Headline may collide with copy baked into the image.",
                os.path.basename(pool[0]) if pool else "nothing")

    if not pool:
        logger.warning("[real_jar] No jar photos found in %s", _ASSETS)
        return None
    return pool[(day * 3 + idx) % len(pool)]


# Windows names are what the founder previews with; the Linux names are what
# actually exists on the ubuntu-latest runner that renders the live posts.
# Listing only the Windows names silently downgraded every CI-rendered slide to
# Pillow's bitmap default (missing glyphs -> tofu boxes). Keep both, per role.
_FONT_ROLES = {
    # elegant serif for headlines
    "title":  (["georgiab.ttf", "georgia.ttf", "timesbd.ttf", "times.ttf", "arialbd.ttf"],
               ["DejaVuSerif-Bold.ttf", "LiberationSerif-Bold.ttf",
                "DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf"]),
    # clean sans for body copy
    "body":   (["segoeui.ttf", "calibri.ttf", "arial.ttf"],
               ["DejaVuSans.ttf", "LiberationSans-Regular.ttf", "FreeSans.ttf"]),
    # bold sans for the footer strip
    "footer": (["segoeuib.ttf", "segoeui.ttf", "arialbd.ttf", "arial.ttf"],
               ["DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf", "FreeSansBold.ttf"]),
}
_LINUX_FONT_DIRS = (
    "/usr/share/fonts/truetype/dejavu",
    "/usr/share/fonts/truetype/liberation",
    "/usr/share/fonts/truetype/msttcorefonts",
    "/usr/share/fonts/truetype/freefont",
)
_font_fallback_warned = False


def _scan_for_any_ttf() -> str | None:
    """Last resort before the bitmap default: any real TrueType file on the box."""
    for root in ("/usr/share/fonts", "/usr/local/share/fonts"):
        if not os.path.isdir(root):
            continue
        for dirpath, _dirs, files in os.walk(root):
            for fn in sorted(files):
                if fn.lower().endswith((".ttf", ".otf")):
                    return os.path.join(dirpath, fn)
    return None


def knockout_white(img):
    """
    Return an RGBA jar with the white studio sweep cleanly made transparent,
    cropped to the jar itself. Flood-fills inward from boundary seeds (thresh=95)
    and removes residual studio sweep floor shadow while preserving whites
    inside the authentic label and cap.
    """
    from PIL import Image, ImageDraw, ImageFilter
    img = img.convert("RGBA")
    w, h = img.size
    seeds = (
        (0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1),
        (w // 2, 0), (w // 2, h - 1), (0, h // 2), (w - 1, h // 2),
    )
    for seed in seeds:
        try:
            ImageDraw.floodfill(img, seed, (0, 0, 0, 0), thresh=95)
        except Exception as e:
            logger.debug("[real_jar] floodfill at %s failed: %s", seed, e)
    # Clean residual studio floor sweep shadow under the glass base (zero memory overhead)
    try:
        y_start = int(h * 0.85)
        pix = img.load()
        for y in range(y_start, h):
            for x in range(w):
                r, g, b, a = pix[x, y]
                if a > 0 and r > 120 and g > 120 and b > 120:
                    if abs(r - g) < 25 and abs(r - b) < 25 and abs(g - b) < 25:
                        pix[x, y] = (r, g, b, 0)
    except Exception as e:
        logger.debug("[real_jar] floor shadow cleaning skipped: %s", e)
    # Sub-pixel alpha feather removes stair-stepped white-sweep cutout edges
    # without recolouring or synthesizing any part of the authentic jar label.
    try:
        alpha = img.getchannel("A").filter(ImageFilter.GaussianBlur(0.65))
        img.putalpha(alpha)
    except Exception as e:
        logger.debug("[real_jar] edge feather skipped: %s", e)
    try:
        bbox = img.getbbox()
        if bbox:
            img = img.crop(bbox)      # drop the transparent margin
    except Exception as e:
        logger.debug("[real_jar] bbox crop failed: %s", e)
    return img


def _font(role: str, size: int):
    global _font_fallback_warned
    from PIL import ImageFont

    win_names, nix_names = _FONT_ROLES.get(role, _FONT_ROLES["body"])

    candidates: list[str] = []
    if os.name == "nt":
        for c in win_names:
            candidates += [c, os.path.join("C:\\Windows\\Fonts", c)]
    else:
        for c in nix_names:
            candidates += [os.path.join(d, c) for d in _LINUX_FONT_DIRS]
            candidates.append(c)
        # msttcorefonts, when present, gives the founder's intended look
        for c in win_names:
            candidates.append(os.path.join("/usr/share/fonts/truetype/msttcorefonts", c))

    for c in candidates:
        try:
            return ImageFont.truetype(c, size=size)
        except Exception:
            continue

    found = _scan_for_any_ttf()
    if found:
        try:
            return ImageFont.truetype(found, size=size)
        except Exception as e:
            logger.debug("[real_jar] scanned font %s unusable: %s", found, e)

    # Never silent: the bitmap default is what produced the tofu boxes.
    if not _font_fallback_warned:
        _font_fallback_warned = True
        logger.warning(
            "[real_jar] NO TrueType font resolved for role=%s — falling back to "
            "Pillow's bitmap default. Rendered text will look degraded.", role)
    try:
        return ImageFont.load_default(size=size)
    except Exception:
        return ImageFont.load_default()


# ── Scaffolding labels ────────────────────────────────────────────────────────
# The LLM echoes the prompt's own structure into the copy ("Slide 1:", "**Frame
# 2**", "[Slide 3]", "Hook:"). Rendered into an image it reads as a leaked
# template. Two patterns because the risk is asymmetric:
#
#   LOOSE — pure template words. A trailing number alone is enough to strip,
#           because "Slide 1 It tastes bitter" is never real copy.
#   STRICT — words that also appear in genuine headlines ("Step into real
#           coffee"). These need an actual delimiter, so prose survives.
_NUM = r"\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten"
_NOISE = r"[\s*_#>\[\(\-]*"          # markdown bold, bullets, brackets, quotes
_DELIM = r"[:\-–—.)]"

_SCAFFOLD_LOOSE = re.compile(
    rf"^{_NOISE}"
    r"(slide|frame|scene|card|panel|hook|headline|caption|title|(?:text\s+)?overlay)"
    rf"\s*(?:no\.?|number|#)?\s*"
    rf"(?:(?:{_NUM})\s*[\]\)]?\s*{_DELIM}*|[\]\)]?\s*{_DELIM}+)"
    r"\s*[*_]*\s*", re.I)

_SCAFFOLD_STRICT = re.compile(
    rf"^{_NOISE}"
    r"(step|part|page|image|visual|body|copy|text)"
    rf"\s*(?:no\.?|number|#)?\s*(?:{_NUM})?\s*[\]\)]?\s*{_DELIM}+"
    r"\s*[*_]*\s*", re.I)

# ── Glyph safety ──────────────────────────────────────────────────────────────
# Fixing tofu by listing the characters that broke is whack-a-mole — the next
# unlisted glyph ships to Instagram. Instead: map the symbols worth keeping to
# ASCII equivalents, then drop anything still non-ASCII. On-screen brand copy is
# English, so this is total coverage regardless of which font the runner resolves.
_GLYPH_MAP = {
    "·": "•", "‧": "•",  # keep • separators (fonts carry U+2022)
    "▪": "-", "●": "-", "‣": "-",
    "–": "-", "—": "-", "―": "-", "‑": "-", "−": "-",
    "'": "'", "'": "'", "‚": ",", """: '"', """: '"', "„": '"',
    "…": "...", "→": "->", "←": "<-", "⇒": "=>", "↑": "^", "↓": "v",
    "×": "x", "÷": "/", "±": "+/-", "≈": "~", "≠": "!=", "≤": "<=", "≥": ">=",
    "™": "(TM)", "®": "(R)", "©": "(C)", "°": " deg",
    "★": "*", "☆": "*", "✓": "+", "✔": "+", "✗": "x", "✘": "x",
    "₹": "Rs ", "€": "EUR ", "£": "GBP ", "¢": "c",
    " ": " ", "​": "", " ": " ", " ": " ",
}


def _sanitize_text(text: str) -> str:
    """
    Last line of defence before pixels: no 'Slide 1:' labels, no unrenderable
    glyphs. Render path only — Instagram captions keep their emoji.
    """
    from content_generator.creative import onscreen_guard as _og
    t = _og.strip_urls(str(text or "").strip())   # full/UTM URLs never go on an image

    for _ in range(3):                       # handles "Slide 1: Hook: ..."
        new = _SCAFFOLD_STRICT.sub("", _SCAFFOLD_LOOSE.sub("", t)).strip()
        if new == t:
            break
        t = new

    for bad, good in _GLYPH_MAP.items():
        t = t.replace(bad, good)
    # Decompose accents (é -> e + mark) so the base letter survives the drop.
    t = unicodedata.normalize("NFKD", t)
    t = "".join(ch for ch in t if ord(ch) < 128 or ch == "•")
    from content_generator.creative import render_claims as _rc
    return _rc.guard(re.sub(r"\s{2,}", " ", t).strip())


def _wrap(draw, text: str, font, max_w: int) -> list[str]:
    from content_generator.creative import onscreen_guard as _og
    text = _sanitize_text(text)
    words, lines, cur = text.split(), [], ""
    for w in words:
        test = f"{cur} {w}".strip()
        if draw.textlength(test, font=font) <= max_w:
            cur = test
        else:
            if cur:
                lines.append(cur)
            cur = w
        if draw.textlength(cur, font=font) > max_w:
            # One unbroken word wider than the canvas would be clipped at both edges.
            chunks = _og.split_long_word(lambda s: draw.textlength(s, font=font), cur, max_w)
            lines.extend(chunks[:-1])
            cur = chunks[-1] if chunks else ""
    if cur:
        lines.append(cur)
    return lines[:4]


def _rc_footer():
    from content_generator.creative import render_claims as _rc
    return _rc.footer_for()


def _rc_strip():
    from content_generator.creative import render_claims as _rc
    return _rc.strip_for()


def _claim_pill(product, headline: str) -> str:
    """Badge copy that matches the jar. Unknown products stay on the slogan."""
    from content_generator.creative.cinematic_frame import _product_class
    hl = (headline or "").lower()
    kind = _product_class(product)
    # A headline can name Ultra Blend when the frame has no product yet.
    # It must not relabel a pure jar, including Gourmet Duo Mini, as 20% chicory.
    if kind == "unknown" and "ultra blend" in hl:
        kind = "ultra"
    if kind == "ultra":
        return "ULTRA BLEND  |  80% ARABICA  20% CHICORY"
    if kind == "pure":
        if "label" in hl or "ingredient" in hl:
            return "LABEL TRUTH  |  PURE COFFEE"
        return "PURE COFFEE  •  ZERO CHICORY"
    if "label" in hl or "ingredient" in hl:
        return "LABEL TRUTH  |  READ THE JAR"
    if "instant" in hl:
        return "INSTANT COFFEE AUDIT"
    return "INDIA'S CLEANEST INSTANT COFFEE"


def _compose_post_image_impl(
    headline: str,
    body: str = "",
    day: int = 0,
    idx: int = 0,
    width: int = 1080,
    height: int = 1080,
    product: str | None = None,
    label: str = "brand_post",
) -> str | None:
    """
    Build one branded image: real jar photo + headline + body + footer.
    Returns saved file path, or None if Pillow/photos unavailable.
    """
    try:
        from PIL import Image, ImageDraw, ImageFilter
    except ImportError:
        logger.warning("[real_jar] Pillow not installed")
        return None

    # Official approved photos first (as-is, crop/resize only) — 2026-10-14.
    from content_generator.creative import approved_photos as _ap
    if _ap.enabled():
        _surf = "reel_thumb" if height > width * 1.5 else "ig_post"
        _p = _ap.render(_surf, width, height, headline, body, day, idx, product, label)
        if _p:
            return _p
    # DCG-26: the thumb-stop hero card before the old text-heavy poster.
    from content_generator.creative.hero_cards import render_fallback as _hero
    _p = _hero(headline, day=day, idx=idx, width=width, height=height, product=product, label=label,
               cta=("FOLLOW @PUREPANTRYPROVISIONS" if height > width * 1.5 else None), out_dir=_OUT_DIR,
               context_text=str(body or ""))
    if _p:
        return _p

    # Any on-screen copy means we need a substrate with no copy of its own.
    needs_clean_substrate = bool(str(headline or "").strip() or str(body or "").strip())
    jar_path = pick_jar_photo(day, idx, product, overlay_safe=needs_clean_substrate)
    if not jar_path:
        return None
    # The packshot must be the product the copy is about (DCG-25).
    from content_generator.creative import onscreen_guard as _og
    _mismatch = _og.product_mismatch(f"{headline} {body}", jar_path, product)
    if _mismatch:
        logger.error("[real_jar] %s held: packshot does not match the copy: %s", label, _mismatch)
        return None

    # Cover mode only applies to full-bleed photos. A white studio sweep is
    # composited jar-on-canvas instead.
    is_lifestyle = ("lifestyle" in os.path.basename(jar_path).lower()
                    and not _has_white_background(jar_path))

    dirs = {}
    try:
        from content_generator.analytics.creative_post_audit import get_visual_adaptation_directives
        lower_label = str(label or "").lower()
        if "facebook" in lower_label:
            target_platform = "facebook"
        elif "youtube" in lower_label or "yt_" in lower_label or "short" in lower_label:
            target_platform = "youtube"
        else:
            target_platform = "instagram"
        dirs = get_visual_adaptation_directives(platform=target_platform)
    except Exception:
        dirs = {}

    # Rotate through brand themes for visual diversity and contrast
    # When exposure boost is requested, prefer light warm cream or golden sunrise over pure dark espresso
    if dirs.get("boost_exposure"):
        theme_idx = (day + idx) % 3
    else:
        theme_idx = (day * 2 + idx) % len(_THEMES)
    theme = _THEMES[theme_idx]

    canvas = Image.new("RGB", (width, height), theme["bg"])

    # 1. Process and draw/paste the main background or jar photo
    try:
        jar = Image.open(jar_path).convert("RGB")
        try:
            resample_filter = Image.Resampling.LANCZOS
        except AttributeError:
            resample_filter = Image.LANCZOS

        if is_lifestyle:
            # Lifestyle photo: scale to COVER the entire canvas, crop center
            img_ratio = jar.width / jar.height
            canvas_ratio = width / height
            if img_ratio > canvas_ratio:
                new_h = height
                new_w = int(height * img_ratio)
            else:
                new_w = width
                new_h = int(width / img_ratio)
            
            jar = jar.resize((new_w, new_h), resample_filter)
            x_offset = (new_w - width) // 2
            # Preserve airy negative space at top so headline copy stays in clean upper zone
            y_offset = max(0, min(new_h - height, int((new_h - height) * 0.10))) if new_h > height else 0
            jar = jar.crop((x_offset, y_offset, x_offset + width, y_offset + height))
            canvas.paste(jar, (0, 0))
            
            # Subtle luxury gradient scrim:
            # - Top gradient: ensures category pill, headline, and body copy pop with high legibility
            # - Bottom gradient: ensures brand signature is crisp
            # - Middle: transparent so the real jar and lifestyle scene stay vivid
            scrim = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            spx = scrim.load()
            top_bound = int(height * 0.42)
            bot_bound = int(height * 0.86)
            for y in range(height):
                if y < top_bound:
                    alpha = int(185 * (1.0 - (y / top_bound) ** 1.4))
                    for x in range(width):
                        spx[x, y] = (12, 8, 5, alpha)
                elif y > bot_bound:
                    alpha = int(200 * ((y - bot_bound) / (height - bot_bound)))
                    for x in range(width):
                        spx[x, y] = (10, 7, 4, alpha)
            canvas = Image.alpha_composite(canvas.convert("RGBA"), scrim).convert("RGB")
        else:
            # Studio setting: Studio Wall (upper ~68%) + Ground Tabletop Surface (bottom ~32%)
            table_h = int(height * 0.32)
            table_y = height - table_h

            # Studio wall backdrop gradient
            bg_top = theme.get("bg_top", theme["bg"])
            bg_mid = theme.get("bg_mid", theme["bg"])
            for y in range(table_y):
                f = y / max(1, table_y)
                c = tuple(int(bg_top[i] + (bg_mid[i] - bg_top[i]) * f) for i in range(3))
                ImageDraw.Draw(canvas).line([(0, y), (width, y)], fill=c)

            # Softbox radial glow centered on the product scene
            try:
                glow_size = int(width * 0.95)
                glow_mask = Image.new("L", (glow_size, glow_size), 0)
                glow_draw = ImageDraw.Draw(glow_mask)
                for r in range(glow_size // 2, 0, -3):
                    alpha = int(195 * (1.0 - (r / (glow_size // 2))) ** 1.8)
                    glow_draw.ellipse(
                        [(glow_size // 2 - r, glow_size // 2 - r), 
                         (glow_size // 2 + r, glow_size // 2 + r)], 
                        fill=alpha
                    )
                glow_mask = glow_mask.filter(ImageFilter.GaussianBlur(38))
                spotlight = Image.new("RGB", (glow_size, glow_size), theme["spotlight"]) 
                gx = (width - glow_size) // 2
                gy = int(height * 0.20)
                canvas.paste(spotlight, (gx, gy), mask=glow_mask)
            except Exception as e:
                logger.debug("[real_jar] Radial spotlight failed: %s", e)

            # Ground Tabletop Surface
            table_surf = Image.new("RGBA", (width, table_h), (0, 0, 0, 0))
            t_top = theme.get("table_top", (26, 18, 12))
            t_bot = theme.get("table_bot", (16, 11, 8))
            tpx = table_surf.load()
            for y in range(table_h):
                f = y / max(1, table_h)
                c = tuple(int(t_top[i] + (t_bot[i] - t_top[i]) * f) for i in range(3))
                for x in range(width):
                    tpx[x, y] = (c[0], c[1], c[2], 255)
            
            # Subtle warm horizon line
            tdraw = ImageDraw.Draw(table_surf)
            horizon_color = theme.get("horizon", (140, 95, 45))
            tdraw.line([(0, 0), (width, 0)], fill=horizon_color, width=2)
            canvas.paste(table_surf.convert("RGB"), (0, table_y))

            # Clean knockout of the authentic jar (preserves internal whites, drops white sweep)
            jar = knockout_white(Image.open(jar_path))

            # Sizing and placement (adapts according to audit directives)
            break_centered = bool(dirs.get("break_centered_catalog"))
            target_h = int(height * (0.45 if break_centered else 0.52))
            ratio = target_h / jar.height
            jar = jar.resize((int(jar.width * ratio), target_h), resample_filter)
            if jar.width > width - 80:
                r = (width - 80) / jar.width
                jar = jar.resize((width - 80, int(jar.height * r)), resample_filter)

            if break_centered:
                side = -1 if (day + idx) % 2 else 1
                jx = max(20, min(width - jar.width - 20, int((width - jar.width) / 2 + side * width * 0.10)))
                jy = height - jar.height - int(height * 0.07)
            else:
                jx = (width - jar.width) // 2
                jy = height - jar.height - int(height * 0.07)

            # Ground Contact Shadow + Ambient Occlusion (grounds jar physically on tabletop)
            try:
                shadow_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
                sdraw = ImageDraw.Draw(shadow_layer)
                
                # Diffuse cast shadow
                s_w = int(jar.width * 1.35)
                s_h = int(jar.height * 0.10)
                s_x = jx + (jar.width - s_w) // 2
                s_y = jy + jar.height - int(s_h * 0.50)
                sdraw.ellipse([(s_x, s_y), (s_x + s_w, s_y + s_h)], fill=(6, 4, 2, 140))
                
                # Tight ambient occlusion contact shadow under the glass base
                c_w = int(jar.width * 0.94)
                c_h = int(jar.height * 0.04)
                c_x = jx + (jar.width - c_w) // 2
                c_y = jy + jar.height - int(c_h * 0.70)
                sdraw.ellipse([(c_x, c_y), (c_x + c_w, c_y + c_h)], fill=(2, 1, 1, 230))
                
                shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(10))
                canvas = Image.alpha_composite(canvas.convert("RGBA"), shadow_layer).convert("RGB")
            except Exception as se:
                logger.debug("[real_jar] Shadow compositing skipped: %s", se)

            canvas.paste(jar, (jx, jy), jar)       # alpha mask = the authentic jar itself
            
    except Exception as e:
        logger.warning("[real_jar] Could not process jar photo %s: %s", jar_path, e)
        return None

    draw = ImageDraw.Draw(canvas)

    # 1. Category Badge Pill in upper area — follows the jar, not a default pure-coffee claim.
    pill_text = _claim_pill(product, headline)

    pill_text = _sanitize_text(pill_text)
    p_font = _font("footer", max(17, width // 44))
    pw = int(draw.textlength(pill_text, font=p_font))
    px = (width - pw) // 2
    py = int(height * 0.048)
    pad_x, pad_y = int(width * 0.022), int(height * 0.008)

    try:
        pill_box = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        pdraw = ImageDraw.Draw(pill_box)
        pdraw.rounded_rectangle(
            [(px - pad_x, py - pad_y), (px + pw + pad_x, py + p_font.size + pad_y)],
            radius=16,
            fill=theme.get("pill_bg", (20, 14, 9, 220)),
            outline=theme.get("pill_border", theme["accent"]),
            width=2,
        )
        canvas = Image.alpha_composite(canvas.convert("RGBA"), pill_box).convert("RGB")
        draw = ImageDraw.Draw(canvas)
        draw.text((width // 2, py + p_font.size // 2), pill_text, font=p_font,
                  fill=theme.get("pill_text", theme["accent"]), anchor="mm")
    except Exception as pe:
        logger.debug("[real_jar] Pill box skipped: %s", pe)

    # 2. Headline (top area)
    margin = int(width * 0.08)
    max_w  = width - 2 * margin
    h_font = _font("title", max(34, width // 15))
    y = py + p_font.size + pad_y + int(height * 0.025)
    for line in _wrap(draw, headline.upper(), h_font, max_w):
        draw.text((width // 2 + 2, y + 2), line, font=h_font, fill=(0, 0, 0, 200), anchor="ma")
        draw.text((width // 2, y), line, font=h_font, fill=theme["text_primary"], anchor="ma")
        y += int(h_font.size * 1.18)

    # 3. Body
    if body:
        b_font = _font("body", max(19, width // 35))
        y += int(height * 0.015)
        for line in _wrap(draw, body, b_font, max_w):
            draw.text((width // 2 + 1, y + 1), line, font=b_font, fill=(0, 0, 0, 170), anchor="ma")
            draw.text((width // 2, y), line, font=b_font, fill=theme["text_body"], anchor="ma")
            y += int(b_font.size * 1.28)

    # 4. Refined Minimalist Brand Footer (replaces rigid full-width yellow block)
    f_font = _font("footer", max(16, width // 44))
    fy = height - int(height * 0.040)
    draw.line([(int(width * 0.08), fy - 16), (int(width * 0.92), fy - 16)], fill=theme["accent"], width=1)
    footer_text = _sanitize_text(_rc_footer())
    draw.text((width // 2, fy), footer_text, font=f_font, fill=theme["accent"], anchor="mm")

    # Save
    import io
    from content_generator.core.ist_dates import today_ist
    os.makedirs(_OUT_DIR, exist_ok=True)
    # A backfill renders a past content day; its files must carry that day's
    # date or the publisher (which filters by content date) never finds them.
    date_str = (os.getenv("CREATIVE_ASSET_DATE") or "").strip()[:10] or today_ist().isoformat()
    path = os.path.join(_OUT_DIR, f"{label}_{date_str}.jpg")
    canvas.save(path, "JPEG", quality=88)
    logger.info("[real_jar] Composed %s from real photo %s", path, os.path.basename(jar_path))

    # Record verified real-jar provenance
    try:
        from content_generator.creative.jar_provenance import record_jar_provenance
        record_jar_provenance(path, jar_asset_id=jar_path, render_source="real_jar",
                              on_image_text=f"{_sanitize_text(headline.upper())} {_sanitize_text(body)}", expected_product=_og.resolve_sku(product) or "")
    except Exception as e:
        logger.debug("[real_jar] Provenance recording skipped: %s", e)

    return path


def _wrap_lines(draw, text: str, font, max_w: int, max_lines: int = 8) -> list[str]:
    text = _sanitize_text(text)
    words, lines, cur = text.split(), [], ""
    for w in words:
        test = f"{cur} {w}".strip()
        if draw.textlength(test, font=font) <= max_w:
            cur = test
        else:
            if cur:
                lines.append(cur)
            cur = w
        if draw.textlength(cur, font=font) > max_w:
            from content_generator.creative import onscreen_guard as _og
            chunks = _og.split_long_word(lambda s: draw.textlength(s, font=font), cur, max_w)
            lines.extend(chunks[:-1])
            cur = chunks[-1] if chunks else ""
    if cur:
        lines.append(cur)
    return lines[:max_lines]


def _get_studio_front_jar(day: int, idx: int) -> str | None:
    everything = _all_jar_photos()
    studio_fronts = [p for p in everything if _has_white_background(p) and "_front.png" in p.lower()]
    # DCG-26: a carousel shows the day's jar on every slide, not day*3+idx rotation.
    _want = globals().get("_carousel_product")
    _want = _want.get() if _want is not None else ""
    if _want:
        from content_generator.creative.sku_rotation import norm as _norm
        _slug = _norm(_want)
        _own = [p for p in studio_fronts if _slug and f"_{_slug}_" in os.path.basename(p)]
        if _own:
            studio_fronts = _own
    if not studio_fronts:
        studio_fronts = [p for p in everything if _has_white_background(p)]
    if not studio_fronts:
        return pick_jar_photo(day, idx, overlay_safe=True)
    return studio_fronts[(day * 3 + idx) % len(studio_fronts)]


def _draw_vector_arrow(draw, x: int, y: int, size: int = 12, fill=(212, 163, 64)):
    """Draw a vector right-arrow triangle so no font missing-glyph box ever occurs."""
    draw.polygon([(x, y - size // 2), (x + size, y), (x, y + size // 2)], fill=fill)


def _compose_carousel_slide_impl(
    heading: str,
    body: str,
    day: int,
    idx: int,
    total_slides: int,
    width: int = 1080,
    height: int = 1080,
    label: str = "carousel_slide",
) -> str | None:
    """
    Renders an editorial D2C Instagram carousel slide:
      - Slide 1: Hero Cover with category badge, punchy hook, real jar staging, and 'SWIPE' cue.
      - Middle Slides: Modern editorial cards formatted around the slide's actual body copy,
                       with slide index (e.g. '02 / 07') and progress tracking, without repetitive jar clutter.
      - Final Slide: High-converting CTA outro with Save & Share prompts, discount/order cues, and hero jar.
    """
    try:
        from PIL import Image, ImageDraw, ImageFilter
    except ImportError:
        logger.warning("[real_jar] Pillow not installed")
        return None

    _idea = _idea_spec.get()
    if _idea is not None:  # DCG-27: bold idea card for carousel middle slides
        # Never fall back to the old document-style middle card: the caller moves
        # this slide's copy to the caption instead.
        return _render_idea_slide(_idea, day, idx, total_slides, width, height, label)
    from content_generator.creative import approved_photos as _ap
    if _ap.enabled():
        _last = idx == max(1, total_slides) - 1
        _prod = _carousel_product.get() or None
        if idx == 0 or _last:
            _p = _ap.render("carousel_cta" if _last and idx else "carousel_cover", width, height,
                            heading, body, day, idx, _prod, label)
        else:
            _p = _ap.render("carousel_middle", width, height, heading, body, day, idx,
                            _prod, label, prefer="studio")
        if _p:
            return _p
    _last_slide = idx == max(1, total_slides) - 1 and total_slides > 1
    if idx == 0 or _last_slide:  # DCG-26: hero cover / CTA before the old poster
        from content_generator.creative.hero_cards import render_fallback as _hero
        _p = _hero(heading, day=day, idx=idx, width=width, height=height,
                   product=_carousel_product.get() or None, label=label,
                   cta=("FOLLOW @PUREPANTRYPROVISIONS" if _last_slide else None), swipe=idx == 0,
                   out_dir=_OUT_DIR)
        if _p:
            return _p

    resample_filter = getattr(Image, "Resampling", Image).LANCZOS
    theme = _THEMES[day % len(_THEMES)]
    total_slides = max(1, total_slides)

    is_cover = (idx == 0)
    is_outro = (idx == total_slides - 1 and total_slides > 1)
    is_middle = (not is_cover and not is_outro)

    canvas = Image.new("RGB", (width, height), theme["bg"])

    # ── SLIDE 1: HERO COVER ───────────────────────────────────────────────────
    if is_cover:
        table_h = int(height * 0.34)
        table_y = height - table_h

        # Studio wall backdrop
        bg_top = theme.get("bg_top", theme["bg"])
        bg_mid = theme.get("bg_mid", theme["bg"])
        for y in range(table_y):
            f = y / max(1, table_y)
            c = tuple(int(bg_top[j] + (bg_mid[j] - bg_top[j]) * f) for j in range(3))
            ImageDraw.Draw(canvas).line([(0, y), (width, y)], fill=c)

        # Softbox radial spotlight
        try:
            glow_size = int(width * 0.95)
            glow_mask = Image.new("L", (glow_size, glow_size), 0)
            glow_draw = ImageDraw.Draw(glow_mask)
            for r in range(glow_size // 2, 0, -3):
                alpha = int(195 * (1.0 - (r / (glow_size // 2))) ** 1.8)
                glow_draw.ellipse(
                    [(glow_size // 2 - r, glow_size // 2 - r), (glow_size // 2 + r, glow_size // 2 + r)],
                    fill=alpha
                )
            glow_mask = glow_mask.filter(ImageFilter.GaussianBlur(38))
            spotlight = Image.new("RGB", (glow_size, glow_size), theme["spotlight"])
            canvas.paste(spotlight, ((width - glow_size) // 2, int(height * 0.18)), mask=glow_mask)
        except Exception as e:
            logger.debug("[real_jar] Cover spotlight failed: %s", e)

        # Tabletop
        table_surf = Image.new("RGBA", (width, table_h), (0, 0, 0, 0))
        t_top = theme.get("table_top", (26, 18, 12))
        t_bot = theme.get("table_bot", (16, 11, 8))
        tpx = table_surf.load()
        for y in range(table_h):
            f = y / max(1, table_h)
            c = tuple(int(t_top[j] + (t_bot[j] - t_top[j]) * f) for j in range(3))
            for x in range(width):
                tpx[x, y] = (c[0], c[1], c[2], 255)
        tdraw = ImageDraw.Draw(table_surf)
        tdraw.line([(0, 0), (width, 0)], fill=theme.get("horizon", (140, 95, 45)), width=2)
        canvas.paste(table_surf.convert("RGB"), (0, table_y))

        # Real Jar Staging (guaranteed clean studio front photo)
        jar_path = _get_studio_front_jar(day, idx)
        if jar_path:
            try:
                jar = knockout_white(Image.open(jar_path))
                target_h = int(height * 0.44)
                ratio = target_h / jar.height
                jar = jar.resize((int(jar.width * ratio), target_h), resample_filter)
                jx = (width - jar.width) // 2
                jy = height - jar.height - int(height * 0.08)

                # Ground Shadows
                shadow_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
                sdraw = ImageDraw.Draw(shadow_layer)
                s_w = int(jar.width * 1.35)
                s_h = int(jar.height * 0.10)
                s_x = jx + (jar.width - s_w) // 2
                s_y = jy + jar.height - int(s_h * 0.50)
                sdraw.ellipse([(s_x, s_y), (s_x + s_w, s_y + s_h)], fill=(6, 4, 2, 140))

                c_w = int(jar.width * 0.94)
                c_h = int(jar.height * 0.04)
                c_x = jx + (jar.width - c_w) // 2
                c_y = jy + jar.height - int(c_h * 0.70)
                sdraw.ellipse([(c_x, c_y), (c_x + c_w, c_y + c_h)], fill=(2, 1, 1, 230))

                shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(10))
                canvas = Image.alpha_composite(canvas.convert("RGBA"), shadow_layer).convert("RGB")
                canvas.paste(jar, (jx, jy), jar)
            except Exception as e:
                logger.debug("[real_jar] Cover jar staging failed: %s", e)

        draw = ImageDraw.Draw(canvas)

        # Top Bar: Slide Counter on Right
        counter_text = f"01 / {total_slides:02d}"
        cnt_font = _font("footer", 16)
        cw = int(draw.textlength(counter_text, font=cnt_font))
        cx = width - cw - 70
        cy = 52
        pill_box = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        pdraw = ImageDraw.Draw(pill_box)
        pdraw.rounded_rectangle([(cx - 14, cy - 8), (cx + cw + 14, cy + cnt_font.size + 8)],
                                radius=14, fill=theme.get("pill_bg", (20, 14, 9, 220)),
                                outline=theme.get("pill_border", theme["accent"]), width=1)
        canvas = Image.alpha_composite(canvas.convert("RGBA"), pill_box).convert("RGB")
        draw = ImageDraw.Draw(canvas)
        draw.text((cx + cw // 2, cy + cnt_font.size // 2), counter_text, font=cnt_font,
                  fill=theme.get("pill_text", theme["accent"]), anchor="mm")

        # Top Bar: Category Pill on Left
        pill_text = _sanitize_text(_rc_strip().upper())
        hl_lower = (heading or "").lower()
        if "instant" in hl_lower:
            pill_text = "INSTANT COFFEE AUDIT"
        elif "label" in hl_lower or "ingredient" in hl_lower:
            pill_text = _sanitize_text("LABEL TRUTH  |  " + _rc_strip().upper())
        pw = int(draw.textlength(pill_text, font=cnt_font))
        px = 56
        pill_box2 = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        pdraw2 = ImageDraw.Draw(pill_box2)
        pdraw2.rounded_rectangle([(px - 14, cy - 8), (px + pw + 14, cy + cnt_font.size + 8)],
                                 radius=14, fill=theme.get("pill_bg", (20, 14, 9, 220)),
                                 outline=theme.get("pill_border", theme["accent"]), width=1)
        canvas = Image.alpha_composite(canvas.convert("RGBA"), pill_box2).convert("RGB")
        draw = ImageDraw.Draw(canvas)
        draw.text((px + pw // 2, cy + cnt_font.size // 2), pill_text, font=cnt_font,
                  fill=theme.get("pill_text", theme["accent"]), anchor="mm")

        # Headline
        h_font = _font("title", 44)
        hy = 120
        max_w = width - 120
        for line in _wrap(draw, heading.upper(), h_font, max_w):
            draw.text((width // 2 + 2, hy + 2), line, font=h_font, fill=(0, 0, 0, 200), anchor="ma")
            draw.text((width // 2, hy), line, font=h_font, fill=theme["text_primary"], anchor="ma")
            hy += int(h_font.size * 1.18)

        # Sub-hook
        if body:
            b_font = _font("body", 22)
            hy += 12
            for line in _wrap(draw, body, b_font, max_w)[:2]:
                draw.text((width // 2 + 1, hy + 1), line, font=b_font, fill=(0, 0, 0, 180), anchor="ma")
                draw.text((width // 2, hy), line, font=b_font, fill=theme["text_body"], anchor="ma")
                hy += int(b_font.size * 1.25)

        # Swipe Cue Pill at Bottom Right with vector arrow
        swipe_text = "SWIPE"
        sw_font = _font("footer", 17)
        sw_w = int(draw.textlength(swipe_text, font=sw_font))
        sw_box_w = sw_w + 50
        sw_x = width - sw_box_w - 60
        sw_y = height - 100
        sw_box = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        sdraw_box = ImageDraw.Draw(sw_box)
        sdraw_box.rounded_rectangle([(sw_x, sw_y - 8), (sw_x + sw_box_w, sw_y + sw_font.size + 10)],
                                    radius=18, fill=(28, 18, 11, 230),
                                    outline=theme["accent"], width=2)
        canvas = Image.alpha_composite(canvas.convert("RGBA"), sw_box).convert("RGB")
        draw = ImageDraw.Draw(canvas)
        draw.text((sw_x + 16, sw_y + sw_font.size // 2 + 1), swipe_text, font=sw_font,
                  fill=theme["accent"], anchor="lm")
        _draw_vector_arrow(draw, sw_x + sw_w + 26, sw_y + sw_font.size // 2 + 1, size=12, fill=theme["accent"])

        # Minimalist Brand Footer
        f_font = _font("footer", 15)
        fy = height - 36
        draw.line([(60, fy - 14), (width - 60, fy - 14)], fill=theme["accent"], width=1)
        draw.text((width // 2, fy), _sanitize_text(_rc_footer()),
                  font=f_font, fill=theme["accent"], anchor="mm")

    # ── MIDDLE SLIDES: EDITORIAL VALUE CARDS ──────────────────────────────────
    elif is_middle:
        bg_top = theme.get("bg_top", (18, 12, 8))
        bg_mid = theme.get("bg_mid", (26, 17, 12))
        for y in range(height):
            f = y / max(1, height)
            c = tuple(int(bg_top[j] + (bg_mid[j] - bg_top[j]) * f) for j in range(3))
            ImageDraw.Draw(canvas).line([(0, y), (width, y)], fill=c)

        draw = ImageDraw.Draw(canvas)

        content_full = (heading + " " + body).lower()
        if "chicory" in content_full:
            ch_tag = "CHICORY AUDIT"
        elif "filler" in content_full or "blend" in content_full:
            ch_tag = "THE BLEND TRUTH"
        elif "freeze" in content_full:
            ch_tag = "ROASTING METHOD"
        elif "standard" in content_full or "switch" in content_full:
            ch_tag = "COFFEE STANDARD"
        else:
            ch_tag = "KEY INSIGHT"

        # Header Bar: Chapter / Topic Kicker
        kicker_font = _font("footer", 16)
        kicker_text = f"CHAPTER 0{idx}  |  {ch_tag}"
        kw = int(draw.textlength(kicker_text, font=kicker_font))
        kx = 64
        ky = 52
        k_box = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        kdraw = ImageDraw.Draw(k_box)
        kdraw.rounded_rectangle([(kx - 14, ky - 8), (kx + kw + 14, ky + kicker_font.size + 8)],
                                radius=14, fill=theme.get("pill_bg", (24, 16, 11, 220)),
                                outline=theme.get("pill_border", theme["accent"]), width=1)

        # Header Bar: Slide Counter on Right
        counter_text = f"{idx + 1:02d} / {total_slides:02d}"
        cw = int(draw.textlength(counter_text, font=kicker_font))
        cx = width - cw - 70
        kdraw.rounded_rectangle([(cx - 14, ky - 8), (cx + cw + 14, ky + kicker_font.size + 8)],
                                radius=14, fill=theme.get("pill_bg", (24, 16, 11, 220)),
                                outline=theme.get("pill_border", theme["accent"]), width=1)
        canvas = Image.alpha_composite(canvas.convert("RGBA"), k_box).convert("RGB")
        draw = ImageDraw.Draw(canvas)
        draw.text((kx + kw // 2, ky + kicker_font.size // 2), kicker_text, font=kicker_font,
                  fill=theme.get("pill_text", theme["accent"]), anchor="mm")
        draw.text((cx + cw // 2, ky + kicker_font.size // 2), counter_text, font=kicker_font,
                  fill=theme.get("pill_text", theme["accent"]), anchor="mm")

        # Slide Headline
        h_font = _font("title", 40)
        hy = 115
        max_w = width - 130
        for line in _wrap(draw, heading.upper(), h_font, max_w)[:2]:
            draw.text((width // 2 + 2, hy + 2), line, font=h_font, fill=(0, 0, 0, 200), anchor="ma")
            draw.text((width // 2, hy), line, font=h_font, fill=theme["text_primary"], anchor="ma")
            hy += int(h_font.size * 1.20)

        # Editorial Card Container
        card_x0, card_x1 = 60, width - 60
        card_y0, card_y1 = hy + 20, height - 90
        card_w = card_x1 - card_x0
        card_h = card_y1 - card_y0

        card_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        cdraw = ImageDraw.Draw(card_img)
        cdraw.rounded_rectangle([(card_x0, card_y0), (card_x1, card_y1)],
                                radius=24, fill=(22, 15, 10, 235),
                                outline=theme.get("pill_border", (212, 163, 64, 160)), width=2)
        canvas = Image.alpha_composite(canvas.convert("RGBA"), card_img).convert("RGB")
        draw = ImageDraw.Draw(canvas)

        # Content Card Interior: Guaranteed high-contrast typography
        card_text_primary = (255, 252, 245)   # 100% luminous warm white
        card_text_body = (240, 230, 215)      # Crisp high-contrast cream
        card_accent_gold = (255, 210, 85)     # Radiant warm gold
        card_sub_box = (36, 24, 16, 245)      # Distinct rich contrast box

        badge_font = _font("footer", 16)
        pill_label = "EXPERT ANALYSIS" if "blend" in content_full else "TRUTH & TRANSPARENCY"
        pl_w = int(draw.textlength(pill_label, font=badge_font))
        pl_x = card_x0 + 32
        pl_y = card_y0 + 26
        pl_box = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        pldraw = ImageDraw.Draw(pl_box)
        pldraw.rounded_rectangle([(pl_x - 12, pl_y - 6), (pl_x + pl_w + 12, pl_y + badge_font.size + 6)],
                                 radius=12, fill=(35, 24, 15, 230), outline=card_accent_gold, width=1)
        canvas = Image.alpha_composite(canvas.convert("RGBA"), pl_box).convert("RGB")
        draw = ImageDraw.Draw(canvas)
        draw.text((pl_x + pl_w // 2, pl_y + badge_font.size // 2), pill_label, font=badge_font,
                  fill=card_accent_gold, anchor="mm")

        # Dynamic Body Insights
        b_font = _font("body", 27)
        by_pos = pl_y + 56
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", body) if s.strip()]
        if not sentences:
            sentences = [body]

        for s_idx, sent in enumerate(sentences[:2]):
            bullet_prefix = "[ • ] "
            bullet_w = int(draw.textlength(bullet_prefix, font=b_font))
            draw.text((card_x0 + 32, by_pos), bullet_prefix, font=b_font, fill=card_accent_gold, anchor="la")

            wrapped_lines = _wrap_lines(draw, sent, b_font, card_w - 64 - bullet_w, max_lines=3)
            for l_idx, wline in enumerate(wrapped_lines):
                draw.text((card_x0 + 32 + bullet_w, by_pos), wline, font=b_font,
                          fill=card_text_primary if l_idx == 0 else card_text_body, anchor="la")
                by_pos += int(b_font.size * 1.35)
            by_pos += 16

        # Lower Highlight Banner inside card
        banner_h = 68
        banner_y0 = card_y1 - banner_h - 22

        # 1. Feature Box: "WHAT THIS MEANS FOR YOUR CUP"
        box1_y0 = by_pos + 12
        box1_h = 195
        box1_y1 = box1_y0 + box1_h

        box_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        b_draw = ImageDraw.Draw(box_img)
        b_draw.rounded_rectangle([(card_x0 + 28, box1_y0), (card_x1 - 28, box1_y1)],
                                 radius=16, fill=card_sub_box,
                                 outline=(225, 175, 75, 200), width=1)
        canvas = Image.alpha_composite(canvas.convert("RGBA"), box_img).convert("RGB")
        draw = ImageDraw.Draw(canvas)

        draw.line([(card_x0 + 44, box1_y0 + 20), (card_x0 + 44, box1_y1 - 20)], fill=card_accent_gold, width=4)

        q_font = _font("title", 22)
        box_header = "WHAT THIS MEANS FOR YOUR CUP"
        if "freeze" in content_full:
            box_header = "THE PURITY AROMA DIFFERENCE"
        elif "standard" in content_full:
            box_header = "WHY PURE ARABICA & ROBUSTA WINS"
        from content_generator.creative import render_claims as _rc_hdr
        box_header = _rc_hdr.guard(box_header)  # never "PURE" under an Ultra Blend scope
        draw.text((card_x0 + 64, box1_y0 + 22), box_header, font=q_font, fill=card_accent_gold)

        exp_font = _font("body", 22)
        if "chicory" in content_full or "filler" in content_full:
            exp_text = "Read the ingredients panel. It tells you exactly what is in the jar, so you can pick the cup you actually want."
        elif "blend" in content_full:
            exp_text = "A blend lists its ratio on the label. Ultra Blend is 80% Arabica and 20% chicory: smooth, mellow and made for milk coffee."
        elif "freeze" in content_full:
            exp_text = "Freeze-drying operates under gentle vacuum freezing, locking in delicate natural coffee oils that commercial high-heat spray drying completely destroys."
        else:
            exp_text = "Know your jar, know your cup. Every Purity Beans label shows exactly what goes into it."

        ey = box1_y0 + 62
        for eline in _wrap_lines(draw, exp_text, exp_font, card_w - 120, max_lines=4):
            draw.text((card_x0 + 64, ey), eline, font=exp_font, fill=card_text_primary)
            ey += int(exp_font.size * 1.34)

        # 2. Checklist Box: "3-SECOND LABEL CHECK"
        box2_y0 = box1_y1 + 16
        box2_y1 = banner_y0 - 18
        if box2_y1 - box2_y0 >= 130:
            box2_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            b2_draw = ImageDraw.Draw(box2_img)
            b2_draw.rounded_rectangle([(card_x0 + 28, box2_y0), (card_x1 - 28, box2_y1)],
                                      radius=16, fill=(28, 19, 13, 240),
                                      outline=(225, 175, 75, 130), width=1)
            canvas = Image.alpha_composite(canvas.convert("RGBA"), box2_img).convert("RGB")
            draw = ImageDraw.Draw(canvas)

            check_font = _font("title", 20)
            draw.text((card_x0 + 44, box2_y0 + 16), "QUICK LABEL CHECKLIST", font=check_font, fill=card_accent_gold)

            chk_font = _font("body", 20)
            steps = [
                ("1.", "Read the back panel: the ingredients list tells the real story."),
                ("2.", "Check the ratio: a blend states its coffee and chicory split on the pack."),
                ("3.", "Pick your cup: Bold, Purista and Purica are pure coffee; Ultra Blend is an 80/20 blend."),
            ]
            cy = box2_y0 + 48
            for num, stext in steps:
                draw.text((card_x0 + 44, cy), num, font=chk_font, fill=card_accent_gold)
                for sline in _wrap_lines(draw, stext, chk_font, card_w - 110, max_lines=2):
                    draw.text((card_x0 + 72, cy), sline, font=chk_font, fill=card_text_primary)
                    cy += int(chk_font.size * 1.30)
                cy += 6

        banner_box = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        bndraw = ImageDraw.Draw(banner_box)
        bndraw.rounded_rectangle([(card_x0 + 24, banner_y0), (card_x1 - 24, banner_y0 + banner_h)],
                                 radius=16, fill=(32, 22, 14, 245), outline=(225, 175, 75, 160), width=1)
        canvas = Image.alpha_composite(canvas.convert("RGBA"), banner_box).convert("RGB")
        draw = ImageDraw.Draw(canvas)
        callout_font = _font("footer", 16)
        c_text = _sanitize_text("PURITY BEANS  |  " + _rc_strip().upper() + "  |  p3online.in")
        draw.text((card_x0 + card_w // 2, banner_y0 + banner_h // 2), c_text, font=callout_font,
                  fill=(255, 225, 140), anchor="mm")

        # Progress Bar Line
        p_track_y = height - 52
        draw.line([(60, p_track_y), (width - 60, p_track_y)], fill=(55, 38, 22), width=3)
        prog_w = int((width - 120) * (idx + 1) / total_slides)
        draw.line([(60, p_track_y), (60 + prog_w, p_track_y)], fill=theme["accent"], width=3)

        # Minimalist Brand Footer
        f_font = _font("footer", 14)
        draw.text((width // 2, height - 26), "PURITY BEANS  |  THE CLEAN COFFEE STANDARD  |  p3online.in",
                  font=f_font, fill=theme["accent"], anchor="mm")

    # ── FINAL SLIDE: HIGH-CONVERTING OUTRO & CTA ──────────────────────────────
    else:
        table_h = int(height * 0.36)
        table_y = height - table_h

        bg_top = theme.get("bg_top", theme["bg"])
        bg_mid = theme.get("bg_mid", theme["bg"])
        for y in range(table_y):
            f = y / max(1, table_y)
            c = tuple(int(bg_top[j] + (bg_mid[j] - bg_top[j]) * f) for j in range(3))
            ImageDraw.Draw(canvas).line([(0, y), (width, y)], fill=c)

        try:
            glow_size = int(width * 0.90)
            glow_mask = Image.new("L", (glow_size, glow_size), 0)
            glow_draw = ImageDraw.Draw(glow_mask)
            for r in range(glow_size // 2, 0, -3):
                alpha = int(190 * (1.0 - (r / (glow_size // 2))) ** 1.8)
                glow_draw.ellipse(
                    [(glow_size // 2 - r, glow_size // 2 - r), (glow_size // 2 + r, glow_size // 2 + r)],
                    fill=alpha
                )
            glow_mask = glow_mask.filter(ImageFilter.GaussianBlur(38))
            spotlight = Image.new("RGB", (glow_size, glow_size), theme["spotlight"])
            canvas.paste(spotlight, (width - glow_size + 100, int(height * 0.25)), mask=glow_mask)
        except Exception as e:
            logger.debug("[real_jar] Outro spotlight failed: %s", e)

        table_surf = Image.new("RGBA", (width, table_h), (0, 0, 0, 0))
        t_top = theme.get("table_top", (26, 18, 12))
        t_bot = theme.get("table_bot", (16, 11, 8))
        tpx = table_surf.load()
        for y in range(table_h):
            f = y / max(1, table_h)
            c = tuple(int(t_top[j] + (t_bot[j] - t_top[j]) * f) for j in range(3))
            for x in range(width):
                tpx[x, y] = (c[0], c[1], c[2], 255)
        tdraw = ImageDraw.Draw(table_surf)
        tdraw.line([(0, 0), (width, 0)], fill=theme.get("horizon", (140, 95, 45)), width=2)
        canvas.paste(table_surf.convert("RGB"), (0, table_y))

        # Real Studio Jar Staged on Right
        jar_path = _get_studio_front_jar(day, idx)
        if jar_path:
            try:
                jar = knockout_white(Image.open(jar_path))
                target_h = int(height * 0.48)
                ratio = target_h / jar.height
                jar = jar.resize((int(jar.width * ratio), target_h), resample_filter)
                jx = width - jar.width - 50
                jy = height - jar.height - int(height * 0.08)

                shadow_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
                sdraw = ImageDraw.Draw(shadow_layer)
                s_w = int(jar.width * 1.35)
                s_h = int(jar.height * 0.10)
                s_x = jx + (jar.width - s_w) // 2
                s_y = jy + jar.height - int(s_h * 0.50)
                sdraw.ellipse([(s_x, s_y), (s_x + s_w, s_y + s_h)], fill=(6, 4, 2, 140))

                c_w = int(jar.width * 0.94)
                c_h = int(jar.height * 0.04)
                c_x = jx + (jar.width - c_w) // 2
                c_y = jy + jar.height - int(c_h * 0.70)
                sdraw.ellipse([(c_x, c_y), (c_x + c_w, c_y + c_h)], fill=(2, 1, 1, 230))

                shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(10))
                canvas = Image.alpha_composite(canvas.convert("RGBA"), shadow_layer).convert("RGB")
                canvas.paste(jar, (jx, jy), jar)
            except Exception as e:
                logger.debug("[real_jar] Outro jar staging failed: %s", e)

        draw = ImageDraw.Draw(canvas)

        # Header: Verdict Pill + Counter
        kicker_font = _font("footer", 16)
        kicker_text = "THE VERDICT  |  TAKE ACTION"
        kw = int(draw.textlength(kicker_text, font=kicker_font))
        kx = 60
        ky = 52
        k_box = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        kdraw = ImageDraw.Draw(k_box)
        kdraw.rounded_rectangle([(kx - 14, ky - 8), (kx + kw + 14, ky + kicker_font.size + 8)],
                                radius=14, fill=theme.get("pill_bg", (24, 16, 11, 220)),
                                outline=theme.get("pill_border", theme["accent"]), width=1)

        counter_text = f"{total_slides:02d} / {total_slides:02d}"
        cw = int(draw.textlength(counter_text, font=kicker_font))
        cx = width - cw - 70
        kdraw.rounded_rectangle([(cx - 14, ky - 8), (cx + cw + 14, ky + kicker_font.size + 8)],
                                radius=14, fill=theme.get("pill_bg", (24, 16, 11, 220)),
                                outline=theme.get("pill_border", theme["accent"]), width=1)
        canvas = Image.alpha_composite(canvas.convert("RGBA"), k_box).convert("RGB")
        draw = ImageDraw.Draw(canvas)
        draw.text((kx + kw // 2, ky + kicker_font.size // 2), kicker_text, font=kicker_font,
                  fill=theme.get("pill_text", theme["accent"]), anchor="mm")
        draw.text((cx + cw // 2, ky + kicker_font.size // 2), counter_text, font=kicker_font,
                  fill=theme.get("pill_text", theme["accent"]), anchor="mm")

        # Headline
        h_font = _font("title", 40)
        hy = 120
        max_w = width - 120
        outro_heading = heading if heading else "DRINK PURE, REAL COFFEE. NEVER SETTLE."
        for line in _wrap(draw, outro_heading.upper(), h_font, max_w)[:2]:
            draw.text((60, hy), line, font=h_font, fill=theme["text_primary"], anchor="la")
            hy += int(h_font.size * 1.20)

        # High-Converting CTA Action Card (Left Area)
        card_w = int(width * 0.52)
        card_h = int(height * 0.53)
        card_x0, card_y0 = 60, hy + 24
        card_x1, card_y1 = card_x0 + card_w, card_y0 + card_h

        card_img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        cdraw = ImageDraw.Draw(card_img)
        cdraw.rounded_rectangle([(card_x0, card_y0), (card_x1, card_y1)],
                                radius=20, fill=(22, 15, 10, 235),
                                outline=theme["accent"], width=2)
        canvas = Image.alpha_composite(canvas.convert("RGBA"), card_img).convert("RGB")
        card_text_primary = (255, 252, 245)
        card_text_body = (240, 230, 215)
        card_accent_gold = (255, 210, 85)

        act_font = _font("body", 22)
        actions = [
            ("SAVE THIS POST", "Bookmark for your next grocery or coffee run"),
            ("SHARE THE TRUTH", "Send to a friend who drinks instant coffee"),
            ("TASTE REAL COFFEE", "Pure coffee in a lead-free glass jar"),
        ]
        ay = card_y0 + 24
        for title, desc in actions:
            draw.text((card_x0 + 20, ay), f"[ • ]  {title}", font=act_font, fill=card_accent_gold, anchor="la")
            ay += 30
            desc_font = _font("body", 18)
            for dline in _wrap_lines(draw, desc, desc_font, card_w - 40, max_lines=2):
                draw.text((card_x0 + 44, ay), dline, font=desc_font, fill=card_text_body, anchor="la")
                ay += 25
            ay += 14

        # Glowing CTA Button with vector arrow
        btn_w = card_w - 40
        btn_h = 52
        btn_x0 = card_x0 + 20
        btn_y0 = card_y1 - btn_h - 20
        btn_box = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        bdraw = ImageDraw.Draw(btn_box)
        bdraw.rounded_rectangle([(btn_x0, btn_y0), (btn_x0 + btn_w, btn_y0 + btn_h)],
                                radius=16, fill=(212, 163, 64, 240), outline=(255, 235, 180), width=1)
        canvas = Image.alpha_composite(canvas.convert("RGBA"), btn_box).convert("RGB")
        draw = ImageDraw.Draw(canvas)
        btn_font = _font("footer", 18)
        btn_title = "ORDER AT p3online.in"
        btw = int(draw.textlength(btn_title, font=btn_font))
        draw.text((btn_x0 + (btn_w - btw) // 2 - 8, btn_y0 + btn_h // 2), btn_title,
                  font=btn_font, fill=(18, 12, 7), anchor="mm")
        _draw_vector_arrow(draw, btn_x0 + (btn_w + btw) // 2 + 4, btn_y0 + btn_h // 2, size=12, fill=(18, 12, 7))

        # Footer
        f_font = _font("footer", 15)
        fy = height - 36
        draw.line([(60, fy - 14), (width - 60, fy - 14)], fill=theme["accent"], width=1)
        draw.text((width // 2, fy), _sanitize_text(_rc_footer()),
                  font=f_font, fill=theme["accent"], anchor="mm")

    # Save
    from content_generator.core.ist_dates import today_ist
    os.makedirs(_OUT_DIR, exist_ok=True)
    # A backfill renders a past content day; its files must carry that day's
    # date or the publisher (which filters by content date) never finds them.
    date_str = (os.getenv("CREATIVE_ASSET_DATE") or "").strip()[:10] or today_ist().isoformat()
    path = os.path.join(_OUT_DIR, f"{label}_{date_str}.jpg")
    canvas.save(path, "JPEG", quality=90)
    logger.info("[real_jar] Composed carousel slide %d/%d -> %s", idx + 1, total_slides, path)

    # Record verified provenance for carousel slide
    try:
        from content_generator.creative.jar_provenance import record_jar_provenance
        jar_p = _get_studio_front_jar(day, idx)
        if jar_p:
            record_jar_provenance(path, jar_asset_id=jar_p, render_source="real_jar",
                                  on_image_text=f"{_sanitize_text(heading)} {_sanitize_text(body)}",
                                  jar_visible=not is_middle)   # middle slides are text cards
    except Exception as e:
        logger.debug("[real_jar] Provenance recording skipped: %s", e)

    return path


import contextvars as _contextvars

# Set while a reel thumbnail renders, so its held-render retry drops the FOLLOW pill.
_REEL_THUMB = _contextvars.ContextVar("pb_reel_thumb", default=False)


def compose_reel_thumbnail(reel: dict, day: int, label: str = "reel_1") -> str | None:
    """9:16 thumbnail from the reel's hook text + a real jar photo."""
    headline = str(reel.get("hook_text") or reel.get("hook") or "READ THE LABEL")
    token = _REEL_THUMB.set(True)
    try:
        return compose_post_image(
            headline=headline, body="", day=day, idx=7, product=reel.get("product"),
            width=1080, height=1920, label=f"{label}_thumb_day{day}",
        )
    finally:
        _REEL_THUMB.reset(token)


def _static_label(args, kwargs) -> str:
    return str(kwargs.get("label") or (args[7] if len(args) > 7 else "brand_post"))


def _is_reel_thumb(label) -> bool:
    return bool(_REEL_THUMB.get()) or "thumb" in str(label or "").lower()


def _constrained_hero_retry(args, kwargs, label: str) -> str | None:
    """Nightly 13 Dec: a held static render is re-rendered as a thumb-stop hero card
    with the layout constraints (jar >= half the frame, headline <= 4 words, no body
    text) and must clear the same unchanged 8.0 gate. Returns the passing path."""
    from content_generator.creative import hero_cards as _hc
    from content_generator.creative import static_gate as _sg
    get = lambda name, pos, default=None: kwargs.get(name, args[pos] if len(args) > pos else default)
    headline = str(get("headline", 0, "") or "")
    day = int(get("day", 2, 0) or 0)
    idx = int(get("idx", 3, 0) or 0)
    width = int(get("width", 4, 1080) or 1080)
    height = int(get("height", 5, 1080) or 1080)
    product = get("product", 6, None)
    hook = _hc.yt_hook(headline, None, day)
    tall = height > width * 1.5
    for bump in range(len(_hc.LAYOUTS)):
        path = _hc.render_fallback(hook, day=day, idx=idx + bump + 1, width=width, height=height,
                                   product=product, label=label,
                                   cta=("FOLLOW @PUREPANTRYPROVISIONS" if tall and not _is_reel_thumb(label)
                                        else None), out_dir=_OUT_DIR)
        if path and (not _sg.enabled() or _sg.check(path).get("passed") is True):
            logger.info("[real_jar] %s held render regenerated with hero layout constraints: %s", label, path)
            return path
    return None


def compose_post_image(*args, **kwargs):
    """Renders with the on-image claim guard scoped to this frame's SKU."""
    from content_generator.creative import render_claims as _rc
    product = kwargs.get("product") if "product" in kwargs else (args[6] if len(args) > 6 else None)
    tok = _rc.set_sku(product)
    try:
        path = _compose_post_image_impl(*args, **kwargs)
    finally:
        _rc.reset_sku(tok)
    # Nightly 9 Dec: a static fallback is returned only when it clears the 8.0 gate.
    from content_generator.creative import static_gate as _sg
    label = _static_label(args, kwargs)
    gated = _sg.gate_render(path, label=label)
    if gated or not path:
        return gated
    # Nightly 13 Dec: the render existed but missed the 8.0 gate (instagram_post then
    # ended in no_images). Regenerate with the hero layout constraints instead.
    return _constrained_hero_retry(args, kwargs, label)


def compose_carousel_slide(*args, product=None, **kwargs):
    """Carousel slide; SKU comes from the caller, else the day's jar (DCG-26).

    The resolved SKU scopes both the claim guard and every renderer below, so
    the jar drawn and the claims allowed are always the same product.
    """
    from content_generator.creative import render_claims as _rc
    if product is None and _carousel_product.get():
        product = _carousel_product.get()
    if product is None:
        day = kwargs.get("day", args[2] if len(args) > 2 else 0)
        try:
            from content_generator.creative.sku_rotation import sku_for_render
            product = sku_for_render(day)
        except Exception:
            product = None
    tok = _rc.set_sku(product)
    ptok = _carousel_product.set(str(product or ""))
    is_idea = _idea_spec.get() is not None
    try:
        path = _compose_carousel_slide_impl(*args, **kwargs)
    finally:
        _carousel_product.reset(ptok)
        _rc.reset_sku(tok)
    if is_idea:
        return path  # DCG-27 idea slides keep their own idea_slide_checks
    # Nightly 9 Dec: cover / CTA / legacy slides must clear the 8.0 gate or are held.
    from content_generator.creative import static_gate as _sg
    label = kwargs.get("label") or (args[7] if len(args) > 7 else "carousel_slide")
    return _sg.gate_render(path, label=str(label))
