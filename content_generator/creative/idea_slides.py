"""Bold idea cards for the middle slides of a carousel (DCG-27).

Why (follow-up to #218, 8 Dec 2026): the middle carousel slide was still the
legacy "document" card -- a chapter pill, a boxed paragraph, a "WHAT THIS MEANS"
box and a tiny "QUICK LABEL CHECKLIST". It read like a document on a phone and
looked the same for every jar.

A middle slide is now one idea on the SKU's bold palette:
  * one big Anton headline, 8 words or fewer, never cut mid-sentence
  * at most two short supporting lines, each a whole sentence, readable on a phone
  * a small official jar of the day's SKU (only when the text is about that jar)
  * lots of space, a small slide counter and the bare-domain footer
Anything that does not fit is split onto another slide (up to Instagram's limit)
or moved to the caption by the caller. Every drawn string goes through the
render_claims guard and the DCG-25 URL strip.
"""
from __future__ import annotations

import os
import re

from PIL import Image, ImageDraw

from content_generator.creative import hero_cards as hc
from content_generator.creative import premium_cards as pc
from content_generator.creative import render_claims as rc

LAYOUTS = ("idea_left", "idea_right", "idea_type")
MAX_HEADLINE_WORDS = 8
MAX_SUPPORT_LINES = 2
MAX_WRAP_PER_LINE = 3        # one supporting sentence may wrap onto up to 3 visual lines
MAX_SUPPORT_WORDS = 12       # one supporting line is one short whole sentence
MIN_SUPPORT_PX = 0.044        # share of width: ~47px on 1080, ~17px on a phone
FOOTER = hc.FOOTER

_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[\"'(\[]?[A-Z0-9])")
_EMOJI = re.compile(r"[\U0001F000-\U0001FFFF\u2600-\u27BF#]+")


def _positive_distrust(text: str) -> str:
    """DCG-28: "You cannot trust an Indian jar" -> "Read the label, then trust the jar"."""
    try:
        from content_generator.core.product_truth import rewrite_blanket_distrust
        return rewrite_blanket_distrust(text)
    except Exception:
        return text


def _clean(text) -> str:
    from content_generator.core.onscreen_text import strip_links
    t = strip_links(str(text or ""))
    t = _EMOJI.sub("", t)
    t = _positive_distrust(t)
    return re.sub(r"\s+", " ", t).strip()


def sentences(text) -> list[str]:
    t = _clean(text)
    return [s.strip() for s in _SENT_SPLIT.split(t) if s.strip()]


def _banned(text: str) -> bool:
    try:
        from content_generator.core.brand_validator import banned_claim_hits
        return bool(banned_claim_hits(text))
    except Exception:
        return False


def headline_for(heading, sku: str | None = None) -> str:
    """The slide heading if it is 8 words or fewer; otherwise a whole shorter phrase."""
    t = _clean(heading)
    if t and len(hc._words(t)) <= MAX_HEADLINE_WORDS:
        return t
    # Whole sentences / dash clauses; never a bare "MYTH 1" left by a colon split.
    for part in re.split(r"(?<=[.!?\u2014])\s+|\s+[\u2014-]\s+", t):
        part = part.strip(" ,;\u2014-")
        n = len(hc._words(part))
        if 3 <= n <= MAX_HEADLINE_WORDS:
            return part
    for part in re.split(r"(?<=[:;])\s+", t):
        part = part.strip(" ,;:")
        n = len(hc._words(part))
        if 3 <= n <= MAX_HEADLINE_WORDS:
            return part
    # A long clause: keep its opening words only if they end on a content word.
    words = hc._words(t)
    cut = words[:MAX_HEADLINE_WORDS]
    while cut and cut[-1].lower().strip(".,") in hc._TRAIL_STOP:
        cut.pop()
    return " ".join(cut) if len(cut) >= 3 else hc.short_hook(t, sku, max_words=MAX_HEADLINE_WORDS)


def support_candidates(body) -> list[str]:
    """Whole sentences of the body that are short enough for one supporting line."""
    out = []
    for s in sentences(body):
        if len(hc._words(s)) <= MAX_SUPPORT_WORDS and not _banned(s):
            out.append(s)
    return out


