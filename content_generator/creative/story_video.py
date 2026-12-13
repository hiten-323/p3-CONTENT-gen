"""
Dynamic vertical Story Video generator for Instagram Stories.

Primary path: a rich layered 9–12s motion story (gradient, parallax bokeh,
true-colour jar cutout, kinetic text, royalty-free original bed) via
`story_motion.render_story_motion`. Falls back to a short Ken-Burns still
only when the motion path fails.
"""
from __future__ import annotations
import logging
import os

logger = logging.getLogger(__name__)

_OUT_DIR = os.getenv("CREATIVE_OUTPUT_DIR", os.path.join("output", "creative"))
_DEFAULT_STORY_DURATION = float(os.getenv("STORY_MOTION_SECONDS", "10"))


def _sku_from(text: str | None, day: int) -> str:
    t = (text or "").lower()
    for s in ("ultra blend", "ultra_blend", "purista", "purica", "bold"):
        if s.replace("_", " ") in t or s in t:
            return "ultra_blend" if "ultra" in s else s.replace(" ", "_")
    try:
        from content_generator.rotation import PRODUCTS, pick as pick_product
        return str(pick_product(PRODUCTS, day) or "bold")
    except Exception:
        return "bold"


def build_story_video(
    image_path: str = None,
    headline: str = "",
    day: int = 0,
    duration: float = _DEFAULT_STORY_DURATION,
    label: str = "story_video",
    frame_paths: list[str] = None,
    on_date=None,
    reference_text: str | None = None,
    sub: str = "",
    product: str | None = None,
) -> str | None:
    """Render a 9–12s vertical story video (1080x1920 MP4) with audio.

    Cinematic, then premium cards, each behind the 8.0 visual gate. A gate
    rejection returns None so the caller holds the story. Motion and Ken Burns
    run only when those gated renderers are off or raise. They are not a way
    around a failed gate. None means the caller may publish a still only after
    that still passes the same gate.
    """
    if os.getenv("ENABLE_STORY_VIDEO", "true").lower() != "true":
        logger.info("[story_video] disabled via ENABLE_STORY_VIDEO=false")
        return None

    try:
        from content_generator.creative.product_reel_templates import (
            materialize_template, select_product_reel,
        )
        selected = select_product_reel(text=reference_text if reference_text is not None else headline)
        if selected:
            logger.info("[story_video] checking founder product reel template %s", os.path.basename(selected["path"]))
            candidate = materialize_template(selected["path"], day, label, on_date=on_date, hook_text=headline)
            from content_generator.creative import visual_gate
            verdict = visual_gate.evaluate_video(candidate, None, visual_gate.recent_layouts())
            if verdict.get("passed"):
                logger.info("[story_video] reused template passed the 8.0 visual gate")
                return candidate
            reasons = [str(x) for x in (verdict.get("reasons") or [])]
            logger.warning("[story_video] reused template rejected: %s", reasons[:6])
            try:
                from content_generator.scheduler.daily import _remember_obstacle
                _remember_obstacle("ig_story", "; ".join(reasons), "visual_gate", gate="story_template_visual_gate")
            except Exception:
                pass
    except Exception as exc:
        logger.debug("[story_video] product reel lookup skipped: %s", exc)

    from content_generator.core.ist_dates import today_ist
    date_str = (on_date.isoformat() if hasattr(on_date, "isoformat")
                else str(on_date)[:10] if on_date else today_ist().isoformat())
    from content_generator.creative.approved_photos import _norm_sku
    sku = _norm_sku(product) or _norm_sku(_sku_from(reference_text or headline, day)) or "bold"
    # Nightly 9 Dec: never draw one product's jar (and price) under copy naming another.
    from content_generator.creative import onscreen_guard as _og
    _mismatch = _og.product_mismatch(f"{headline} {sub}", sku, _og.resolve_sku(product) or sku)
    if _mismatch:
        logger.error("[story_video] story held: jar %s does not match the copy: %s", sku, _mismatch)
        try:
            from content_generator.scheduler.daily import _remember_obstacle
            _remember_obstacle("ig_story", "story_product_mismatch: " + "; ".join(_mismatch),
                               "visual_gate", gate="story_product_mismatch")
        except Exception:
            pass
        return None

    gate_rejected = False
    if os.getenv("CINEMATIC_VIDEO", "1") != "0":
        try:
            from content_generator.creative import cinematic_motion
            out = os.path.join(_OUT_DIR, f"{label}_day{day}_{date_str}_cinematic.mp4")
            meta = cinematic_motion.render_cinematic_until_pass(
                sku, [{"on": headline, "sub": sub}], out,
                seconds=duration or _DEFAULT_STORY_DURATION, seed=day,
                format_type="story")
            if meta:
                return out
            gate_rejected = True
            logger.warning("[story_video] cinematic story held by visual gate; trying premium card story")
        except Exception as exc:
            logger.warning("[story_video] cinematic path failed: %s", exc)

    if os.getenv("PREMIUM_CARDS", "1") != "0":
        try:
            from content_generator.creative import premium_cards, visual_gate
            recent = visual_gate.recent_layouts()
            layouts = [layout for layout in premium_cards.LAYOUTS if layout != "split_left"]
            palette_count = max(1, len(premium_cards.PALETTES.get(sku, [])))
            try:
                max_attempts = max(1, min(6, int(os.getenv("STORY_VISUAL_REGEN_ATTEMPTS", "6"))))
            except ValueError:
                max_attempts = 6
            for attempt in range(max_attempts):
                layout = layouts[attempt % len(layouts)]
                palette_idx = (attempt // len(layouts)) % palette_count
                out = os.path.join(premium_cards._OUT, f"{label}_day{day}_{date_str}_premium.mp4")
                # Nightly 13 Dec: the premium Story tries are thumb-stop hero cards
                # (jar >= half the frame, headline <= 4 words), not the text-led
                # editorial layouts the vision judge scored as text posters.
                from content_generator.creative import hero_cards as _hc
                hero_layout = _hc.LAYOUTS[attempt % len(_hc.LAYOUTS)]
                meta = premium_cards.render_story_video(
                    sku, _hc.yt_hook(headline, sku, day), "", out, seed=day + attempt,
                    seconds=duration or _DEFAULT_STORY_DURATION,
                    layout=hero_layout, palette_idx=palette_idx,
                )
                layout = hero_layout
                verdict = visual_gate.evaluate_video(out, meta, recent)
                if verdict["passed"]:
                    visual_gate.remember_layout(layout, label)
                    return out
                gate_rejected = True
                reasons = verdict.get("reasons") or ["visual_gate_rejected"]
                detail = "; ".join(str(reason) for reason in reasons[:6])
                for frame in verdict.get("frames") or []:
                    vision = frame.get("vision") if isinstance(frame, dict) else None
                    if isinstance(vision, dict) and vision.get("errors"):
                        detail += "; providers=" + ",".join(str(x) for x in vision["errors"][:6])
                logger.warning("[visual-gate] story try=%d/%d layout=%s palette=%d rejected: %s",
                               attempt + 1, max_attempts, layout, palette_idx, detail[:500])
                try:
                    from content_generator.scheduler.daily import _remember_obstacle
                    _remember_obstacle("ig_story", detail, "visual_gate", gate="visual_gate_rejected")
                except Exception as lesson_error:
                    logger.warning("[lessons] story rejection lesson failed: %s", type(lesson_error).__name__)
                if visual_gate.vision_outage():
                    outage = "vision_outage:all_providers_down; " + detail
                    logger.error("[visual-gate] story retries stopped: %s", outage[:500])
                    try:
                        from content_generator.scheduler.daily import _remember_obstacle
                        _remember_obstacle("ig_story", outage, "visual_gate", gate="vision_provider_outage")
                    except Exception:
                        pass
                    break
            logger.error("[visual-gate] premium story held after %d attempts; not posting a failing story",
                         max_attempts)
            return None
        except Exception as exc:
            logger.warning("[story_video] premium story path failed: %s", exc)

    if gate_rejected:
        return None

    try:
        from content_generator.creative.story_motion import render_story_motion
        result = render_story_motion(
            sku=sku, headline=headline, sub=sub, day=day,
            label=f"{label}_day{day}_{date_str}", seconds=duration or _DEFAULT_STORY_DURATION,
        )
        if result and result.get("video") and not result.get("qa"):
            logger.info("[story_video] motion story -> %s (source jar %s)",
                        result["video"], result.get("source_jar"))
            return result["video"]
        if result and result.get("qa"):
            logger.warning("[story_video] motion QA failed: %s — falling back", result["qa"])
    except Exception as exc:
        logger.warning("[story_video] motion path failed: %s", exc)

    paths = frame_paths or ([image_path] if image_path and os.path.exists(image_path) else [])
    if not paths:
        return None
    return _ken_burns(paths, headline, day, duration or 6.0, label, on_date)


def _ken_burns(paths, headline, day, duration, label, on_date) -> str | None:
    try:
        from moviepy import ImageClip, AudioFileClip, concatenate_videoclips
    except Exception as e:
        logger.info("[story_video] moviepy unavailable (%s)", e)
        return None
    clip = audio = None
    try:
        if len(paths) == 1:
            clip = ImageClip(paths[0]).with_duration(duration)
            try:
                clip = clip.resized(lambda t: 1.0 + 0.04 * (t / max(0.1, duration)))
            except Exception:
                pass
        else:
            beat = duration / len(paths)
            clips = []
            for p in paths:
                c = ImageClip(p).with_duration(beat)
                try:
                    c = c.resized(lambda t, d=beat: 1.0 + 0.03 * (t / max(0.1, d)))
                except Exception:
                    pass
                clips.append(c)
            clip = concatenate_videoclips(clips, method="compose")
        music_path = os.getenv("STORY_MUSIC_FILE")
        if not (music_path and os.path.exists(music_path)):
            try:
                from content_generator.creative.audio_director import get_audio_plan
                music_path = get_audio_plan(headline, day).get("local_track")
            except Exception:
                music_path = None
        if music_path and os.path.exists(music_path):
            try:
                audio = AudioFileClip(music_path)
                audio = audio.subclipped(0, min(audio.duration, duration)).with_volume_scaled(1.6)
                clip = clip.with_audio(audio)
            except Exception:
                pass
        os.makedirs(_OUT_DIR, exist_ok=True)
        from content_generator.core.ist_dates import today_ist
        date_str = (on_date.isoformat() if hasattr(on_date, "isoformat")
                    else str(on_date)[:10] if on_date else today_ist().isoformat())
        out_path = os.path.join(_OUT_DIR, f"{label}_day{day}_{date_str}.mp4")
        temp_audio = os.path.join(_OUT_DIR, f"temp_{label}_{os.getpid()}_{day}.m4a")
        clip.write_videofile(out_path, fps=24, codec="libx264",
                             audio_codec="aac" if clip.audio else None, bitrate="8000k",
                             pixel_format="yuv420p",
                             ffmpeg_params=["-crf", "18", "-movflags", "+faststart"],
                             temp_audiofile=temp_audio, remove_temp=True, logger=None, threads=2)
        return out_path
    except Exception as e:
        logger.warning("[story_video] Ken Burns fallback failed: %s", e)
        return None
    finally:
        for obj in (audio, clip):
            if obj is not None:
                try:
                    obj.close()
                except Exception:
                    pass
