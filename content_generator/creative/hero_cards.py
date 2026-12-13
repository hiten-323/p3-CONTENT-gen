"""Thumb-stop hero cards for static feed posts, carousel covers, Stories and FB.

Why (DCG-26, 8 Dec 2026): the live feed tile was a near-black poster with a
four-line headline and a small jar. Nothing for the eye to land on. These
templates make the real jar the hero (jar plus its colour disc fill at least
40% of the frame), cap the on-image hook at seven words in heavy condensed
type, keep one focal point, and change palette and layout tile to tile.

Rules kept: official studio cutouts only (premium_cards.load_jar), the jar is
always fully in frame and never overlapped by text, every drawn string goes
through render_claims.guard and onscreen_text.strip_links, and the footer
shows the bare domain only.
"""
from __future__ import annotations

import os
import re

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from content_generator.creative import premium_cards as pc
from content_generator.creative import render_claims as rc

LAYOUTS = ("hero_side", "hero_split", "hero_stack", "hero_mirror")
MAX_HOOK_WORDS = 4  # nightly 13 Dec: on-screen headline is 4 words or fewer
MIN_HERO_FRAC = 0.40          # jar + disc share of the frame
MIN_JAR_HEIGHT_FRAC = 0.50    # the jar itself is never small
FOOTER = "PURITY BEANS  \u00b7  p3online.in"

# Vivid mid-tone grades sampled from each label, so the grid is not all black.
POP = {
    "bold": {"deep": (34, 14, 70), "mid": (92, 44, 160), "glow": (186, 140, 246),
             "accent": (255, 214, 120), "ink": (255, 255, 255), "panel": (255, 214, 120)},
    "purica": {"deep": (6, 44, 36), "mid": (16, 104, 82), "glow": (130, 214, 176),
               "accent": (255, 226, 150), "ink": (255, 255, 255), "panel": (236, 222, 170)},
    "purista": {"deep": (70, 18, 10), "mid": (168, 58, 32), "glow": (252, 156, 102),
                "accent": (255, 232, 176), "ink": (255, 255, 255), "panel": (232, 150, 92)},
    "ultra_blend": {"deep": (52, 24, 4), "mid": (150, 82, 10), "glow": (246, 178, 56),
                    "accent": (255, 232, 160), "ink": (255, 250, 236), "panel": (44, 22, 6)},
}

# Fallback hooks: true for the jar shown, never a health, price or urgency line.
HOOK_BANK = {
    "bold": ("Just coffee. Nothing else.", "Read the back label."),
    "purica": ("Freeze-dried pure Arabica.", "Arabica, exactly as labelled."),
    "purista": ("Freeze-dried pure Robusta.", "Robusta, exactly as labelled."),
    "ultra_blend": ("80% Arabica, 20% chicory.", "Made for milk coffee."),
    "prima": ("Pure Arabica. Agglomerated.",),
}
_GENERIC_HOOK = ("Read the label first.",)
_TRAIL_STOP = {"the", "a", "an", "of", "to", "on", "in", "your", "is", "and", "or", "with",
               "for", "at", "it", "that", "this", "by", "from", "not", "but", "you"}


def palettes(sku: str) -> list[dict]:
    out = [POP[sku]] if sku in POP else []
    for p in pc.PALETTES.get(sku, []):
        q = dict(p)
        # A light panel on an already bright amber grade washes the frame out.
        q.setdefault("panel", p["deep"] if sku == "ultra_blend" else p["accent"])
        out.append(q)
    return out or [dict(POP["bold"])]


def _words(text: str) -> list[str]:
    return [w for w in re.split(r"\s+", str(text or "").strip()) if w]


def short_hook(text, sku: str | None = None, seed: int = 0, max_words: int = MAX_HOOK_WORDS) -> str:
    """At most ``max_words`` words for the image. The full line stays in the caption."""
    from content_generator.core.onscreen_text import strip_links
    t = strip_links(text)
    t = re.sub(r"\s+", " ", t)
    t = re.sub(r"[\U0001F000-\U0001FFFF\u2600-\u27BF#]+", "", t).strip()
    if t and len(_words(t)) <= max_words:
        return t
    # Whole sentences only (a comma fragment like "Not the jar" reads as a cut).
    for clause in re.split(r"(?<=[.!?:;\u2014])\s+|\s+[\u2014-]\s+", t):
        clause = clause.strip(" ,;:\u2014-")
        n = len(_words(clause))
        if 2 <= n <= max_words:
            return clause
    bank = HOOK_BANK.get(sku or "", _GENERIC_HOOK)
    return bank[seed % len(bank)]