# ── planning: one idea per slide, nothing dropped silently ───────────────────
_CTA_ONLY = re.compile(r"^\s*(?:explore|shop|visit|order|discover)\b.*\bp3online\.in\b\.?\s*$", re.I)
IG_MAX_SLIDES = 10            # Instagram carousel limit
MAX_CONTINUATIONS_PER_SLIDE = 2
_RATIO = re.compile(r"\b(\d+)\s*(?:%|percent)\s*(coffee|arabica|robusta|chicory)\b", re.I)
_TRUE_BLEND = {("coffee", 80), ("arabica", 80), ("chicory", 20)}


def wrong_ratio(text: str) -> bool:
    """A blend ratio other than the label's 80% Arabica / 20% chicory never goes on a slide."""
    for num, what in _RATIO.findall(str(text or "")):
        n = int(num)
        if (what.lower(), n) in _TRUE_BLEND:
            continue
        if what.lower() in ("coffee", "arabica", "chicory") and n not in (0, 100):
            return True
    return False


def _norm_key(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(s or "").lower()).strip()


def split_heading(heading, sku=None) -> tuple[str, str]:
    """(kicker, headline). A short label before a colon ("MYTH 1: ...") becomes a small kicker."""
    t = _clean(heading)
    m = re.match(r"^([^:]{2,24}):\s+(.+)$", t)
    if m and len(hc._words(m.group(1))) <= 3 and len(hc._words(m.group(2))) >= 3:
        return m.group(1).strip(), headline_for(m.group(2), sku)
    return "", headline_for(t, sku)


def _guard_changes(text: str, sku: str | None) -> bool:
    """True when the on-image claim guard would rewrite this line into something else."""
    t = _clean(text)
    g = rc.guard(t, rc.sku_class(sku) if sku else None)
    return _norm_key(g) != _norm_key(t)


def units_for(body, sku: str | None = None) -> tuple[list[str], list[str]]:
    """(usable whole sentences, sentences moved to the caption because they are too long)."""
    usable, overflow = [], []
    for s in sentences(body):
        if wrong_ratio(s) or _banned(s):
            continue  # never drawn: fails a brand rule (the copy gates own the caption)
        if _guard_changes(s, sku):
            overflow.append(s)  # e.g. "pure" about another jar on an Ultra Blend deck
            continue
        if len(hc._words(s)) <= MAX_SUPPORT_WORDS:
            usable.append(s)
        else:
            overflow.append(s)
    return usable, overflow


def plan_middle(heading, body, sku=None) -> list[dict]:
    """Idea slides for one middle slide: the first carries the heading, then continuations."""
    kicker, head = split_heading(heading, sku)
    usable, overflow = units_for(body, sku)
    if _guard_changes(head, sku):
        overflow = usable + overflow
        return [{"heading": "", "kicker": "", "support": [], "continuation": False,
                 "overflow": [head] + overflow, "skip": True}]
    chunks = [usable[i:i + MAX_SUPPORT_LINES] for i in range(0, len(usable), MAX_SUPPORT_LINES)] or [[]]
    if len(chunks) > 1 + MAX_CONTINUATIONS_PER_SLIDE:
        for extra in chunks[1 + MAX_CONTINUATIONS_PER_SLIDE:]:
            overflow.extend(extra)
        chunks = chunks[:1 + MAX_CONTINUATIONS_PER_SLIDE]
    out = [{"heading": head, "kicker": kicker, "support": list(chunks[0]), "continuation": False}]
    for chunk in chunks[1:]:
        prev = out[-1]
        merged = list(prev["support"]) + list(chunk)
        if len(merged) <= MAX_SUPPORT_LINES:
            prev["support"] = merged  # fits back on the parent within 2 support lines
            continue
        derived = continuation_headline(chunk, sku, avoid=[x["heading"] for x in out] + [head])
        if derived is None:
            overflow.extend(chunk)  # no headline of its own and no room on the parent: caption
            continue
        new_head, rest = derived
        out.append({"heading": new_head, "kicker": "", "support": rest, "continuation": True})
    out[0]["overflow"] = overflow
    return out




