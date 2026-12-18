"""
Cinematic vertical frame for Instagram Stories and Reel Videos — grounded, safe-zone compliant, real jar.

Solves the unpolished floating-jar look:
1. Physical Tabletop Grounding: Upper espresso studio wall + grounded dark Italian wood/slate
   countertop at the bottom 36% with horizon edge sheen and realistic physics contact shadows.
2. Instagram Safe Zones: Keeps all on-screen copy strictly within safe zones (top >= 260px,
   bottom <= 1660px) so Instagram header and reply bar never collide with copy.
3. Distinct chrome: Shorts, Reels, and Stories each get their own badge and CTA.
   Claims follow the jar — Ultra Blend is 80/20, pure jars may say zero chicory,
   and an unknown jar stays on the slogan. No fake poll or sticker is drawn.
4. Provenance Preserved: Authentic jar provenance tracked for every rendered asset.
"""
from __future__ import annotations
import logging
import os

logger = logging.getLogger(__name__)

_OUT_DIR = os.getenv("CREATIVE_OUTPUT_DIR", os.path.join("output", "creative"))
_GOLD  = (200, 150, 46)
_CREAM = (248, 242, 226)
_PURE_JARS = ("bold", "purista", "purica", "prima", "premium agglomerate")


def _product_class(product) -> str:
    """ultra, pure, or unknown. Unknown must stay claim-neutral.

    Gourmet Duo and Gourmet Duo Mini are pure coffee. A label that names
    one of those duos together with Ultra Blend stays neutral so neither
    jar inherits the other's chicory line.
    """
    key = " ".join(str(product or "").strip().lower().replace("_", " ").replace("-", " ").split())
    duo = "gourmet duo" in key
    ultra = "ultra" in key
    if duo and ultra:
        return "unknown"
    if duo:
        return "pure"
    if ultra:
        return "ultra"
    if any(name in key for name in _PURE_JARS):
        return "pure"
    return "unknown"


def onscreen_chrome(format_type: str, product=None) -> tuple[str, str]:
    """Badge and CTA that match the format and the jar in the frame.

    Shorts stay short enough that the PART counter on the right does not
    collide with a centered badge. Zero-chicory copy is reserved for jars
    that are actually pure coffee.
    """
    kind = _product_class(product)
    fmt = str(format_type or "reel").strip().lower()
    if fmt == "short":
        # Nightly 9 Dec: no YouTube Shorts platform badge on the frame (the judge
        # scored it as repurposed metadata). The jar and a 4-word hook carry it.
        badge = ""
        if kind == "ultra":
            cta = "ULTRA BLEND  •  80% ARABICA  20% CHICORY"
        elif kind == "pure":
            cta = "PURE COFFEE  •  ZERO CHICORY"
        else:
            cta = "INDIA'S CLEANEST INSTANT COFFEE"
    elif fmt == "story":
        if kind == "ultra":
            badge, cta = "STORY  •  ULTRA BLEND", "80% ARABICA  •  20% CHICORY"
        elif kind == "pure":
            badge, cta = "STORY  •  ONE INGREDIENT", "PURE COFFEE  •  TAP THE LINK"
        else:
            badge, cta = "STORY  •  READ THE LABEL", "INDIA'S CLEANEST INSTANT COFFEE"
    else:
        if kind == "ultra":
            badge, cta = "REEL  •  ULTRA BLEND", "80% ARABICA  •  20% CHICORY"
        elif kind == "pure":
            badge, cta = "REEL  •  PURITY BEANS", "PURE COFFEE  •  SAVE THIS"
        else:
            badge, cta = "REEL  •  PURITY BEANS", "SAVE THIS  •  LINK IN BIO"
    return badge, cta


def _knockout_white(img):
    """
    Return RGBA jar with the white background made transparent (corner flood-fill).
    """
    from content_generator.creative.real_jar_composer import knockout_white
    return knockout_white(img)


