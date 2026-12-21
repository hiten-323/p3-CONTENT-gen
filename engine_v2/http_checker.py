"""Real HTTP(S) link checker, SSRF-safe by allowlist.

Actually opens the URL (GET, no cookies/credentials), follows redirects
only within the same platform's allowlisted hosts, caps time and bytes.
Distinguishes web_verified / invalid_link / unreachable. HTTP can never
prove an in-app deep link works, so app_link is always reported as
'app_link_unverified' by this checker.
"""
from __future__ import annotations

import urllib.error
import urllib.request
from dataclasses import dataclass
from urllib.parse import urlparse

from .verify import PLATFORM_HOSTS, CheckResult

TIMEOUT_SECONDS = 10
MAX_BYTES = 65536
MAX_REDIRECTS = 5
_USER_AGENT = "p3-engine-v2-shadow-link-checker/1.0"


@dataclass(frozen=True)
class LinkCheck:
    status: str            # web_verified | invalid_link | unreachable
    final_url: str = ""
    http_status: int | None = None
    detail: str = ""
    app_link: str = "app_link_unverified"   # HTTP cannot prove app deep links


def _host_allowed(platform: str, url: str) -> bool:
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.username or parsed.password:
        return False
    if parsed.port not in (None, 443):
        return False
    host = (parsed.hostname or "").lower()
    if not host or host.replace(".", "").isdigit() or ":" in host:
        return False
    return any(host == h or host.endswith("." + h)
               for h in PLATFORM_HOSTS.get(platform, ()))


class _AllowlistRedirectHandler(urllib.request.HTTPRedirectHandler):
    def __init__(self, platform: str):
        super().__init__()
        self.platform = platform
        self.count = 0

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self.count += 1
        if self.count > MAX_REDIRECTS:
            raise urllib.error.URLError("too_many_redirects")
        if not _host_allowed(self.platform, newurl):
            raise urllib.error.URLError(f"redirect_to_disallowed_host:{newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _default_opener(platform: str):
    return urllib.request.build_opener(_AllowlistRedirectHandler(platform))


def check_link(platform: str, url: str, opener=None,
               timeout: float = TIMEOUT_SECONDS) -> LinkCheck:
    if not url or not _host_allowed(platform, url):
        return LinkCheck("invalid_link", url or "", None,
                         "url_not_https_or_host_not_allowlisted")
    request = urllib.request.Request(
        url, headers={"User-Agent": _USER_AGENT, "Accept": "text/html"},
        method="GET")
    open_fn = opener.open if opener is not None else _default_opener(platform).open
    try:
        with open_fn(request, timeout=timeout) as response:
            status = int(getattr(response, "status", 200) or 200)
            final_url = response.geturl() if hasattr(response, "geturl") else url
            response.read(MAX_BYTES)   # bounded read; body content not trusted
    except urllib.error.HTTPError as exc:
        if exc.code in (404, 410):
            return LinkCheck("invalid_link", url, exc.code, f"http_{exc.code}")
        # 401/403/429 etc: platform wall, cannot verify either way.
        return LinkCheck("unreachable", url, exc.code,
                         f"http_{exc.code}_cannot_verify")
    except Exception as exc:  # timeout, DNS, redirect refusal, TLS, ...
        return LinkCheck("unreachable", url, None, f"{type(exc).__name__}:{exc}")
    if not _host_allowed(platform, final_url):
        return LinkCheck("invalid_link", final_url, status,
                         "final_host_not_allowlisted")
    if 200 <= status < 300:
        return LinkCheck("web_verified", final_url, status, "http_ok_allowlisted_host")
    return LinkCheck("unreachable", final_url, status, f"http_{status}")


def as_check_result(check: LinkCheck) -> CheckResult:
    return CheckResult(ok=check.status == "web_verified",
                       final_url=check.final_url, detail=check.detail)