def continuation_headline(chunk, sku=None, avoid=()) -> tuple[str, list[str]] | None:
    """A continuation's own short headline, taken from its first support line.

    Returns (headline, remaining support lines) or None when no whole phrase of the
    chunk works (then the caller merges or moves the chunk to the caption). The
    headline is never a cut fragment, a bare CTA, or one of the ``avoid`` headlines.
    """
    chunk = [c for c in chunk if c]
    if not chunk:
        return None
    avoid_keys = {_norm_key(a) for a in avoid if a}
    first, others = chunk[0], list(chunk[1:])
    cands: list[tuple[str, list[str]]] = []
    if 2 <= len(hc._words(first)) <= MAX_HEADLINE_WORDS:
        cands.append((first, others))
    for j, line in enumerate(others):
        if 2 <= len(hc._words(line)) <= MAX_HEADLINE_WORDS:
            cands.append((line, [first] + others[:j] + others[j + 1:]))
    for head, rest in cands:
        if _CTA_ONLY.search(head) or _norm_key(head) in avoid_keys:
            continue
        if _guard_changes(head, sku) or _banned(head) or wrong_ratio(head):
            continue
        return re.sub(r"[.]+$", "", head), rest[:MAX_SUPPORT_LINES]
    return None


# ── rendering ────────────────────────────────────────────────────────────────
def _fit_lines(d, text, font_fn, max_w, max_lines, start, min_size):
    size = start
    while size >= min_size:
        f = font_fn(size)
        lines = hc._wrap_whole(d, text, f, max_w)
        if len(lines) <= max_lines and all(d.textlength(ln, font=f) <= max_w for ln in lines):
            return f, lines
        size -= 2
    return None, []