YT_MAX_HOOK_WORDS = 4  # nightly 9 Dec: YouTube Short frames carry 4 words or fewer


def yt_hook(text, sku: str | None = None, seed: int = 0) -> str:
    """At most four whole words for a YouTube Short frame; the full line stays in the description."""
    hook = short_hook(text, sku, seed, max_words=YT_MAX_HOOK_WORDS)
    if hook and len(_words(hook)) <= YT_MAX_HOOK_WORDS:
        return hook
    return "READ THE LABEL"


def hook_font(size: int):
    for c in ("brand_assets/fonts/Anton-Regular.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
              "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"):
        if os.path.exists(c):
            return ImageFont.truetype(c, size)
    return ImageFont.load_default()


def _fit(d, text, max_w, max_h, start, min_size=56, max_lines=4):
    size = start
    while size >= min_size:
        f = hook_font(size)
        lines = pc._wrap(d, text, f, max_w, 99)
        if (len(lines) <= max_lines and len(lines) * size * 1.08 <= max_h
                and all(d.textlength(ln, font=f) <= max_w for ln in lines)):
            return f, lines
        size -= 4
    f = hook_font(min_size)
    return f, pc._wrap(d, text, f, max_w, max_lines)


def _is_light(rgb) -> bool:
    return (0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]) > 140


def _draw_text(canvas, xy, s, font, fill, anchor="la"):
    if _is_light(fill):
        sh = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        ImageDraw.Draw(sh).text((xy[0] + 3, xy[1] + 5), s, font=font, fill=(0, 0, 0, 170), anchor=anchor)
        canvas.alpha_composite(sh.filter(ImageFilter.GaussianBlur(6)))
    ImageDraw.Draw(canvas).text(xy, s, font=font, fill=fill, anchor=anchor)


