"""Link verification: a record is a claim, not verification.

A piece reaches link_verified only after an injected checker has actually
opened the URL and confirmed it resolves to the expected platform host.
The checker is injected so tests mock it and production wiring (browser /
HTTP fetch) is a later, separately reviewed step. Web-verified and
app-deep-link state are tracked separately.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable
from urllib.parse import urlparse

from .state import FailReason, Piece, State

PLATFORM_HOSTS = {
    "instagram": ("instagram.com",),
    "facebook": ("facebook.com", "fb.watch"),
    "threads": ("threads.net", "threads.com"),
    "youtube_shorts": ("youtube.com", "youtu.be"),
    "linkedin": ("linkedin.com",),
}


@dataclass(frozen=True)
class CheckResult:
    ok: bool
    final_url: str = ""
    detail: str = ""


# checker(url) -> CheckResult ; must actually open/fetch the URL.
LinkChecker = Callable[[str], CheckResult]


def verify_link(piece: Piece, url: str, checker: LinkChecker) -> Piece:
    if piece.state is not State.PUBLISHED:
        raise ValueError(
            f"cannot verify {piece.platform} from state {piece.state.value}")
    if not url or not url.startswith("https://"):
        piece.fail(FailReason.INVALID_LINK, "missing_or_non_https_url")
        return piece
    result = checker(url)                     # the URL is actually checked
    final = result.final_url or url
    host = (urlparse(final).hostname or "").lower()
    expected = PLATFORM_HOSTS.get(piece.platform, ())
    host_ok = any(host == h or host.endswith("." + h) for h in expected)
    if result.ok and host_ok:
        piece.url = final
        piece.web_verified = True
        piece.transition(State.LINK_VERIFIED, "web_verified")
    else:
        piece.url = url
        piece.web_verified = False
        piece.fail(FailReason.INVALID_LINK,
                   result.detail or f"host={host or 'none'}")
    return piece
