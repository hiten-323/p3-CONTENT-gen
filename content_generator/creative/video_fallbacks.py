"""Legacy remote video fallbacks, disabled until zero-cost access is verified.

The former routes used Hugging Face Spaces and Inference Providers mapped to
fal.ai/WaveSpeed. HF_TOKEN alone does not prove those jobs are free. The
production background dispatcher no longer exposes these providers; all
public entry points below fail closed without making a remote request.
"""
from __future__ import annotations

import base64
import logging
import os

logger = logging.getLogger(__name__)

COGVIDEO_SPACE = os.getenv("HF_COGVIDEO_SPACE", "zai-org/CogVideoX-2B-Space")
HUNYUAN_ROUTERS = (
    ("fal-ai", "tencent/HunyuanVideo"),
    ("wavespeed", "tencent/HunyuanVideo"),
)
WAN_I2V_ROUTER = ("wavespeed", "Wan-AI/Wan2.1-I2V-14B-480P")
SAFE_TAIL = (
    "no jar, no bottle, no packaging, no label, no logo, no text, "
    "no people, steam water and ambient light only, vertical 9:16"
)


def timeout_s() -> float:
    try:
        return max(5.0, float(os.getenv("VIDEO_FALLBACK_TIMEOUT_S", "60")))
    except ValueError:
        return 60.0


def safe_prompt(choice: dict | None) -> str:
    text = str((choice or {}).get("ai_prompt") or "steam rising from a cup of coffee").strip()
    if SAFE_TAIL not in text:
        text = f"{text}, {SAFE_TAIL}"
    return text[:1200]


def ambience_jpeg() -> bytes:
    """Procedural steam-only still for image-to-video; never a jar or product photo."""
    from PIL import Image, ImageDraw, ImageFilter
    image = Image.new("RGB", (256, 384))
    px = image.load()
    top, bottom = (20, 13, 12), (62, 38, 25)
    for y in range(image.height):
        t = y / max(1, image.height - 1)
        color = tuple(int(top[i] * (1 - t) + bottom[i] * t) for i in range(3))
        for x in range(image.width):
            px[x, y] = color
    steam = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(steam)
    for index, x in enumerate((78, 128, 178)):
        offset = index * 9
        draw.arc((x - 34, 105 + offset, x + 12, 280 + offset), 185, 345,
                 fill=(232, 213, 188, 118 - index * 18), width=5)
        draw.arc((x - 12, 70 + offset, x + 35, 235 + offset), 195, 350,
                 fill=(245, 229, 208, 90 - index * 12), width=3)
    steam = steam.filter(ImageFilter.GaussianBlur(4))
    image = Image.alpha_composite(image.convert("RGBA"), steam).convert("RGB")
    import io
    buf = io.BytesIO()
    image.save(buf, format="JPEG", quality=78)
    return buf.getvalue()


def i2v_payload(prompt: str, image: bytes) -> dict:
    """Router body for image-to-video. The image is the ambience still."""
    from content_generator.creative.hf_video import NEGATIVE
    encoded = base64.b64encode(image).decode("ascii")
    return {
        "inputs": prompt,
        "parameters": {
            "negative_prompt": [NEGATIVE],
            "image": f"data:image/jpeg;base64,{encoded}",
        },
    }


def _token() -> str:
    from content_generator.creative import hf_video
    return hf_video._token()


def _lesson(choice: dict | None, name: str, kind: str) -> None:
    """Record a provider failure without the response body or the token."""
    label = "yt_short" if str((choice or {}).get("format") or "") == "short" else "growth_reel"
    reason = f"{name} {kind}"
    logger.info("[video_fallback] %s", reason)
    try:
        from content_generator.core.obstacle_lessons import platform_for, record
        record(
            platform_for(label), label, "video_fallback", "provider", reason,
            "This video provider failed. Use the next source. Do not generate a jar or a package.",
            fix="Skip this provider on timeout, quota, or an empty file. Keep AI video to steam, water, and ambience.",
        )
    except Exception:
        return


def _save_from(name: str, status, body: bytes, ctype: str, label: str, choice) -> str | None:
    from content_generator.creative import hf_video
    kind, extra = hf_video.interpret(status, body, ctype)
    if kind == "auth":
        hf_video._AUTH_DEAD = True
        _lesson(choice, name, "auth")
        return None
    if kind in {"quota", "busy", "timeout", "error"}:
        _lesson(choice, name, kind)
        return None
    saved = hf_video._consume(
        kind, extra, body, label, name, timeout_s(),
        {"Authorization": f"Bearer {_token()}"},
    )
    if not saved:
        _lesson(choice, name, kind or "empty")
    return saved