def _disc(canvas, cx, cy, r, pal):
    """The jar's stage: a soft colour disc with a thin accent ring."""
    W, H = canvas.size
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    steps = 26
    for i in range(steps):
        t = i / (steps - 1)
        rr = r * (1 - 0.55 * t)
        c = pc._lerp(pal["mid"], pal["glow"], t)
        d.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), fill=c + (255,))
    canvas.alpha_composite(layer.filter(ImageFilter.GaussianBlur(max(6, r // 18))))
    ring = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(ring).ellipse((cx - r * 1.04, cy - r * 1.04, cx + r * 1.04, cy + r * 1.04),
                                 outline=pal["accent"] + (150,), width=max(2, W // 360))
    canvas.alpha_composite(ring)
    return (max(0, cx - r), max(0, cy - r), min(W, cx + r), min(H, cy + r))


def _jar(sku, max_h, max_w):
    jar = pc.load_jar(sku, int(max_h), source=pc.official_jar_asset(sku))
    if jar.width > max_w:
        s = max_w / jar.width
        jar = jar.resize((int(jar.width * s), int(jar.height * s)), Image.LANCZOS)
    return jar


def _pill(canvas, x, y, text, pal, max_w, fill=None):
    d = ImageDraw.Draw(canvas)
    size = max(22, canvas.size[0] // 34)
    f = pc._font("sans", size)
    while d.textlength(text, font=f) + size * 1.6 > max_w and size > 16:
        size -= 2
        f = pc._font("sans", size)
    tw = d.textlength(text, font=f)
    box = (x, y, x + tw + size * 1.6, y + size * 2.1)
    fill = fill or pal["accent"]
    d.rounded_rectangle(box, radius=int(size * 1.05), fill=fill)
    ink = (20, 12, 4) if _is_light(fill) else (255, 255, 255)
    d.text((box[0] + size * 0.8, (box[1] + box[3]) / 2), text, font=f, fill=ink, anchor="lm")
    return box


def _chip(canvas, x, y, sku, pal, max_w):
    t = rc.guard(rc.strip_for(sku).upper(), rc.sku_class(sku))
    d = ImageDraw.Draw(canvas)
    size = max(18, canvas.size[0] // 50)
    f = pc._font("sans", size)
    while d.textlength(t, font=f) + 36 > max_w and size > 14:
        size -= 1
        f = pc._font("sans", size)
    tw = d.textlength(t, font=f)
    col = pal["accent"]
    box = (x, y, x + tw + 36, y + size * 2)
    bg = (0, 0, 0, 110) if _is_light(col) else (255, 255, 255, 120)
    d.rounded_rectangle(box, radius=size, outline=col, width=2, fill=bg)
    d.text((x + 18, y + size), t, font=f, fill=col, anchor="lm")
    return box, size


def render(sku: str, headline: str, sub: str = "", *, width=1080, height=1350, layout=None,
           palette_idx=0, cta: str | None = None, seed=0, out_path=None, swipe=False, **_ignored) -> dict:
    """One thumb-stop card. Same meta contract as premium_cards.render, plus hero fields.

    Paint order: background, colour panel, disc, jar, then type, so nothing
    ever sits over the hook and nothing ever sits over the jar.
    """
    tok = rc.set_sku(sku)
    try:
        pals = palettes(sku)
        pal = pals[palette_idx % len(pals)]
        layout = layout if layout in LAYOUTS else LAYOUTS[seed % len(LAYOUTS)]
        W, H = width, height
        tall = H > W * 1.4
        m = int(W * 0.065)
        top = int(H * (0.12 if tall else 0.075))
        bottom = int(H * (0.085 if tall else 0.075))  # nightly 13 Dec: room for a hero jar
        floor = H - bottom
        hook = rc.guard(short_hook(headline, sku, seed)).upper()
        light = {"hero_side": (0.68, 0.45), "hero_mirror": (0.32, 0.45),
                 "hero_split": (0.75, 0.5), "hero_stack": (0.5, 0.62)}[layout]
        canvas, _ = pc.background(W, H, pal, seed=seed, light=light)
        d = ImageDraw.Draw(canvas)
        chip_h = max(18, W // 50) * 2
        extra_h = chip_h + int(H * 0.02) + (int(max(22, W // 34) * 2.1 + H * 0.025) if cta else 0) \
            + (int(max(20, W // 44) * 1.2 + H * 0.03) if swipe and not cta else 0)
        ink = pal["ink"]
        pw = 0
        # ── geometry ──
        if layout == "hero_split":
            pw = int(W * (0.40 if tall else 0.46))
            ink = (24, 12, 4) if _is_light(pal["panel"]) else (255, 250, 240)
            col_x, col_w = m, pw - 2 * m
            jar = _jar(sku, (floor - top) * 0.98, (W - pw) - m)
            cx = pw + (W - pw) // 2
        elif layout in ("hero_side", "hero_mirror"):
            jar = _jar(sku, (floor - top) * (0.92 if tall else 0.90), W * (0.60 if tall else 0.44))
            gap = int(W * 0.05)
            if layout == "hero_side":
                cx = W - m - jar.width // 2
                col_x = m
                col_w = cx - jar.width // 2 - gap - m
            else:
                cx = m + jar.width // 2
                col_x = cx + jar.width // 2 + gap
                col_w = W - m - col_x
        else:  # hero_stack
            col_x, col_w = m, W - 2 * m
        if layout == "hero_stack":
            f, lines = _fit(d, hook, col_w, H * (0.17 if not tall else 0.16), start=int(W * 0.14), max_lines=2)
            lh = int(f.size * 1.04)
            y_text = top
            text_bottom = y_text + lh * len(lines)
            avail = floor - (text_bottom + extra_h + H * 0.03)
            jar = _jar(sku, avail, W * (0.78 if tall else 0.60))  # nightly 13 Dec: bigger Story jar
            cx = W // 2
        else:
            f, lines = _fit(d, hook, col_w, (floor - top) * 0.60, start=int(W * 0.13), max_lines=5)
            lh = int(f.size * 1.04)
            block_h = lh * len(lines) + extra_h
            y_text = max(top, int((top + floor) / 2 - block_h / 2))
            text_bottom = y_text + lh * len(lines)
        base_y = int(floor - H * 0.01)
        jy0 = base_y - jar.height
        r = int(max(jar.height * 0.56, jar.width * 0.95))
        # ── paint: disc, panel, jar ──
        hero_box = _disc(canvas, cx, jy0 + jar.height // 2, r, pal)
        if pw:
            canvas.alpha_composite(Image.new("RGBA", (pw, H), pal["panel"] + (255,)), (0, 0))
            hero_box = (max(hero_box[0], pw), hero_box[1], hero_box[2], hero_box[3])
        jb = pc.place_jar(canvas, jar, int(cx), base_y, pal, floor_y=H - int(bottom * 0.45))
        # ── type ──
        texts = []
        y = y_text
        for ln in lines:
            tw = d.textlength(ln, font=f)
            if layout == "hero_stack":
                _draw_text(canvas, (W / 2, y), ln, f, ink, anchor="ma")
                texts.append((W / 2 - tw / 2, y, W / 2 + tw / 2, y + lh))
            else:
                _draw_text(canvas, (col_x, y), ln, f, ink)
                texts.append((col_x, y, col_x + tw, y + lh))
            y += lh
        t = rc.guard(rc.strip_for(sku).upper(), rc.sku_class(sku))
        if layout == "hero_stack":
            tw = d.textlength(t, font=pc._font("sans", max(18, W // 50))) + 36
            chip, bpx = _chip(canvas, W / 2 - tw / 2, text_bottom + H * 0.012, sku, pal, col_w)
        else:
            chip, bpx = _chip(canvas, col_x, text_bottom + H * 0.02, sku, pal, col_w)
        texts.append(chip)
        if cta:
            label = rc.guard(cta)
            px = col_x
            if layout == "hero_stack":
                pf = pc._font("sans", max(22, W // 34))
                px = W / 2 - (d.textlength(label, font=pf) + max(22, W // 34) * 1.6) / 2
            # On the split panel the pill takes the dark grade so it never melts into the panel.
            texts.append(_pill(canvas, px, chip[3] + H * 0.025, label, pal, col_w,
                               fill=pal["deep"] if layout == "hero_split" and _is_light(pal["panel"]) else None))
        elif swipe:
            sf = pc._font("sans", max(20, W // 44))
            sx = col_x if layout != "hero_stack" else W / 2 - d.textlength("SWIPE  \u2192", font=sf) / 2
            sy = chip[3] + H * 0.03
            scol = ink if layout == "hero_split" else pal["accent"]
            ImageDraw.Draw(canvas).text((sx, sy), "SWIPE  \u2192", font=sf, fill=scol)
            texts.append((sx, sy, sx + d.textlength("SWIPE  \u2192", font=sf), sy + sf.size * 1.2))
        # Small brand footer: bare domain only, on the type side.
        ff = pc._font("sans", max(18, W // 54))
        fy = H - int(bottom * 0.45) + 4
        fcol = ink if layout == "hero_split" else pal["accent"]
        if layout == "hero_mirror":
            ImageDraw.Draw(canvas).text((W - m, fy), FOOTER, font=ff, fill=fcol, anchor="rm")
        elif layout == "hero_stack":
            ImageDraw.Draw(canvas).text((W / 2, fy), FOOTER, font=ff, fill=fcol, anchor="mm")
        else:
            ImageDraw.Draw(canvas).text((m, fy), FOOTER, font=ff, fill=fcol, anchor="lm")
        out_path = out_path or os.path.join(pc._OUT, f"hero_{sku}_{layout}_{seed}.jpg")
        os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
        canvas.convert("RGB").save(out_path, quality=93)
        hb = (min(hero_box[0], jb[0]), min(hero_box[1], jb[1]), max(hero_box[2], jb[2]), max(hero_box[3], jb[3]))
        return {"path": out_path, "layout": layout, "palette": palette_idx, "jar_box": jb,
                "hero_box": hb, "text_boxes": texts, "headline_px": f.size, "body_px": bpx, "sku": sku,
                "hook": hook, "hook_words": len(_words(hook)), "thumb_stop_card": True}
    finally:
        rc.reset_sku(tok)


def hero_fraction(meta: dict, size) -> float:
    W, H = size
    x0, y0, x1, y1 = meta.get("hero_box") or (0, 0, 0, 0)
    return max(0.0, (min(W, x1) - max(0, x0)) * (min(H, y1) - max(0, y0))) / float(W * H)


def is_grid_tile(label) -> bool:
    """Feed post and carousel cover are the profile-grid tiles; layout variety is judged on those."""
    lab = str(label or "").lower()
    return lab.startswith("instagram_post") or lab.startswith("carousel_slide_1_")


def render_fallback(headline: str, *, day: int, idx: int, width: int, height: int, product=None,
                    label: str = "hero", cta: str | None = None, swipe: bool = False,
                    out_dir: str | None = None, date_str: str | None = None,
                    context_text: str = "") -> str | None:
    """Hero card for the legacy composer path (vision scorer held or down).

    The legacy poster had no visual check at all here; this one must clear
    every deterministic visual-gate heuristic plus the thumb-stop checks, or
    the caller keeps its old fallback. None when no try passes.
    """
    if os.getenv("HERO_CARDS", "1") == "0":
        return None
    from PIL import Image as _Image
    from content_generator.creative import visual_gate
    from content_generator.creative.sku_rotation import norm, sku_for_render
    from content_generator.creative import onscreen_guard as og
    headline = og.strip_urls(headline)
    if not product and og.named_skus(f"{headline} {context_text}"):
        return None  # copy names a jar but the caller passed none: DCG-25 holds this, no guessing
    sku = norm(product) or sku_for_render(day)
    if sku not in pc.CUTOUTS or og.product_mismatch(headline, sku, product):
        return None  # the DCG-25 packshot guard decides; the caller's path holds too
    date_str = (date_str or os.getenv("CREATIVE_ASSET_DATE") or "").strip()[:10]
    if not date_str:
        from content_generator.core.ist_dates import today_ist
        date_str = today_ist().isoformat()
    out_dir = out_dir or os.getenv("CREATIVE_OUTPUT_DIR", os.path.join("output", "creative"))
    path = os.path.join(out_dir, f"{label}_{date_str}.jpg")
    grid = is_grid_tile(label)
    recent = visual_gate.recent_layouts() if grid else []
    order = [l for l in LAYOUTS if l not in recent[-2:]] + [l for l in LAYOUTS if l in recent[-2:]]
    seed = day * 3 + idx
    from content_generator.creative import static_gate as _sg
    try:  # nightly 9 Dec: each heuristic pass must also clear the 8.0 vision gate
        vision_tries = max(1, int(os.getenv("HERO_FALLBACK_VISION_TRIES", "3")))
    except ValueError:
        vision_tries = 3
    for i in range(len(order) * 2):
        meta = render(sku, headline, width=width, height=height, layout=order[(seed + i) % len(order)],
                      palette_idx=seed + i, cta=cta, seed=seed + i, out_path=path, swipe=swipe)
        reasons, _ = visual_gate.heuristic_checks(_Image.open(path), meta, recent)
        if reasons:
            continue
        if _sg.enabled():
            if vision_tries <= 0 or visual_gate.vision_outage():
                break
            vision_tries -= 1
            verdict = visual_gate.evaluate(dict(meta, path=path), recent)
            if not verdict.get("passed"):
                continue
            _sg.record_pass(path, verdict)
        if grid:
            visual_gate.remember_layout(meta["layout"], label)
        try:
            from content_generator.creative.jar_provenance import record_jar_provenance
            entry = record_jar_provenance(path, jar_asset_id=pc.official_jar_asset(sku),
                                          render_source="approved_photo", on_image_text=meta["hook"],
                                          expected_product=sku)
            if not entry.get("asset_real_jar_verified"):
                os.remove(path)
                return None
        except Exception:
            pass
        return path
    _sg.clear(path)
    try:
        os.remove(path)
    except OSError:
        pass
    return None


def _wrap_whole(draw, text, font, max_w) -> list[str]:
    words, lines, cur = _words(text), [], ""
    for wd in words:
        t = (cur + " " + wd).strip()
        if draw.textlength(t, font=font) <= max_w or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = wd
    if cur:
        lines.append(cur)
    return lines


def fit_no_cut(draw, text: str, font_fn, *, start: int, min_size: int, max_w: float, max_lines: int,
               max_h: float | None = None, line_h: float = 1.12, sku: str | None = None,
               allow_drop: bool = False):
    """(font, lines, text) where ``lines`` hold every word of ``text``.

    Never cuts a sentence mid-way: it shrinks the type, then rewrites the
    line shorter (a whole clause or a true jar hook of seven words or fewer).
    ``allow_drop`` returns no lines (for optional subtext) instead of a rewrite.
    """
    cands = [str(text or "").strip()]
    short = short_hook(text, sku)
    if allow_drop:
        from content_generator.core.onscreen_text import strip_links
        t = strip_links(text)
        clauses = [c.strip(" ,;:\u2014-") for c in re.split(r"(?<=[.!?])\s+", t) if c.strip()]
        cands += clauses[:1]
    elif short not in cands:
        cands.append(short)
    if not allow_drop:
        bank = HOOK_BANK.get(sku or "", _GENERIC_HOOK)
        cands += [b for b in bank if b not in cands]
    cands = [c for c in cands if c]
    size = start
    while size >= min_size:  # biggest type first; at each size the fullest line that fits whole
        f = font_fn(size)
        for cand in cands:
            lines = _wrap_whole(draw, cand, f, max_w)
            ok = len(lines) <= max_lines and all(draw.textlength(ln, font=f) <= max_w for ln in lines)
            if ok and (max_h is None or len(lines) * size * line_h <= max_h):
                return f, lines, cand
        size -= 2
    return font_fn(min_size), [], ""


def whole_sentence(text, limit: int = 140) -> str:
    """The first whole sentence within ``limit`` characters, or "" (never a cut)."""
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(t) <= limit:
        return t
    first = re.split(r"(?<=[.!?])\s+", t)[0]
    return first if len(first) <= limit else ""