def _gradient_bg(width, height, exposure_boost=False, is_tall=False, seed=0):
    """
    Cinematic grounded studio backdrop:
    - If is_tall (9:16): deep espresso studio wall blends into a walnut-toned
      surface through a broad, seamless gradient with no hard horizontal seam.
    - Otherwise: deep espresso studio wall gradient.
    """
    from PIL import Image, ImageDraw
    bg = Image.new("RGB", (width, height))
    draw = ImageDraw.Draw(bg)

    if exposure_boost:
        wall_top = (38, 22, 16)
        wall_mid = (142, 86, 44)
        table_edge = (88, 54, 30)
        table_bot = (36, 22, 14)
    else:
        wall_top = (28, 16, 12)
        wall_mid = (124, 76, 38)
        table_edge = (76, 46, 26)
        table_bot = (32, 18, 12)

    if is_tall:
        # Seamless studio-to-surface transition. The previous hard 64% split
        # and gold double-line read as a visible horizontal seam behind the jar.
        # Crossfade the wall and tabletop palettes over a broad vertical band.
        blend_start = 0.52
        blend_end = 0.84
        for y in range(height):
            pos = y / max(1, height - 1)
            wall_t = min(1.0, pos / 0.68)
            table_t = max(0.0, min(1.0, (pos - blend_start) / (1.0 - blend_start)))
            wall = tuple(wall_top[i] + (wall_mid[i] - wall_top[i]) * wall_t for i in range(3))
            table = tuple(table_edge[i] + (table_bot[i] - table_edge[i]) * table_t for i in range(3))
            blend = max(0.0, min(1.0, (pos - blend_start) / (blend_end - blend_start)))
            blend = blend * blend * (3.0 - 2.0 * blend)
            color = tuple(int(wall[i] * (1.0 - blend) + table[i] * blend) for i in range(3))
            draw.line([(0, y), (width, y)], fill=color)
    else:
        for y in range(height):
            f = y / height
            if f < 0.5:
                t = f / 0.5
                c = tuple(int(wall_top[i] + (wall_mid[i] - wall_top[i]) * t) for i in range(3))
            else:
                t = (f - 0.5) / 0.5
                c = tuple(int(wall_mid[i] + (table_bot[i] - wall_mid[i]) * t) for i in range(3))
            draw.line([(0, y), (width, y)], fill=c)

    return bg


def _add_studio_bokeh(canvas, width, height, seed=0):
    """Adds soft out-of-focus golden coffee-steam bokeh lights for luxurious photographic depth."""
    from PIL import Image, ImageDraw, ImageFilter
    import random
    rng = random.Random(seed)
    bokeh_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    bdraw = ImageDraw.Draw(bokeh_layer)
    for _ in range(16):
        bx = rng.randint(50, width - 50)
        by = rng.randint(220, int(height * 0.58))
        br = rng.randint(24, 75)
        b_alpha = rng.randint(18, 52)
        gold_shade = rng.choice([
            (255, 205, 90, b_alpha),
            (240, 175, 70, b_alpha),
            (215, 140, 50, b_alpha),
            (255, 230, 160, b_alpha),
        ])
        bdraw.ellipse([(bx - br, by - br), (bx + br, by + br)], fill=gold_shade)
    bokeh_layer = bokeh_layer.filter(ImageFilter.GaussianBlur(22))
    return Image.alpha_composite(canvas.convert("RGBA"), bokeh_layer).convert("RGB")


