"""Pre-publish visual-quality gate for every image and video piece.

Heuristic checks (deterministic, offline):
  * contrast / legibility of text regions (WCAG-style luminance ratio)
  * headline size hierarchy (headline >= 1.6x body, >= 4.5% of width)
  * background not flat or pale (colour variance, saturation, luminance range)
  * jar sharp, fully in frame, no overlap with text
  * layout variety vs the last 9 posted tiles
Plus a vision-model aesthetic score from a free provider (Gemini, then Groq
vision) with an 8.0 pass mark. A failing piece is re-rendered, never posted.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import re
import urllib.request

logger = logging.getLogger(__name__)


def _safe_error(exc: Exception, limit: int = 120, with_type: bool = True) -> str:
    """Provider diagnostics are useful; credential values are never loggable."""
    detail = f"{type(exc).__name__}: {exc}" if with_type else str(exc)
    for name in (
        "GEMINI_API_KEY", "GROQ_API_KEY", "GITHUB_MODELS_TOKEN", "GH_MODELS_TOKEN",
        "OPENROUTER_API_KEY", "HF_TOKEN", "NVIDIA_API_KEY",
    ):
        secret = os.getenv(name, "").strip()
        if secret:
            detail = detail.replace(secret, "[REDACTED]")
    detail = re.sub(r"(?i)(authorization|api[_-]?key|access[_-]?token)\s*[:=]\s*[^,\s]+",
                    r"\1=[REDACTED]", detail)
    return detail[:limit]

AESTHETIC_PASS = 8.0
MIN_CONTRAST = 4.5
MIN_BG_STD = 14.0
MIN_BG_SAT = 0.22
MAX_BG_MEAN_LUMA = 175.0
MIN_LUMA_RANGE = 90.0
MIN_JAR_SHARPNESS = 60.0
HIERARCHY_RATIO = 1.6
RECENT_WINDOW = 9
MAX_SAME_LAYOUT_IN_WINDOW = 3


def _luma(rgb):
    def ch(c):
        c = c / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = rgb
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def contrast_ratio(a, b):
    la, lb = sorted((_luma(a), _luma(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _text_contrast(img, box):
    """Contrast between the brightest/darkest clusters inside a text box."""
    import numpy as np
    x0, y0, x1, y1 = [int(v) for v in box]
    crop = np.asarray(img.crop((max(0, x0), max(0, y0), min(img.width, x1), min(img.height, y1))).convert("RGB"),
                      dtype=np.float32).reshape(-1, 3)
    if len(crop) < 16:
        return 21.0
    l = crop @ np.array([0.2126, 0.7152, 0.0722], np.float32)
    lo, hi = np.percentile(l, 10), np.percentile(l, 97)
    fg = crop[l >= hi].mean(0)
    bg = crop[l <= lo].mean(0)
    return contrast_ratio(fg, bg)


def background_stats(img, exclude=()):
    import numpy as np
    small = img.convert("RGB").resize((180, int(180 * img.height / img.width)))
    a = np.asarray(small, dtype=np.float32)
    mask = np.ones(a.shape[:2], bool)
    sx, sy = small.width / img.width, small.height / img.height
    for b in exclude:
        if b:
            mask[int(b[1] * sy):int(b[3] * sy) + 1, int(b[0] * sx):int(b[2] * sx) + 1] = False
    px = a[mask]
    luma = px @ np.array([0.299, 0.587, 0.114], np.float32)
    mx, mn = px.max(1), px.min(1)
    sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1), 0)
    return {"std": float(px.std(0).mean()), "sat": float(sat.mean()), "luma_mean": float(luma.mean()),
            "luma_range": float(np.percentile(luma, 98) - np.percentile(luma, 2))}


def _sharpness(img):
    from PIL import ImageFilter, ImageStat
    return ImageStat.Stat(img.convert("L").filter(ImageFilter.FIND_EDGES)).var[0]


def _overlap(a, b, pad=0):
    return not (a[2] + pad <= b[0] or b[2] + pad <= a[0] or a[3] + pad <= b[1] or b[3] + pad <= a[1])


def heuristic_checks(img, meta: dict, recent_layouts=()) -> tuple[list[str], dict]:
    reasons, m = [], {}
    W, H = img.size
    for i, box in enumerate(meta.get("text_boxes") or []):
        c = _text_contrast(img, box)
        m.setdefault("contrast", []).append(round(c, 2))
        if c < MIN_CONTRAST:
            reasons.append(f"low_contrast_text_{i}:{c:.1f}")
    hp, bp = meta.get("headline_px"), meta.get("body_px")
    if hp and bp and hp < HIERARCHY_RATIO * bp:
        reasons.append(f"weak_hierarchy:{hp}/{bp}")
    if hp and hp < 0.045 * W:
        reasons.append(f"headline_too_small:{hp}")
    bs = background_stats(img, exclude=[meta.get("jar_box")] + list(meta.get("text_boxes") or []))
    m["background"] = bs
    if bs["std"] < MIN_BG_STD:
        reasons.append(f"flat_background:std={bs['std']:.1f}")
    if bs["sat"] < MIN_BG_SAT:
        reasons.append(f"pale_background:sat={bs['sat']:.2f}")
    if bs["luma_mean"] > MAX_BG_MEAN_LUMA:
        reasons.append(f"washed_out_background:luma={bs['luma_mean']:.0f}")
    if bs["luma_range"] < MIN_LUMA_RANGE:
        reasons.append(f"no_tonal_depth:range={bs['luma_range']:.0f}")
    jb = meta.get("jar_box")
    if jb:
        if jb[0] < 0 or jb[1] < 0 or jb[2] > W or jb[3] > H:
            reasons.append("jar_out_of_frame")
        crop = img.crop([int(max(0, v)) for v in (jb[0], jb[1], min(W, jb[2]), min(H, jb[3]))])
        sh = _sharpness(crop)
        m["jar_sharpness"] = round(sh, 1)
        if sh < MIN_JAR_SHARPNESS:
            reasons.append(f"jar_not_sharp:{sh:.0f}")
        for i, box in enumerate(meta.get("text_boxes") or []):
            if _overlap(jb, box, pad=-4):
                reasons.append(f"text_overlaps_jar_{i}")
    elif meta.get("requires_jar", True):
        reasons.append("no_jar_box")
    if meta.get("thumb_stop_card"):
        reasons.extend(thumb_stop_checks(meta, (W, H)))
    if meta.get("idea_card"):
        reasons.extend(idea_slide_checks(meta, (W, H)))
    recent = list(recent_layouts)[-RECENT_WINDOW:]
    lay = meta.get("layout")
    if lay and recent:
        if recent[-1:] == [lay]:
            reasons.append(f"same_layout_as_last_tile:{lay}")
        if recent.count(lay) >= MAX_SAME_LAYOUT_IN_WINDOW:
            reasons.append(f"layout_overused_in_last_{RECENT_WINDOW}:{lay}")
    return reasons, m


MIN_HERO_FRAC = 0.40       # jar + its stage share of the frame
MIN_HERO_JAR_H = 0.50      # the jar alone, as a share of frame height
MAX_HOOK_WORDS = 7


MAX_IDEA_HEADLINE_WORDS = 8
MAX_IDEA_SUPPORT_LINES = 2
MIN_IDEA_HEADLINE_PX = 0.070   # big Anton headline on a 1080 slide
MIN_IDEA_SUPPORT_PX = 0.044    # supporting lines readable on a phone (~17px at 390 wide)


def idea_slide_checks(meta: dict, size) -> list[str]:
    """Deterministic checks for bold carousel middle slides (DCG-27): one idea, big
    headline of 8 words or fewer, at most two short supporting lines, phone-readable."""
    W, _H = size
    out = []
    words = meta.get("headline_words")
    if words is not None and int(words) > MAX_IDEA_HEADLINE_WORDS:
        out.append(f"idea_headline_too_long:{words}_words")
    n = meta.get("support_lines")
    if n is not None and int(n) > MAX_IDEA_SUPPORT_LINES:
        out.append(f"idea_too_many_support_lines:{n}")
    hp = meta.get("headline_px")
    if hp and hp < MIN_IDEA_HEADLINE_PX * W:
        out.append(f"idea_headline_too_small:{hp}")
    bp = meta.get("body_px")
    if bp and bp < MIN_IDEA_SUPPORT_PX * W:
        out.append(f"idea_support_too_small:{bp}")
    jb = meta.get("jar_box")
    for i, box in enumerate(meta.get("text_boxes") or []):
        if jb and _overlap(jb, box, pad=0):
            out.append(f"idea_text_overlaps_jar_{i}")
    return out


def thumb_stop_checks(meta: dict, size) -> list[str]:
    """Deterministic thumb-stop checks for hero cards: big hero, short hook."""
    W, H = size
    out = []
    hb = meta.get("hero_box") or meta.get("jar_box")
    if hb:
        frac = max(0.0, (min(W, hb[2]) - max(0, hb[0])) * (min(H, hb[3]) - max(0, hb[1]))) / float(W * H)
        if frac < MIN_HERO_FRAC:
            out.append(f"hero_too_small:{frac:.2f}")
    jb = meta.get("jar_box")
    if jb and (jb[3] - jb[1]) / float(H) < MIN_HERO_JAR_H:
        out.append(f"jar_too_small:{(jb[3] - jb[1]) / float(H):.2f}")
    words = meta.get("hook_words")
    if words is not None and int(words) > MAX_HOOK_WORDS:
        out.append(f"hook_too_long:{words}_words")
    return out


# ── vision aesthetic score (free providers) ────────────────────────────────
_PROMPT = (
    "You are a senior art director for premium D2C coffee brands on Instagram. Score this creative 0-10 "
    "for visual appeal and scroll-stopping polish: rich colour and depth (not flat/pale), typographic "
    "hierarchy and legibility, product presentation (sharp jar sitting on a surface, nothing overlapping it), "
    "brand consistency, and how strongly it makes a viewer want to follow or buy. "
    "Separately score thumb_stop 0-10: would a thumb stop on this tile in a fast feed? It needs ONE clear "
    "focal point (the jar or a real coffee moment filling a large part of the frame), a hook of a few words "
    "in big high-contrast type, breathing room, and nothing that reads like a text poster. A small product "
    "or a long headline caps thumb_stop at 6. Be strict: 8+ only for work a top agency would post. "
    'Reply JSON only: {"score": <number>, "thumb_stop": <number>, "issues": ["..."]}'
)


def _jpeg_b64(path, max_side=768):
    from PIL import Image
    import io
    im = Image.open(path).convert("RGB")
    im.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=85)
    return base64.b64encode(buf.getvalue()).decode()


def _loads_tolerant(blob: str) -> dict:
    """json.loads, then json-repair, then a regex read of score/thumb_stop.

    Nightly 17 Dec: NVIDIA nemotron-vl replied with JSON that broke json.loads
    (JSONDecodeError: Expecting ',' delimiter), so the last vision fallback
    produced no score. A reply with no readable score still raises (hold).
    """
    try:
        data = json.loads(blob)
        if isinstance(data, dict):
            return data
    except ValueError:
        pass
    try:
        from json_repair import repair_json
        data = repair_json(blob, return_objects=True)
        if isinstance(data, list):
            data = next((d for d in data if isinstance(d, dict) and "score" in d), {})
        if isinstance(data, dict) and data.get("score") is not None:
            return data
    except Exception:
        pass
    out: dict = {}
    m = re.search(r"[\"']?score[\"']?\s*[:=]\s*[\"']?(\d+(?:\.\d+)?)", blob, re.I)
    if m:
        out["score"] = float(m.group(1))
    t = re.search(r"[\"']?thumb_stop[\"']?\s*[:=]\s*[\"']?(\d+(?:\.\d+)?)", blob, re.I)
    if t:
        out["thumb_stop"] = float(t.group(1))
    issues = re.search(r"[\"']?issues[\"']?\s*:\s*\[(.*?)\]", blob, re.S)
    if issues:
        out["issues"] = re.findall(r'"([^"\n]{3,200})"', issues.group(1))
    return out


def _parse(text):
    text = text or ""
    mt = re.search(r"\{.*\}", text, re.S)
    data = _loads_tolerant(mt.group(0) if mt else text)
    if not isinstance(data, dict):
        data = {}
    if data.get("score") is None:
        raise ValueError("no score in vision reply")
    score, issues = float(data.get("score")), [str(x) for x in data.get("issues") or []]
    # Thumb-stop is an added criterion: the piece scores no higher than its thumb-stop (DCG-26).
    if data.get("thumb_stop") is not None:
        try:
            ts = float(data.get("thumb_stop"))
        except (TypeError, ValueError):
            ts = None
        if ts is not None and ts < score:
            score = ts
            issues = [f"thumb_stop:{ts:.1f}"] + issues
    return score, issues


_UA = {"User-Agent": "PurityBeans/1.0"}
_HTTP_TIMEOUT = float(os.getenv("VISION_HTTP_TIMEOUT_S", "45"))

# Circuit breaker: a provider/model that answered 429/402/404 is skipped for the rest of the
# process (429: until its cool-down passes) so every re-render doesn't re-pay the same failures.
_DEAD: dict[str, float] = {}
_LIST_CACHE: dict[str, list] = {}


def _dead(key):
    import time
    until = _DEAD.get(key)
    return until is not None and time.monotonic() < until


def _mark(key, exc):
    import time
    code = getattr(exc, "code", None)
    if code == 429:
        _DEAD[key] = time.monotonic() + float(os.getenv("VISION_429_COOLDOWN_S", "600"))
    elif code in (401, 402, 403, 404, 410):
        _DEAD[key] = float("inf")


def _get_json(url, headers=None):
    req = urllib.request.Request(url, headers={**_UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def _listed(cache_key, fn):
    if cache_key not in _LIST_CACHE:
        try:
            _LIST_CACHE[cache_key] = list(fn())
        except Exception:
            _LIST_CACHE[cache_key] = []
    return _LIST_CACHE[cache_key]


def _msg_text(msg):
    """Content, falling back to reasoning text (reasoning models may put the JSON there)."""
    c = msg.get("content")
    if isinstance(c, list):
        c = " ".join(str(x.get("text", "")) for x in c if isinstance(x, dict))
    return (c or "") + "\n" + str(msg.get("reasoning_content") or msg.get("reasoning") or "") if not c else c


class VisionUnavailable(RuntimeError):
    """The provider answered, but not with a usable completion (never a pass)."""


def _openai_vision(url, key, model, b64, extra=None):
    body = {"model": model, "temperature": 0.2, "max_tokens": 3000, "messages": [{"role": "user", "content": [
        {"type": "text", "text": _PROMPT},
        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}]}]}
    body.update(extra or {})
    req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "Accept": "application/json",
                                          "Authorization": f"Bearer {key}", **_UA})
    with urllib.request.urlopen(req, timeout=_HTTP_TIMEOUT) as r:
        raw = r.read().decode("utf-8", "replace")
    try:
        out = json.loads(raw)
    except ValueError:
        # GitHub Models inference was retired (2026-07-30): HTTP 200 with a
        # plaintext "OK" body. Not a score: mark the provider unavailable for
        # this process and let the chain move to the next provider.
        if raw.strip().upper() in ("OK", ""):
            raise VisionUnavailable("retired endpoint placeholder (plaintext OK)")
        # Some gateways stream SSE ("data: {...}") or wrap errors in HTML/text.
        chunks = [ln[5:].strip() for ln in raw.splitlines() if ln.startswith("data:")]
        parts = []
        for ch in chunks:
            if ch == "[DONE]":
                continue
            try:
                d = json.loads(ch)["choices"][0]
                parts.append(str((d.get("delta") or d.get("message") or {}).get("content") or ""))
            except Exception:
                continue
        if not parts:
            raise ValueError(f"non-JSON response: {raw[:60]!r}")
        return _parse("".join(parts))
    if "choices" not in out:
        raise ValueError(f"no choices: {str(out)[:60]}")
    return _parse(_msg_text(out["choices"][0].get("message") or {}))


def _try_models(prefix, models, call):
    errs = []
    for model in models:
        k = f"{prefix}:{model}"
        if _dead(k) or _dead(prefix):
            continue
        try:
            return call(model)
        except VisionUnavailable:
            raise  # whole provider is retired; do not try its other models
        except Exception as exc:
            _mark(k, exc)
            if getattr(exc, "code", None) in (401, 402):
                _mark(prefix, exc)  # key-level problem: whole provider is out
            errs.append(f"{model}:{_safe_error(exc, 80)}")
    if errs:
        raise RuntimeError("; ".join(errs))
    raise RuntimeError("no live model")


def _gemini_models(key):
    """Configured models first, then whatever flash models the key can actually call."""
    models = [m for m in [os.getenv("GEMINI_VISION_MODEL", ""), os.getenv("GEMINI_MODEL", "")] if m]

    def ls():
        listed = _get_json(f"https://generativelanguage.googleapis.com/v1beta/models?key={key}&pageSize=200")
        for m in listed.get("models") or []:
            name = str(m.get("name", "")).split("/")[-1]
            if "flash" in name and "generateContent" in (m.get("supportedGenerationMethods") or []) \
                    and not any(x in name for x in ("tts", "image", "live", "audio", "embedding")):
                yield name
    models += _listed("gemini", ls)
    return list(dict.fromkeys(models))[:4]


def _gemini(b64):
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key:
        return None
    body = {"contents": [{"parts": [{"text": _PROMPT}, {"inline_data": {"mime_type": "image/jpeg", "data": b64}}]}]}

    def call(model):
        req = urllib.request.Request(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}",
            data=json.dumps(body).encode(), headers={"Content-Type": "application/json", **_UA})
        with urllib.request.urlopen(req, timeout=_HTTP_TIMEOUT) as r:
            out = json.loads(r.read())
        return _parse(out["candidates"][0]["content"]["parts"][0]["text"])
    try:
        return _try_models("gemini", _gemini_models(key), call)
    except RuntimeError as exc:
        # quota 429 on every model = account quota: skip gemini for the cool-down
        if "429" in str(exc):
            _mark("gemini", type("E", (Exception,), {"code": 429})())
        raise


_VISION_HINTS = ("vision", "-vl", "vl-", "llama-4", "scout", "maverick", "gemma-3", "gemma-4", "pixtral",
                 "qwen2.5-vl", "qwen3-vl", "kimi", "phi-4-multimodal", "phi-3-vision", "nemotron")


def _groq_models(key):
    """Only models the key actually lists (no hardcoded ids that Groq may retire)."""
    env = [m for m in [os.getenv("GROQ_VISION_MODEL", "")] if m]

    def ls():
        listed = _get_json("https://api.groq.com/openai/v1/models", {"Authorization": f"Bearer {key}"})
        for m in listed.get("data") or []:
            mid = str(m.get("id", ""))
            if not (m.get("active", True) and "guard" not in mid):
                continue
            # Groq's current vision model (qwen/qwen3.8-27b, Dec 2026) has no
            # "vision"/"vl" in its id; the listing's input_modalities says "image".
            mods = [str(x).lower() for x in (m.get("input_modalities") or [])]
            if "image" in mods or any(x in mid.lower() for x in _VISION_HINTS):
                yield mid
    return list(dict.fromkeys(env + _listed("groq", ls)))[:3]


def _groq(b64):
    key = os.getenv("GROQ_API_KEY", "").strip()
    if not key:
        return None
    return _try_models("groq", _groq_models(key), lambda m: _openai_vision(
        "https://api.groq.com/openai/v1/chat/completions", key, m, b64, {"max_tokens": 1024}))


def _github_models(b64):
    """Free GitHub Models vision fallback (gpt-4.1-mini / gpt-4o-mini accept images)."""
    key = (os.getenv("GITHUB_MODELS_TOKEN", "") or os.getenv("GH_MODELS_TOKEN", "")).strip()
    if not key:
        return None
    models = list(dict.fromkeys([m for m in [os.getenv("GITHUB_VISION_MODEL", ""), "openai/gpt-4.1-mini",
                                             "openai/gpt-4o-mini"] if m]))
    return _try_models("github_models", models, lambda m: _openai_vision(
        "https://models.github.ai/inference/chat/completions", key, m, b64, {"max_tokens": 1024}))


# Free OpenRouter vision slugs seen live on 17 Dec 2026, used when discovery is empty.
_OPENROUTER_FREE_VISION_DEFAULTS = (
    "google/gemma-4-31b-it:free",
    "google/gemma-4-26b-a4b-it:free",
    "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
    "nvidia/nemotron-3.5-super-vl:free",
)


def _openrouter_models(key):
    env = [m for m in [os.getenv("OPENROUTER_VISION_MODEL", "")] if m]

    def ls():
        listed = _get_json("https://openrouter.ai/api/v1/models", {"Authorization": f"Bearer {key}"})
        found = []
        for m in listed.get("data") or []:
            mid = str(m.get("id", ""))
            mods = ((m.get("architecture") or {}).get("input_modalities") or [])
            if mid.endswith(":free") and "image" in mods:
                found.append(mid)
        # Prefer general instruct VLMs over reasoning variants, which often spend the
        # reply on reasoning and return no JSON score.
        return sorted(found, key=lambda m: ("reasoning" in m or "omni" in m, m))
    found = _listed("openrouter", ls)
    models = list(dict.fromkeys(env + list(found) + list(_OPENROUTER_FREE_VISION_DEFAULTS)))
    return models[:5]


def _openrouter(b64):
    key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not key:
        return None
    models = [m for m in _openrouter_models(key) if m.endswith(":free")]  # never a paid slug
    return _try_models("openrouter", models, lambda m: _openai_vision(
        "https://openrouter.ai/api/v1/chat/completions", key, m, b64))


# Nightly 16 Dec (run 49864744492): Qwen/Qwen2.5-VL-7B-Instruct has no live HF
# Inference Provider any more and answered HTTP 400. These vision models were
# served by a live provider on 17 Dec 2026.
_HF_VISION_DEFAULTS = (
    "Qwen/Qwen3-VL-8B-Instruct",
    "google/gemma-3-12b-it",
    "google/gemma-4-31B-it",
    "meta-llama/Llama-4-Scout-17B-16E-Instruct",
)


def _hf_models():
    env = os.getenv("HF_VISION_MODEL", "").strip()
    return list(dict.fromkeys(([env] if env else []) + list(_HF_VISION_DEFAULTS)))


def _huggingface(b64):
    """Hugging Face Inference Providers vision fallback using the existing HF_TOKEN."""
    key = os.getenv("HF_TOKEN", "").strip()
    if not key:
        return None
    return _try_models("huggingface", _hf_models(), lambda m: _openai_vision(
        "https://router.huggingface.co/v1/chat/completions", key, m, b64))


_NVIDIA_VISION_DEFAULTS = (
    "nvidia/nemotron-3.5-super-vl-120b-a12b",
    "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
)


def _nvidia_models(key):
    """Discover NVIDIA vision models; prefer the newest Nemotron VL (e.g. nemotron-3.5-super-vl)."""
    env = [m for m in [os.getenv("NVIDIA_VISION_MODEL", "")] if m]

    def ls():
        listed = _get_json("https://integrate.api.nvidia.com/v1/models", {"Authorization": f"Bearer {key}"})
        ids = [str(m.get("id", "")) for m in listed.get("data") or []]
        ids = [i for i in ids if "embed" not in i and "retriever" not in i]
        nemo = sorted([i for i in ids if "nemotron" in i and "vl" in i.lower()], reverse=True)
        other = [i for i in ids if i not in nemo and any(x in i.lower() for x in ("vision", "-vl", "vl-"))]
        return nemo + other
    # Keep the other listed NVIDIA vision model (nemotron omni) as a fallback.
    return list(dict.fromkeys(env + _listed("nvidia", ls) + list(_NVIDIA_VISION_DEFAULTS)))[:3]


def _nvidia(b64):
    key = os.getenv("NVIDIA_API_KEY", "").strip()
    if not key:
        return None
    return _try_models("nvidia", _nvidia_models(key), lambda m: _openai_vision(
        "https://integrate.api.nvidia.com/v1/chat/completions", key, m, b64))


# Free providers first; NVIDIA last (house rule).
VISION_PROVIDERS = [("gemini", _gemini), ("groq", _groq), ("github_models", _github_models),
                    ("openrouter", _openrouter), ("huggingface", _huggingface), ("nvidia", _nvidia)]

_OUTAGE = {"n": 0}


def vision_outage() -> bool:
    """True once every scorer has failed VISION_OUTAGE_AFTER times in a row (default 2) this process.
    Callers stop re-rendering then and hold the piece instead of burning the run budget."""
    return _OUTAGE["n"] >= int(os.getenv("VISION_OUTAGE_AFTER", "2"))


def aesthetic_score(path) -> dict:
    if vision_outage():
        return {"provider": None, "score": None, "issues": [], "errors": ["vision_outage:all_providers_down"]}
    b64 = _jpeg_b64(path)
    errors = []
    configured = {
        "gemini": bool(os.getenv("GEMINI_API_KEY", "").strip()),
        "groq": bool(os.getenv("GROQ_API_KEY", "").strip()),
        "github_models": bool((os.getenv("GITHUB_MODELS_TOKEN") or os.getenv("GH_MODELS_TOKEN") or "").strip()),
        "openrouter": bool(os.getenv("OPENROUTER_API_KEY", "").strip()),
        "huggingface": bool(os.getenv("HF_TOKEN", "").strip()),
        "nvidia": bool(os.getenv("NVIDIA_API_KEY", "").strip()),
    }
    for name, fn in VISION_PROVIDERS:
        # Known providers without a key are reported and skipped; any other
        # registered scorer has no key to check and is always tried.
        if not configured.get(name, True):
            errors.append(f"{name}:missing_credentials")
            logger.warning("[visual-gate] provider=%s unavailable: missing credentials", name)
            continue
        if _dead(name):
            errors.append(f"{name}:circuit_open")
            logger.warning("[visual-gate] provider=%s unavailable: circuit open", name)
            continue
        try:
            res = fn(b64)
        except VisionUnavailable as exc:
            _DEAD[name] = float("inf")  # retired host: skip it for the rest of this process
            errors.append(f"{name}:unavailable:{exc}")
            logger.warning("[visual-gate] provider=%s unavailable: %s", name, exc)
            continue
        except Exception as exc:  # quota/credit/auth/network: next provider
            detail = f"{name}:{_safe_error(exc, 100, with_type=False)}"
            errors.append(detail)
            logger.warning("[visual-gate] provider=%s failed: %s", name, _safe_error(exc, 100))
            continue
        if res is None:
            errors.append(f"{name}:no_compatible_model_or_response")
            logger.warning("[visual-gate] provider=%s returned no compatible model/response", name)
            continue
        score, issues = res
        _OUTAGE["n"] = 0
        logger.info("[visual-gate] scored with provider=%s score=%.1f", name, score)
        return {"provider": name, "score": score, "issues": issues}
    _OUTAGE["n"] += 1
    logger.error("[visual-gate] all providers down attempt=%s errors=%s", _OUTAGE["n"], errors)
    return {"provider": None, "score": None, "issues": [], "errors": errors}


def is_vision_hold(verdict: dict) -> bool:
    return any(str(r).startswith("vision_score_unavailable") for r in (verdict or {}).get("reasons") or []) \
        or any(is_vision_hold(f) for f in (verdict or {}).get("frames") or [])


def evaluate(meta: dict, recent_layouts=(), *, vision=None) -> dict:
    """Full gate for one image. meta comes from premium_cards.render (or any renderer)."""
    from PIL import Image
    img = Image.open(meta["path"])
    reasons, metrics = heuristic_checks(img, meta, recent_layouts)
    out = {"passed": False, "reasons": reasons, "metrics": metrics}
    if reasons:
        return out  # don't spend vision quota on a piece that already fails
    v = (vision or aesthetic_score)(meta["path"])
    out["vision"] = v
    if v.get("score") is None:
        if os.getenv("VISUAL_VISION_REQUIRED", "1") != "0":
            out["reasons"] = ["vision_score_unavailable"] + list(v.get("errors") or [])
            return out
        out["passed"] = True
        return out
    if v["score"] < AESTHETIC_PASS:
        out["reasons"] = [f"aesthetic_below_{AESTHETIC_PASS}:{v['score']:.1f}"] + v.get("issues", [])[:3]
        return out
    out["passed"] = True
    return out


def evaluate_video(path: str, meta: dict | None = None, recent_layouts=(), *, vision=None, samples=3) -> dict:
    """Sample frames through imageio's supported FFMPEG reader and gate each.

    imageio-ffmpeg provides the v2 FFMPEG reader; it is not a v3 plugin named
    ffmpeg. Sample by frame index rather than loading the entire video into
    memory, which is safer for longer or high-resolution renders.
    """
    from PIL import Image
    try:
        import imageio.v2 as imageio
        reader = imageio.get_reader(path, format="FFMPEG")
    except Exception as exc:
        return {"passed": False, "reasons": [f"video_unreadable:{type(exc).__name__}"]}
    try:
        try:
            total = int(reader.count_frames())
        except Exception:
            try:
                total = int(reader.get_length())
            except Exception:
                total = 0
        if total <= 0:
            return {"passed": False, "reasons": ["video_unreadable"]}
        count = max(1, min(int(samples or 1), total))
        indices = sorted({round(i * (total - 1) / max(1, count - 1)) for i in range(count)})
        try:
            picks = [reader.get_data(idx) for idx in indices]
        except Exception as exc:
            return {"passed": False, "reasons": [f"video_frame_read_failed:{type(exc).__name__}"]}
    finally:
        try:
            reader.close()
        except Exception:
            pass

    results = []
    tmp = path + ".gateframe.jpg"
    try:
        for k, fr in enumerate(picks):
            Image.fromarray(fr).save(tmp, quality=90)
            m = dict(meta or {}, path=tmp, requires_jar=bool((meta or {}).get("jar_box")))
            if k < len(picks) - 1:  # entry frames: background depth only; final frame gets full + vision
                m = {"path": tmp, "requires_jar": False}
                r, met = heuristic_checks(Image.open(tmp), m)
                results.append({"passed": not r, "reasons": r, "metrics": met})
            else:
                results.append(evaluate(m, recent_layouts, vision=vision))
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    reasons = [x for r in results for x in r["reasons"]]
    motion = background_motion(picks)
    if motion is not None and motion < MIN_BG_MOTION:
        reasons.append(f"static_background:motion={motion:.1f}")
    return {"passed": all(r["passed"] for r in results) and not (motion is not None and motion < MIN_BG_MOTION),
            "reasons": reasons, "frames": results, "bg_motion": motion}


# A moving coffee backdrop (steam, light sweep, granules, push-in) changes the
# background between the first and last sampled frame. A flat card that only
# Ken-Burns-zooms barely does. Mean absolute luma change in the side margins
# (outside the centred jar and headline) below this rejects the render.
MIN_BG_MOTION = float(os.getenv("VISUAL_MIN_BG_MOTION", "12.0"))


def background_motion(frames) -> float | None:
    """Mean abs luma change of the side margins between first and last frame."""
    import numpy as np
    if not frames or len(frames) < 2:
        return None
    a = np.asarray(frames[0], np.float32)
    b = np.asarray(frames[-1], np.float32)
    if a.shape != b.shape or a.ndim < 2:
        return None
    w = a.shape[1]
    m = max(1, w // 6)
    def side(x):
        g = x.mean(axis=2) if x.ndim == 3 else x
        return np.concatenate([g[:, :m], g[:, -m:]], axis=1)
    return float(np.abs(side(a) - side(b)).mean())


_LAYOUT_LOG = os.path.join("output", "learning", "visual_layouts.json")


def recent_layouts(n: int = RECENT_WINDOW) -> list[str]:
    try:
        with open(_LAYOUT_LOG) as f:
            return [r["layout"] for r in json.load(f)][-n:]
    except Exception:
        return []


def remember_layout(layout, label="") -> None:
    if not layout:
        return
    try:
        with open(_LAYOUT_LOG) as f:
            rows = json.load(f)
    except Exception:
        rows = []
    rows = (rows + [{"layout": layout, "label": label}])[-50:]
    os.makedirs(os.path.dirname(_LAYOUT_LOG), exist_ok=True)
    with open(_LAYOUT_LOG, "w") as f:
        json.dump(rows, f)