def _stage(canvas, cx, cy, jar, pal):
    """A soft glow hugging the small jar: it lifts the jar off the background without a big disc."""
    from PIL import ImageFilter
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    rx, ry = jar.width * 0.85, jar.height * 0.62
    steps = 14
    for i in range(steps):
        t = i / (steps - 1)
        c = pc._lerp(pal["mid"], pal["glow"], 0.35 + 0.65 * t)
        d.ellipse((cx - rx * (1 - 0.6 * t), cy - ry * (1 - 0.6 * t),
                   cx + rx * (1 - 0.6 * t), cy + ry * (1 - 0.6 * t)), fill=c + (200,))
    canvas.alpha_composite(layer.filter(ImageFilter.GaussianBlur(max(8, jar.width // 6))))


def _accent_rule(canvas, x, y, w, h, col):
    ImageDraw.Draw(canvas).rounded_rectangle((x, y, x + w, y + h), radius=h // 2, fill=col)


def render_idea(sku: str, heading: str, support=(), *, kicker: str = "", width=1080, height=1080,
                layout=None, palette_idx=0, seed=0, counter: str = "", show_jar=True,
                out_path=None) -> dict:
    """One bold idea card. meta: text_boxes, headline_px, body_px, jar_box, drawn strings."""
    from content_generator.creative import onscreen_guard as og
    tok = rc.set_sku(sku)
    try:
        pals = hc.palettes(sku)
        pal = pals[palette_idx % len(pals)]
        layout = layout if layout in LAYOUTS else LAYOUTS[seed % len(LAYOUTS)]
        W, H = width, height
        m = int(W * 0.085)
        light = {"idea_left": (0.78, 0.30), "idea_right": (0.22, 0.30), "idea_type": (0.5, 0.40)}[layout]
        canvas, _ = pc.background(W, H, pal, seed=seed, light=light)
        d = ImageDraw.Draw(canvas)
        ink = pal["ink"]
        accent = pal["accent"]
        texts, drawn = [], []

        head = rc.guard(og.strip_urls(heading)).upper()
        kicker = rc.guard(og.strip_urls(kicker)).upper()
        support = [rc.guard(og.strip_urls(s)) for s in list(support)[:MAX_SUPPORT_LINES]]
        support = [s for s in support if s]

        # jar: small, official cutout of the day's SKU, bottom corner opposite the text
        jar = None
        if show_jar and layout != "idea_type" and sku in pc.CUTOUTS:
            try:
                jar = hc._jar(sku, H * 0.25, W * 0.26)
            except Exception:
                jar = None
        jar_h = jar.height if jar else 0
        footer_y = H - int(H * 0.045)

        stack = layout == "idea_type"   # centred type, no jar: a text-led breather between jar slides
        right = layout == "idea_right"
        base_y = footer_y - int(H * 0.045)
        gap = int(W * 0.04)
        full_x0, full_x1 = m, W - m
        # the stage disc is wider than the jar: keep text clear of the disc, not just the jar
        stage_w = int(jar.width * 1.7) if jar else 0
        jar_top = (base_y - int(jar_h * 1.12)) if jar else H
        if jar and not stack:
            if right:
                side_x0, side_x1 = m + (jar.width + stage_w) // 2 + gap, W - m
            else:
                side_x0, side_x1 = m, W - m - (jar.width + stage_w) // 2 - gap
        else:
            side_x0, side_x1 = full_x0, full_x1

        # Pass 1: size the headline across the full width (it sits above the jar).
        # Prefer a big two-line headline; allow three lines only when two would be small.
        hf = hlines = None
        size = int(W * 0.160)
        while size >= int(W * 0.105):
            f = hc.hook_font(size)
            ls = hc._wrap_whole(d, head, f, full_x1 - full_x0)
            if len(ls) <= 2 and all(d.textlength(x, font=f) <= full_x1 - full_x0 for x in ls):
                hf, hlines = f, ls
                break
            size -= 2
        if hf is None:
            hf, hlines = _fit_lines(d, head, hc.hook_font, full_x1 - full_x0, 3, int(W * 0.140), int(W * 0.070))
        if hf is None:
            hf = hc.hook_font(int(W * 0.070))
            hlines = hc._wrap_whole(d, head, hf, full_x1 - full_x0)[:4]
        hlh = int(hf.size * 1.02)

        kick_f = pc._font("sans", int(W * 0.030))
        kick_h = int(kick_f.size * 2.0) + int(H * 0.035) if kicker else 0
        rule_h = int(H * 0.009)
        rule_gap = int(H * 0.030)

        def fit_support(x0, x1):
            out = []
            for s_ in support:
                size = int(W * 0.052)
                ls = []
                while size >= int(W * MIN_SUPPORT_PX):
                    f = pc._font("sans", size)
                    ls = hc._wrap_whole(d, s_, f, x1 - x0)
                    if len(ls) <= MAX_WRAP_PER_LINE and all(d.textlength(x, font=f) <= x1 - x0 for x in ls):
                        break
                    size -= 2
                    ls = []
                if ls:
                    out.append((pc._font("sans", size), ls))
            return out

        top = int(H * 0.12)
        side_bottom = footer_y - int(H * 0.07)

        def block_for(sl):
            sup_gap = int(H * 0.028)
            sup_h = sum(int(f.size * 1.26) * len(ls) + sup_gap for f, ls in sl)
            return kick_h + hlh * len(hlines) + rule_gap + rule_h + (int(H * 0.030) + sup_h if sl else 0)

        # Candidates, best first: (1) everything full width above the jar's stage,
        # (2) top-aligned, support in the column beside the jar, (3) fewer support lines.
        cands = []
        n_keep = len(support)
        while True:
            keep = support[:n_keep]
            saved = support
            support = keep
            full_sl = fit_support(full_x0, full_x1)
            if len(full_sl) == len(keep):
                bh = block_for(full_sl)
                limit = (jar_top - int(H * 0.02)) if jar else side_bottom
                if top + bh <= limit:
                    y0 = top + max(0, int((limit - top - bh) * (0.5 if not jar else 0.55)))
                    cands.append((full_x0, full_x1, full_sl, y0, keep))
            if jar and not stack and (side_x0, side_x1) != (full_x0, full_x1):
                side_sl = fit_support(side_x0, side_x1)
                if len(side_sl) == len(keep):
                    bh = block_for(side_sl)
                    if top + bh <= side_bottom:
                        y0 = top + max(0, int((side_bottom - top - bh) * 0.30))
                        cands.append((side_x0, side_x1, side_sl, y0, keep))
            support = saved
            if cands or n_keep == 0:
                break
            n_keep -= 1
        if not cands:
            cands.append((full_x0, full_x1, [], top, []))
        sx0, sx1, sl_lines, y, kept = cands[0]
        dropped_support = [s_ for s_ in support if s_ not in kept]

        def put(text, yy, font, fill, x0, x1):
            if stack:
                hc._draw_text(canvas, (W / 2, yy), text, font, fill, anchor="ma")
                tw = d.textlength(text, font=font)
                return (W / 2 - tw / 2, yy, W / 2 + tw / 2, yy + font.size * 1.05)
            if right:
                hc._draw_text(canvas, (x1, yy), text, font, fill, anchor="ra")
                tw = d.textlength(text, font=font)
                return (x1 - tw, yy, x1, yy + font.size * 1.05)
            hc._draw_text(canvas, (x0, yy), text, font, fill)
            tw = d.textlength(text, font=font)
            return (x0, yy, x0 + tw, yy + font.size * 1.05)

        if kicker:
            kw = d.textlength(kicker, font=kick_f)
            pad = kick_f.size * 0.8
            bh = kick_f.size * 2.0
            if stack:
                bx0 = W / 2 - (kw + 2 * pad) / 2
            elif right:
                bx0 = full_x1 - kw - 2 * pad
            else:
                bx0 = full_x0
            d.rounded_rectangle((bx0, y, bx0 + kw + 2 * pad, y + bh), radius=bh / 2, outline=accent, width=3)
            d.text((bx0 + pad, y + bh / 2), kicker, font=kick_f, fill=accent, anchor="lm")
            texts.append((bx0, y, bx0 + kw + 2 * pad, y + bh))
            drawn.append(kicker)
            y += kick_h

        for ln in hlines:
            texts.append(put(ln, y, hf, ink, full_x0, full_x1))
            y += hlh
        drawn.append(head)

        y += rule_gap
        rw = int(W * 0.15)
        if stack:
            _accent_rule(canvas, W / 2 - rw / 2, y, rw, rule_h, accent)
        elif right:
            _accent_rule(canvas, full_x1 - rw, y, rw, rule_h, accent)
        else:
            _accent_rule(canvas, full_x0, y, rw, rule_h, accent)
        y += rule_h

        sup_col = accent if _is_readable(accent, pal) else ink
        sup_gap = int(H * 0.028)
        if sl_lines:
            y += int(H * 0.030)
            for f, ls in sl_lines:
                for ln in ls:
                    texts.append(put(ln, y, f, sup_col, sx0, sx1))
                    y += int(f.size * 1.26)
                drawn.append(" ".join(ls))
                y += sup_gap

        jb = None
        if jar:
            if right:
                cx = m + jar.width // 2
            elif stack:
                cx = W // 2
            else:
                cx = W - m - jar.width // 2
            _stage(canvas, cx, base_y - jar.height // 2, jar, pal)
            jb = pc.place_jar(canvas, jar, int(cx), base_y, pal, floor_y=footer_y - 6)

        # slide counter, small, top corner on the text side
        if counter:
            cf = pc._font("sans", int(W * 0.026))
            cy = int(H * 0.055)
            if layout == "idea_right":
                d.text((m, cy), counter, font=cf, fill=accent, anchor="lm")
            else:
                d.text((W - m, cy), counter, font=cf, fill=accent, anchor="rm")

        ff = pc._font("sans", max(18, W // 54))
        if layout == "idea_right":
            d.text((W - m, footer_y), FOOTER, font=ff, fill=accent, anchor="rm")
        elif stack:
            d.text((W / 2, footer_y), FOOTER, font=ff, fill=accent, anchor="mm")
        else:
            d.text((m, footer_y), FOOTER, font=ff, fill=accent, anchor="lm")

        out_path = out_path or os.path.join(pc._OUT, f"idea_{sku}_{layout}_{seed}.jpg")
        os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
        canvas.convert("RGB").save(out_path, quality=93)
        body_px = min((f.size for f, _ in sl_lines), default=0)
        return {"path": out_path, "layout": layout, "palette": palette_idx, "jar_box": jb,
                "text_boxes": texts, "headline_px": hf.size, "body_px": body_px or None, "sku": sku,
                "headline": head, "headline_words": len(hc._words(head)), "support": support,
                "support_lines": len(support), "drawn_text": " ".join(drawn), "idea_card": True,
                "jar_drawn": bool(jb), "dropped_support": dropped_support}
    finally:
        rc.reset_sku(tok)


def _is_readable(col, pal) -> bool:
    # accent supporting lines only when they clearly separate from the palette's mid tone
    lum = lambda c: 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]
    return abs(lum(col) - lum(pal["mid"])) > 70


def _overlap(a, b) -> bool:
    return not (a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1])


def choose_and_render(sku: str, heading: str, support=(), *, kicker: str = "", width=1080, height=1080,
                      seed: int = 0, counter: str = "", previous_layout: str | None = None,
                      out_path=None) -> dict | None:
    """Render one idea slide, trying layouts in a rotating order.

    Each try must clear the deterministic visual-gate heuristics plus the idea-slide
    checks, and must not repeat the previous slide's layout. If no layout keeps every
    supporting line, the last supporting line is dropped (the caller moves it on).
    None only when nothing passes.
    """
    from PIL import Image as _Image
    from content_generator.creative import visual_gate
    order = list(LAYOUTS[seed % len(LAYOUTS):]) + list(LAYOUTS[:seed % len(LAYOUTS)])
    order = [l for l in order if l != previous_layout] + [l for l in order if l == previous_layout]
    support = list(support)
    dropped_all: list[str] = []
    while True:
        meta = _try_layouts(sku, heading, support, kicker, width, height, seed, counter, previous_layout,
                            out_path, order)
        if meta is not None:
            meta["dropped_support"] = list(dropped_all)
            return meta
        if not support:
            try:
                os.remove(out_path)
            except (OSError, TypeError):
                pass
            return None
        dropped_all.insert(0, support.pop())


def _try_layouts(sku, heading, support, kicker, width, height, seed, counter, previous_layout, out_path, order):
    from PIL import Image as _Image
    from content_generator.creative import visual_gate
    import shutil
    best = None
    base, ext = os.path.splitext(out_path or os.path.join(pc._OUT, f"idea_{sku}.jpg"))
    for lay in order:
        tmp = f"{base}__{lay}{ext}"
        meta = render_idea(sku, heading, support, kicker=kicker, width=width, height=height,
                           layout=lay, palette_idx=seed, seed=seed, counter=counter,
                           show_jar=jar_allowed(sku, f"{kicker} {heading} {' '.join(support)}"),
                           out_path=tmp)
        meta["requires_jar"] = False
        reasons, _ = visual_gate.heuristic_checks(_Image.open(tmp), meta, ())
        ok = not reasons and not meta.get("dropped_support")
        if ok and lay != previous_layout:
            _promote(tmp, out_path or tmp, base)
            meta["path"] = out_path or tmp
            return meta
        if ok and best is None:
            best = (tmp, meta)
            continue
        try:
            os.remove(tmp)
        except OSError:
            pass
    if best:
        tmp, meta = best
        _promote(tmp, out_path or tmp, base)
        meta["path"] = out_path or tmp
        return meta
    return None


def _promote(tmp, final, base):
    import glob
    import shutil
    if os.path.abspath(tmp) != os.path.abspath(final):
        shutil.copyfile(tmp, final)
    for leftover in glob.glob(glob.escape(base) + "__idea_*"):
        try:
            os.remove(leftover)
        except OSError:
            pass


def jar_allowed(sku: str, drawn_text: str) -> bool:
    """Draw the day's jar only when the on-image text does not point at another jar (DCG-25)."""
    from content_generator.creative import onscreen_guard as og
    if sku not in pc.CUTOUTS:
        return False
    return not og.product_mismatch(drawn_text, sku, sku)


def plan_carousel(slides, sku: str | None = None, max_slides: int = IG_MAX_SLIDES) -> tuple[list[dict], list[str]]:
    """Render plan for a carousel: cover, bold idea middles (split when needed), CTA.

    Returns (planned slides, overflow sentences for the caption). Each planned slide:
    {kind: cover|idea|cta, heading, body, kicker, support, source_index}.
    """
    norm = []
    for i, s in enumerate(slides or []):
        if isinstance(s, str):
            norm.append({"heading": s, "body": "", "src": s})
        else:
            norm.append({"heading": str(s.get("heading") or s.get("title") or ""),
                         "body": str(s.get("body") or ""), "src": s})
    norm = [n for n in norm if n["heading"]]
    if len(norm) < 3:
        return [dict(n, kind="cover" if i == 0 else "cta") for i, n in enumerate(norm)], []
    cover, cta, middles = norm[0], norm[-1], norm[1:-1]
    plans = [plan_middle(m["heading"], m["body"], sku) for m in middles]
    budget = max_slides - 2
    # Trim continuations from the end until the deck fits Instagram's 10 slides.
    overflow = []
    live = lambda: sum(1 for p in plans for idea in p if not idea.get("skip"))
    while live() > budget:
        trimmed = False
        for p in reversed(plans):
            conts = [i for i, idea in enumerate(p) if idea.get("continuation")]
            if conts:
                extra = p.pop(conts[-1])
                overflow = list(extra["support"]) + overflow
                trimmed = True
                break
        if not trimmed:
            for p in reversed(plans):
                idx = [i for i, idea in enumerate(p) if not idea.get("skip")]
                if idx and live() > budget:
                    idea = p[idx[-1]]
                    idea["skip"] = True
                    overflow = [idea["heading"]] + list(idea["support"]) + overflow
                    trimmed = True
            if not trimmed:
                break
    out = [dict(cover, kind="cover")]
    for m, p in zip(middles, plans):
        for j, idea in enumerate(p):
            overflow.extend(idea.get("overflow", []))
            if idea.get("skip"):
                continue
            if idea.get("continuation") and idea["support"] and all(_CTA_ONLY.search(x) for x in idea["support"]):
                continue  # a repeated headline over a bare "explore the range" line adds nothing
            out.append({"kind": "idea", "heading": idea["heading"], "kicker": idea["kicker"],
                        "support": idea["support"], "body": m["body"], "src": m["src"],
                        "continuation": idea["continuation"]})
    out.append(dict(cta, kind="cta"))
    out, dropped = _dedupe_consecutive_headlines(out)
    return out, overflow + dropped


def _slide_headline_key(item: dict) -> str:
    return _norm_key(f"{item.get('kicker') or ''} {item.get('heading') or ''}")


def _dedupe_consecutive_headlines(out: list[dict]) -> tuple[list[dict], list[str]]:
    """DCG-28: no two consecutive slides may show the same headline.

    A repeated idea slide is merged back into the previous idea slide when both fit in
    2 support lines; otherwise it is removed and its copy goes to the caption. Cover and
    CTA slides are never removed here (they are rendered as given).
    """
    kept: list[dict] = []
    overflow: list[str] = []
    for item in out:
        key = _slide_headline_key(item)
        if kept and key and key == _slide_headline_key(kept[-1]):
            prev = kept[-1]
            copy = [item["heading"]] + list(item.get("support") or [])
            if item.get("kind") == "idea" and prev.get("kind") == "idea":
                merged = list(prev.get("support") or []) + list(item.get("support") or [])
                if len(merged) <= MAX_SUPPORT_LINES:
                    prev["support"] = merged
                    continue
                overflow.extend(copy)
                continue
            if item.get("kind") == "idea":
                overflow.extend(copy)
                continue
            if prev.get("kind") == "idea" and len(out) > 3:
                # The repeat is the cover/CTA: drop the idea slide before it instead.
                gone = kept.pop()
                overflow.extend([gone["heading"]] + list(gone.get("support") or []))
        kept.append(item)
    return kept, overflow


def append_overflow_to_caption(caption: str, overflow: list[str]) -> str:
    """Add slide sentences that did not fit on a slide to the caption, once, before the hashtags."""
    cap = str(caption or "")
    key = _norm_key(cap)
    add = []
    for s in overflow:
        k = _norm_key(s)
        if k and k not in key and not wrong_ratio(s) and not _banned(s):
            add.append(s.strip())
            key += " " + k
    if not add:
        return cap
    block = " ".join(add)
    m = re.search(r"(?:\s*#\w+)+\s*$", cap)
    if m:
        return cap[:m.start()].rstrip() + "\n\n" + block + "\n\n" + cap[m.start():].strip()
    return (cap.rstrip() + "\n\n" + block).strip()