def _radial_glow(canvas, cx, cy, size, color=(165, 110, 48)):
    from PIL import Image, ImageDraw, ImageFilter
    mask = Image.new("L", (size, size), 0)
    d = ImageDraw.Draw(mask)
    for r in range(size // 2, 0, -3):
        a = int(240 * (1 - r / (size // 2)) ** 1.7)
        d.ellipse([(size // 2 - r, size // 2 - r), (size // 2 + r, size // 2 + r)], fill=a)
    mask = mask.filter(ImageFilter.GaussianBlur(36))
    glow = Image.new("RGB", (size, size), color)
    canvas.paste(glow, (cx - size // 2, cy - size // 2), mask=mask)


def _font(size, bold=True, kind="sans"):
    from PIL import ImageFont
    if kind == "serif":
        cands = [
            "brand_assets/fonts/IBMPlexSerif-Bold.ttf" if bold else "brand_assets/fonts/IBMPlexSerif-Regular.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
            "georgiab.ttf" if bold else "georgia.ttf",
        ]
    else:
        cands = (["arialbd.ttf", "segoeuib.ttf", "georgiab.ttf"] if bold
                 else ["segoeui.ttf", "arial.ttf"])
    ext = []
    for c in cands:
        ext.append(c)
        if os.name == "nt":
            ext.append(os.path.join("C:\\Windows\\Fonts", c))
        else:
            if kind == "serif":
                ext += [
                    "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf",
                    "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
                ]
            else:
                ext += [os.path.join("/usr/share/fonts/truetype/dejavu",
                                     "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf")]
    for c in ext:
        try:
            return ImageFont.truetype(c, size)
        except Exception:
            continue
    from PIL import ImageFont as IF
    try:
        return IF.load_default(size=size)
    except Exception:
        return IF.load_default()


def _wrap(draw, text, font, max_w):
    try:
        from content_generator.creative.real_jar_composer import _sanitize_text
        text = _sanitize_text(text)
    except Exception:
        text = str(text or "").strip()
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = f"{cur} {w}".strip()
        if draw.textlength(t, font=font) <= max_w:
            cur = t
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines[:3]


def _target_jar_height(height: int, available_jar_h: int) -> int:
    """Keep the real product jar at >=52% of a vertical frame when safe space permits."""
    return min(int(height * 0.52), max(300, int(available_jar_h)) - 20)


def compose_cinematic_frame(headline, sub="", day=0, idx=0, product=None,
                            width=1080, height=1920, label="cine_frame",
                            format_type="reel", scene_idx=0, total_scenes=0,
                            badge="", cta_text=None, on_date=None, exposure_boost=False):
    """
    Real jar (white knocked out) on a grounded cinematic backdrop + safe-zone copy.
    Supports distinct visual styles for YouTube Shorts ('short'), Instagram Reels ('reel'),
    and Instagram Stories ('story').
    """
    from content_generator.core.onscreen_text import strip_links
    # On-screen copy never shows a URL; tracking links live in captions/descriptions.
    headline, sub, badge = strip_links(headline), strip_links(sub), strip_links(badge)
    if cta_text:
        cta_text = strip_links(cta_text) or None
    if format_type == "story" and not total_scenes:
        # DCG-26: the Story still is a thumb-stop hero card (big jar, short hook).
        from content_generator.creative.hero_cards import render_fallback as _hero
        _day = on_date.isoformat() if hasattr(on_date, "isoformat") else (str(on_date)[:10] if on_date else None)
        _p = _hero(headline, day=day, idx=idx, width=width, height=height, product=product, label=label,
                   cta=cta_text or "FOLLOW @PUREPANTRYPROVISIONS", date_str=_day)
        if _p:
            return _p
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return None
    from content_generator.creative.real_jar_composer import pick_jar_photo, _has_white_background, _all_jar_photos

    # For knockout compositing, we strictly prefer authentic high-resolution 100g studio
    # hero shots on solid white sweep (clean knockout without flash glare/tearing).
    everything = _all_jar_photos()
    studio_100g = [p for p in everything if _has_white_background(p) and "_100g_front.png" in p.lower()]
    studio_fronts = studio_100g or [p for p in everything if _has_white_background(p) and "_front.png" in p.lower()]
    if not studio_fronts:
        studio_fronts = [p for p in everything if _has_white_background(p)]

    if studio_fronts:
        if product:
            matched = [p for p in studio_fronts if f"_{product.lower().replace(' ', '_')}_" in p.lower()]
            jar_path = (matched or studio_fronts)[(day * 3 + idx) % len(matched or studio_fronts)]
        else:
            # Advance across distinct product variants across beats (idx) and days (day)
            # studio_100g has 4 distinct products: ultra_blend, bold, purista, purica
            # Cycling by (day + idx) guarantees no consecutive beat repeats the same variant!
            jar_path = studio_fronts[(day + idx) % len(studio_fronts)]
    else:
        jar_path = pick_jar_photo(day, idx, product, overlay_safe=True, prefer_front=True)

    if not jar_path:
        return None

    dirs = {}
    try:
        from content_generator.analytics.creative_post_audit import get_visual_adaptation_directives
        lower_label = str(label or "").lower()
        target_platform = "youtube" if ("youtube" in lower_label or "yt_" in lower_label or "short" in lower_label or format_type == "short") else "instagram"
        dirs = get_visual_adaptation_directives(platform=target_platform)
    except Exception:
        dirs = {}

    boost_exposure = bool(exposure_boost or dirs.get("boost_exposure", False))
    is_tall = height > width * 1.4

    canvas = _gradient_bg(width, height, exposure_boost=boost_exposure, is_tall=is_tall, seed=day + idx)
    if is_tall:
        canvas = _add_studio_bokeh(canvas, width, height, seed=day + idx + (scene_idx * 7))
    draw = ImageDraw.Draw(canvas)
    margin = int(width * 0.08)
    max_w = width - 2 * margin

    resample_filter = getattr(Image, "Resampling", Image).LANCZOS

    if is_tall:
        # Pre-measure text layout FIRST to eliminate any possibility of copy colliding with jar
        # Distinct typography for YouTube Shorts vs Instagram Reels/Stories
        if format_type == "short":
            hf_size = max(46, min(62, width // 16))
            headline_color = (255, 230, 0)  # YouTube high-visibility Canary Yellow
            sub_color = (255, 255, 255)       # Crisp White
        elif format_type == "story":
            hf_size = max(46, min(60, width // 17))
            headline_color = (255, 252, 245)  # Pure luminous white
            sub_color = (255, 225, 120)       # Warm radiant gold
        else:
            hf_size = max(44, min(58, width // 18))
            headline_color = (255, 252, 245)
            sub_color = (255, 222, 115)

        # For stories and reels, use dignified editorial serif with natural title casing
        if format_type in ("story", "reel"):
            hf = _font(hf_size, bold=True, kind="serif")
            clean_head = headline.strip()
            if clean_head.isupper() and len(clean_head.split()) > 1:
                clean_head = clean_head.title()
            h_lines = _wrap(draw, clean_head, hf, max_w)[:2]
            sf_size = max(26, min(32, width // 34))
            sf = _font(sf_size, bold=False, kind="serif")
            clean_sub = sub.strip()
            s_lines = _wrap(draw, clean_sub, sf, max_w)[:3] if clean_sub else []
        else:
            hf = _font(hf_size, bold=True, kind="sans")
            if format_type == "short":
                from content_generator.creative.hero_cards import yt_hook
                headline = yt_hook(headline, seed=day)
            h_lines = _wrap(draw, headline.upper(), hf, max_w)[:2]
            sf_size = max(26, min(32, width // 34))
            sf = _font(sf_size, bold=True, kind="sans")
            s_lines = _wrap(draw, sub, sf, max_w)[:3] if sub else []

        text_cursor = 345
        text_cursor += len(h_lines) * int(hf.size * 1.15)
        if s_lines:
            text_cursor += 10 + len(s_lines) * int(sf.size * 1.25)
        text_bottom = text_cursor

        # Jar bounds: baseline sits right above bottom CTA pill (1568px), top stays safely below copy
        jar_bottom = int(height * 0.80)  # 1536px
        min_jar_top = text_bottom + 45   # Guaranteed breathing room between text and jar cap
        available_jar_h = max(300, jar_bottom - min_jar_top)
        # Shorts: the jar is the hero (larger), the hook is 4 words or fewer.
        # Nightly 13 Dec: Story stills also carry a hero jar (about half the frame or more).
        target_h = _target_jar_height(height, available_jar_h)

        # Knock out studio jar with high-res LANCZOS resampling
        try:
            jar = _knockout_white(Image.open(jar_path))
            ratio = target_h / jar.height
            jar = jar.resize((int(jar.width * ratio), target_h), resample=resample_filter)
            if jar.width > int(width * 0.78):
                r = int(width * 0.78) / jar.width
                jar = jar.resize((int(jar.width * r), int(jar.height * r)), resample=resample_filter)

            jx = (width - jar.width) // 2
            jy = jar_bottom - jar.height
            if jy < min_jar_top:
                jy = min_jar_top

            # Warm multi-layered radial spotlight key-light centered behind jar body
            glow_color = (205, 145, 65) if boost_exposure else (170, 115, 50)
            glow_y = int(jy + jar.height * 0.45)
            _radial_glow(canvas, width // 2, glow_y, int(width * 1.05), color=glow_color)

            # Polished tabletop surface reflection of jar base (luxury studio shoot feel)
            try:
                base_h = int(jar.height * 0.22)
                jar_base = jar.crop((0, jar.height - base_h, jar.width, jar.height))
                jar_refl = jar_base.transpose(Image.FLIP_TOP_BOTTOM)
                refl_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
                refl_layer.paste(jar_refl, (jx, jy + jar.height - 2), jar_refl)
                r_ch, g_ch, b_ch, a_ch = refl_layer.split()
                a_ch = a_ch.point(lambda p: int(p * 0.20))
                refl_layer.putalpha(a_ch)
                refl_layer = refl_layer.filter(ImageFilter.GaussianBlur(6))
                canvas = Image.alpha_composite(canvas.convert("RGBA"), refl_layer).convert("RGB")
            except Exception as re:
                logger.debug("[cine] Table reflection skipped: %s", re)

            # Ground Contact Shadow + Ambient Occlusion (two-stage physics grounding)
            try:
                from PIL import ImageFilter
                # Stage 1: Soft diffuse ambient cast shadow
                diffuse_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
                ddraw = ImageDraw.Draw(diffuse_layer)
                s_w = int(jar.width * 1.30)
                s_h = int(jar.height * 0.10)
                s_x = jx + (jar.width - s_w) // 2
                s_y = jy + jar.height - int(s_h * 0.40)
                ddraw.ellipse([(s_x, s_y), (s_x + s_w, s_y + s_h)], fill=(8, 5, 3, 185))
                diffuse_layer = diffuse_layer.filter(ImageFilter.GaussianBlur(20))
                canvas = Image.alpha_composite(canvas.convert("RGBA"), diffuse_layer).convert("RGB")

                # Stage 2: Sharp physical contact occlusion line directly under jar rim
                contact_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
                cdraw = ImageDraw.Draw(contact_layer)
                c_w = int(jar.width * 0.96)
                c_h = max(6, int(jar.height * 0.025))
                c_x = jx + (jar.width - c_w) // 2
                c_y = jy + jar.height - int(c_h * 0.50)
                cdraw.ellipse([(c_x, c_y), (c_x + c_w, c_y + c_h)], fill=(2, 1, 1, 125))
                contact_layer = contact_layer.filter(ImageFilter.GaussianBlur(6))
                canvas = Image.alpha_composite(canvas.convert("RGBA"), contact_layer).convert("RGB")
            except Exception as se:
                logger.debug("[cine] Shadow compositing skipped: %s", se)

            canvas.paste(jar, (jx, jy), jar)
        except Exception as e:
            logger.warning("[cine] jar paste failed: %s", e)
            return None

        # Re-initialize draw on composite canvas for crisp copy
        draw = ImageDraw.Draw(canvas)

        # 1. Distinct Platform Eyebrow Badge (y >= 260px)
        chrome_badge, chrome_cta = onscreen_chrome(format_type, product)
        category_text = badge or chrome_badge

        if category_text:
            cf = _font(22, bold=True)
            cat_w = draw.textlength(category_text, font=cf)
            cat_pill_w = int(cat_w + 36)
            cat_pill_x = (width - cat_pill_w) // 2
            badge_border = (220, 50, 40) if format_type == "short" else _GOLD
            draw.rounded_rectangle(
                [(cat_pill_x, 275), (cat_pill_x + cat_pill_w, 312)],
                radius=12,
                fill=(20, 14, 8),
                outline=badge_border,
                width=1,
            )
            badge_text_color = (255, 220, 100) if format_type == "short" else _GOLD
            draw.text((width // 2, 293), category_text, font=cf, fill=badge_text_color, anchor="mm")

        # Nightly 9 Dec: no PART x OF y counter on Shorts frames.

        # 2. Headline in Safe Zone
        y = 345
        for line in h_lines:
            draw.text((width // 2 + 3, y + 3), line, font=hf, fill=(0, 0, 0), anchor="ma")
            draw.text((width // 2, y), line, font=hf, fill=headline_color, anchor="ma")
            y += int(hf.size * 1.15)

        # 3. Sub-headline
        if s_lines:
            y += 8
            for line in s_lines:
                draw.text((width // 2 + 1, y + 1), line, font=sf, fill=(0, 0, 0), anchor="ma")
                draw.text((width // 2, y), line, font=sf, fill=sub_color, anchor="ma")
                y += int(sf.size * 1.25)

        # 4. Platform-Distinct Call-to-Action / Conversion Pill
        # For Reels: Beat 0 (hook) has NO bottom pill clutter so the hook breathes!
        show_cta = True
        if format_type == "reel" and idx == 0 and total_scenes > 1:
            show_cta = False  # Let hook have maximum breathing room

        if show_cta:
            ff = _font(max(25, width // 36), bold=True)
            resolved_cta = cta_text or chrome_cta

            cta_w = draw.textlength(resolved_cta, font=ff)
            cta_pill_w = int(cta_w + 46)
            cta_pill_x = (width - cta_pill_w) // 2
            pill_outline = (255, 65, 45) if format_type == "short" else (255, 215, 80)
            draw.rounded_rectangle(
                [(cta_pill_x, 1566), (cta_pill_x + cta_pill_w, 1614)],
                radius=16,
                fill=(22, 14, 9, 245),
                outline=pill_outline,
                width=2,
            )
            cta_fill = (255, 255, 255) if format_type == "short" else (255, 250, 238)
            draw.text((width // 2, 1590), resolved_cta, font=ff, fill=cta_fill, anchor="mm")

    else:
        # Standard 1:1 or non-tall format
        # Warm radial glow behind the jar
        glow_color = (130, 90, 36) if boost_exposure else (65, 42, 18)
        glow_y = int(height * 0.64)
        _radial_glow(canvas, width // 2, glow_y, int(width * 0.90), color=glow_color)

        try:
            jar = _knockout_white(Image.open(jar_path))
            target_h = int(height * 0.46)
            ratio = target_h / jar.height
            jar = jar.resize((int(jar.width * ratio), target_h), resample=resample_filter)
            if jar.width > int(width * 0.78):
                r = int(width * 0.78) / jar.width
                jar = jar.resize((int(jar.width * r), int(jar.height * r)), resample=resample_filter)

            jx = (width - jar.width) // 2
            jy = int(height * 0.50)
            canvas.paste(jar, (jx, jy), jar)
        except Exception as e:
            logger.warning("[cine] jar paste failed: %s", e)
            return None

        draw = ImageDraw.Draw(canvas)
        hf = _font(max(52, width // 11), bold=True)
        y = int(height * 0.08)
        lines = _wrap(draw, headline.upper(), hf, max_w)
        for line in lines:
            draw.text((width // 2 + 3, y + 3), line, font=hf, fill=(0, 0, 0), anchor="ma")
            draw.text((width // 2, y), line, font=hf, fill=_CREAM, anchor="ma")
            y += int(hf.size * 1.12)

        if sub:
            sf = _font(max(30, width // 26), bold=False)
            y += int(height * 0.01)
            for line in _wrap(draw, sub, sf, max_w):
                draw.text((width // 2, y), line, font=sf, fill=_GOLD, anchor="ma")
                y += int(sf.size * 1.3)

        ff = _font(max(24, width // 40), bold=True)
        draw.text((width // 2, int(height * 0.43)),
                  "PURITY BEANS  |  p3online.in", font=ff, fill=_GOLD, anchor="mm")

    from content_generator.core.ist_dates import today_ist
    if on_date is None:
        date_str = today_ist().isoformat()
    elif hasattr(on_date, "isoformat"):
        date_str = on_date.isoformat()
    else:
        date_str = str(on_date)[:10]
    os.makedirs(_OUT_DIR, exist_ok=True)
    out = os.path.join(_OUT_DIR, f"{label}_{date_str}.jpg")
    canvas.save(out, "JPEG", quality=90)

    try:
        from content_generator.creative.jar_provenance import record_jar_provenance
        record_jar_provenance(out, jar_asset_id=jar_path, render_source="cinematic_real_jar")
    except Exception as pe:
        logger.debug("[cinematic_frame] Provenance recording skipped: %s", pe)

    return out
