"""Read-only platform connection verification (autonomous mode, Dec 2026).

Before a platform may publish autonomously, its token/connection is checked
with a read-only identity call. Missing credentials or an auth failure mean
the platform is held for that run and reported — never fake-enabled, never
posted to as a "test". Token values are never logged or returned.
"""
from __future__ import annotations

import logging
import os

logger = logging.getLogger(__name__)

PLATFORMS = ("instagram", "facebook", "threads", "linkedin", "youtube")


def _result(platform, ok, reason, detail=""):
    return {"platform": platform, "ok": bool(ok), "reason": reason, "detail": detail}


def _get(url, **kw):
    import requests
    kw.setdefault("timeout", 15)
    return requests.get(url, **kw)


def verify_platform(platform: str) -> dict:
    """{platform, ok, reason, detail}; reason: ok|not_configured|auth_failed|unreachable."""
    platform = str(platform or "").lower()
    try:
        if platform == "instagram":
            token = os.getenv("INSTAGRAM_ACCESS_TOKEN", "")
            account = os.getenv("INSTAGRAM_ACCOUNT_ID", "")
            if not token or not account:
                return _result(platform, False, "not_configured",
                               "INSTAGRAM_ACCESS_TOKEN/INSTAGRAM_ACCOUNT_ID missing")
            from config.api_versions import META_GRAPH_BASE
            r = _get(f"{META_GRAPH_BASE.rstrip('/')}/{account}",
                     params={"fields": "id,username", "access_token": token})
        elif platform == "facebook":
            token = os.getenv("FACEBOOK_PAGE_ACCESS_TOKEN", "") or os.getenv("INSTAGRAM_ACCESS_TOKEN", "")
            page = os.getenv("FACEBOOK_PAGE_ID", "")
            if not token or not page:
                return _result(platform, False, "not_configured",
                               "FACEBOOK_PAGE_ACCESS_TOKEN/FACEBOOK_PAGE_ID missing")
            try:
                from content_generator.publisher.facebook import resolve_page_access_token
                token = resolve_page_access_token(token, page) or token
            except Exception:
                pass
            from config.api_versions import META_GRAPH_BASE
            r = _get(f"{META_GRAPH_BASE.rstrip('/')}/{page}",
                     params={"fields": "id,name", "access_token": token})
        elif platform == "threads":
            token = os.getenv("THREADS_ACCESS_TOKEN", "")
            if not token:
                return _result(platform, False, "not_configured", "THREADS_ACCESS_TOKEN missing")
            from config.api_versions import THREADS_BASE_URL
            r = _get(f"{THREADS_BASE_URL.rstrip('/')}/me",
                     params={"fields": "id,username", "access_token": token})
        elif platform == "linkedin":
            from content_generator.publisher.linkedin import get_access_token
            token = get_access_token()
            if not token:
                return _result(platform, False, "not_configured",
                               "LinkedIn access/refresh credentials missing")
            r = _get("https://api.linkedin.com/v2/userinfo",
                     headers={"Authorization": f"Bearer {token}"})
        elif platform == "youtube":
            cid = os.getenv("YOUTUBE_CLIENT_ID", "")
            secret = os.getenv("YOUTUBE_CLIENT_SECRET", "")
            refresh = os.getenv("YOUTUBE_REFRESH_TOKEN", "")
            if not (cid and secret and refresh):
                return _result(platform, False, "not_configured",
                               "YOUTUBE_CLIENT_ID/SECRET/REFRESH_TOKEN missing")
            import requests
            tok = requests.post("https://oauth2.googleapis.com/token", timeout=15, data={
                "client_id": cid, "client_secret": secret,
                "refresh_token": refresh, "grant_type": "refresh_token"})
            if tok.status_code != 200:
                return _result(platform, False, "auth_failed",
                               f"token refresh HTTP {tok.status_code}")
            access = (tok.json() or {}).get("access_token", "")
            if not access:
                return _result(platform, False, "auth_failed", "no access token returned")
            r = _get("https://www.googleapis.com/youtube/v3/channels",
                     params={"part": "id", "mine": "true"},
                     headers={"Authorization": f"Bearer {access}"})
            if r.status_code == 200 and not (r.json() or {}).get("items"):
                return _result(platform, False, "auth_failed", "no channel for this account")
        else:
            return _result(platform, False, "not_configured", "unknown platform")
    except Exception as exc:  # network etc: hold platform, never crash publish
        logger.warning("[platform-health] %s check error: %s", platform, type(exc).__name__)
        return _result(platform, False, "unreachable", type(exc).__name__)
    if r.status_code == 200:
        return _result(platform, True, "ok", "identity read-back succeeded")
    if r.status_code in (400, 401, 403):
        return _result(platform, False, "auth_failed", f"HTTP {r.status_code} (token expired/invalid?)")
    return _result(platform, False, "unreachable", f"HTTP {r.status_code}")


def verify_all(platforms=PLATFORMS) -> dict:
    return {p: verify_platform(p) for p in platforms}


if __name__ == "__main__":  # workflow_dispatch health check; no posting
    import json
    import sys
    results = verify_all()
    for p, res in results.items():
        print(f"{p}: {'OK' if res['ok'] else 'HELD'} ({res['reason']}) {res['detail']}")
    print(json.dumps(results, indent=2))
    sys.exit(0 if all(r["ok"] for r in results.values()) else 1)
