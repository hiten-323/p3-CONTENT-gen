"""On-screen text never shows a link.

Tracking (UTM) links belong in captions and descriptions only. A URL burned into
a frame is unreadable, unclickable, and the visual gate scores it down (4 Dec
2026: yt_short scored 3.0 for "long and messy UTM tracking URL in the body").
A store link is shown as the bare domain; any other URL is dropped.
"""
from __future__ import annotations

import re

_URL = re.compile(r"(?:https?://|www\.)\S+|\bp3online\.in[/?#]\S*", re.I)
_STORE = re.compile(r"p3online\.in", re.I)
_TRAIL = ".,;:!?)]"


def strip_links(text) -> str:
    """`text` with every URL removed; a store link becomes the bare `p3online.in`."""
    raw = str(text or "")

    def sub(match):
        url = match.group(0)
        core = url.rstrip(_TRAIL)
        tail = url[len(core):]
        return ("p3online.in" if _STORE.search(core) else "") + tail

    out = _URL.sub(sub, raw)
    out = re.sub(r"[ \t]{2,}", " ", out)
    return re.sub(r"\s+([.,;:!?])", r"\1", out).strip()


def has_link(text) -> bool:
    return bool(_URL.search(str(text or "")))