def cogvideo(choice: dict, label: str, seconds: int = 5) -> str | None:
    logger.warning("[video_fallback] Hugging Face CogVideoX Space disabled: zero-cost entitlement not verified")
    return None
    from content_generator.creative import hf_video
    if not _token():
        logger.info("[video_fallback] hf_cogvideo skipped (HF_TOKEN unset)")
        return None
    if hf_video._AUTH_DEAD:
        logger.info("[video_fallback] hf_cogvideo skipped (token rejected)")
        return None
    prompt = safe_prompt(choice)
    try:
        status, body, ctype = hf_video._space(COGVIDEO_SPACE, prompt, _token(), timeout_s())
    except Exception as exc:
        _lesson(choice, "hf_cogvideo", type(exc).__name__)
        return None
    return _save_from("hf_cogvideo", status, body, ctype, label, choice)


def hunyuan(choice: dict, label: str, seconds: int = 5) -> str | None:
    logger.warning("[video_fallback] Hugging Face Inference Provider (fal.ai/WaveSpeed) disabled: zero-cost entitlement not verified")
    return None
    from content_generator.creative import hf_video
    if not _token():
        logger.info("[video_fallback] hf_hunyuan skipped (HF_TOKEN unset)")
        return None
    if hf_video._AUTH_DEAD:
        logger.info("[video_fallback] hf_hunyuan skipped (token rejected)")
        return None
    prompt = safe_prompt(choice)
    last = "empty"
    for router in HUNYUAN_ROUTERS:
        try:
            status, body, ctype = hf_video._inference(router, prompt, _token(), timeout_s())
        except Exception as exc:
            last = type(exc).__name__
            continue
        kind, extra = hf_video.interpret(status, body, ctype)
        if kind == "auth":
            hf_video._AUTH_DEAD = True
            _lesson(choice, "hf_hunyuan", "auth")
            return None
        if kind in {"quota", "busy", "timeout", "error"}:
            last = kind
            continue
        saved = hf_video._consume(
            kind, extra, body, label, "hf_hunyuan", timeout_s(),
            {"Authorization": f"Bearer {_token()}"},
        )
        if saved:
            return saved
        last = kind or "empty"
    _lesson(choice, "hf_hunyuan", last)
    return None


def wan_i2v(choice: dict, label: str, seconds: int = 5) -> str | None:
    logger.warning("[video_fallback] WaveSpeed Wan image-to-video disabled: zero-cost entitlement not verified")
    return None
    """Image-to-video from an ambience still. Product photos are never the input."""
    from content_generator.creative import hf_video
    if not _token():
        logger.info("[video_fallback] hf_wan_i2v skipped (HF_TOKEN unset)")
        return None
    if hf_video._AUTH_DEAD:
        logger.info("[video_fallback] hf_wan_i2v skipped (token rejected)")
        return None
    still = ambience_jpeg()
    if still[:2] != b"\xff\xd8":
        _lesson(choice, "hf_wan_i2v", "error")
        return None
    payload = i2v_payload(safe_prompt(choice), still)
    provider, model_id = WAN_I2V_ROUTER
    url = hf_video._router_url(provider, model_id)
    headers = {"Authorization": f"Bearer {_token()}", "Accept": "video/mp4, application/json"}
    try:
        status, body, ctype = hf_video._request(url, payload, headers, timeout_s())
    except Exception as exc:
        _lesson(choice, "hf_wan_i2v", type(exc).__name__)
        return None
    deadline_kind, _extra = hf_video.interpret(status, body, ctype)
    if deadline_kind == "busy":
        status_url = hf_video._status_url(body)
        if status_url:
            import time
            deadline = time.monotonic() + timeout_s()
            while time.monotonic() < deadline:
                time.sleep(3)
                status, body, ctype = hf_video._request(status_url, None, headers, 20)
                kind, _extra = hf_video.interpret(status, body, ctype)
                if kind != "busy":
                    break
            else:
                _lesson(choice, "hf_wan_i2v", "timeout")
                return None
    return _save_from("hf_wan_i2v", status, body, ctype, label, choice)
