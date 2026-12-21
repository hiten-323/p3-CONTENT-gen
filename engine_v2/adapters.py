"""Platform-native adapters as pure, deterministic transforms.

No network, no credentials, no publishing. Each adapter takes the day's one
core idea and returns platform-shaped text within that platform's limits.
"""
from __future__ import annotations

PLATFORMS = ("instagram", "facebook", "threads", "youtube_shorts", "linkedin")

_LIMITS = {"threads": 500, "youtube_shorts_title": 100}


def _clip(text: str, limit: int) -> str:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    return text[: limit - 1].rsplit(" ", 1)[0] + "…"


def adapt(platform: str, hook: str, body: str) -> str:
    hook, body = hook.strip(), body.strip()
    if platform == "instagram":
        return f"{hook}\n\n{body}"
    if platform == "facebook":
        return f"{hook}\n\n{body}"
    if platform == "threads":
        return _clip(f"{hook} {body}", _LIMITS["threads"])
    if platform == "linkedin":
        return f"{hook}\n\n{body}"
    if platform == "youtube_shorts":
        title = _clip(hook, _LIMITS["youtube_shorts_title"])
        return f"{title}\n\n{body}"
    raise ValueError(f"unknown platform: {platform}")
