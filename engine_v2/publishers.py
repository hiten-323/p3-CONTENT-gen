"""Publish interface for the unified engine. Fail-closed by construction.

Rules:
- Dry-run is the default everywhere; live publishing requires explicit
  mode="live" AND a configured adapter AND credentials present in env.
- Threads/YouTube are auth-held by owner choice: adapters refuse before
  any network call, pieces hold as auth_held (never failed).
- Missing credentials/media/config -> held auth_held, never a crash loop,
  never a fake published state.
- A piece becomes published only with a real URL returned by the platform;
  link_verified still requires verify.verify_link to open that URL.
- Credentials are read from env by NAME only; values are never logged,
  stored in state, or included in reports.

Old-engine publisher capabilities were not ported blind: each adapter here
is a small explicit HTTP client that must pass a live test per platform
before the old engine is deleted (see MIGRATION.md). Until then live mode
for a platform stays disabled unless its env is fully configured.
"""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from dataclasses import dataclass

from .state import FailReason, HoldReason, Piece, State

AUTH_HELD = ("threads", "youtube_shorts")

# Env var NAMES each platform needs. Values live only in GitHub secrets.
REQUIRED_ENV = {
    # Names matched 2026-12-21 to old daily.yml secret references (names only).
    "instagram": ("INSTAGRAM_ACCESS_TOKEN", "INSTAGRAM_ACCOUNT_ID"),
    "facebook": ("FACEBOOK_PAGE_ACCESS_TOKEN", "FACEBOOK_PAGE_ID"),
    "linkedin": ("LINKEDIN_ACCESS_TOKEN", "LI_AUTHOR_URN"),
    "threads": ("THREADS_ACCESS_TOKEN", "THREADS_USER_ID"),
    "youtube_shorts": ("YOUTUBE_ACCESS_TOKEN", "YOUTUBE_CHANNEL_ID"),
}


@dataclass(frozen=True)
class PublishResult:
    ok: bool
    url: str = ""
    detail: str = ""


class Publisher:
    """Injectable transport for tests; default does real HTTPS POST JSON."""

    def __init__(self, env: dict | None = None, transport=None,
                 get_transport=None, form_transport=None, sleep=None):
        self.env = dict(os.environ if env is None else env)
        self.transport = transport or self._https_post
        self.get_transport = get_transport or self._https_get
        self.form_transport = form_transport or transport or self._https_post_form
        self.sleep = sleep or (lambda _s: None)

    @staticmethod
    def _https_post(url: str, payload: dict, headers: dict) -> dict:
        req = urllib.request.Request(
            url, data=json.dumps(payload).encode(), method="POST",
            headers={"Content-Type": "application/json", **headers})
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
            return json.loads(resp.read(65536) or b"{}")

    @staticmethod
    def _https_post_form(url: str, payload: dict, headers: dict) -> dict:
        req = urllib.request.Request(
            url, data=urllib.parse.urlencode(payload).encode(), method="POST",
            headers={"Content-Type": "application/x-www-form-urlencoded",
                     **headers})
        with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310
            return json.loads(resp.read(65536) or b"{}")

    @staticmethod
    def _https_get(url: str, params: dict, headers: dict) -> dict:
        full = url + "?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(full, method="GET", headers=headers)
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
            return json.loads(resp.read(65536) or b"{}")

    def missing_env(self, platform: str) -> list[str]:
        return [k for k in REQUIRED_ENV.get(platform, ())
                if not self.env.get(k)]

    def publish(self, piece: Piece, *, mode: str = "dry_run",
                media_url: str = "") -> Piece:
        if piece.state is not State.SCHEDULED:
            return piece
        if mode != "live":
            piece.hold(HoldReason.SHADOW_MODE)
            piece.reason = "shadow_mode:dry_run"
            return piece
        if piece.platform in AUTH_HELD:
            piece.hold(HoldReason.AUTH_HELD)
            piece.reason = "auth_held:owner_choice"
            return piece
        missing = self.missing_env(piece.platform)
        if missing:
            piece.hold(HoldReason.AUTH_HELD)
            piece.reason = "auth_held:missing_env=" + ",".join(missing)
            return piece
        if piece.platform in ("instagram", "facebook", "youtube_shorts") \
                and not media_url.startswith("https://"):
            piece.hold(HoldReason.SAFETY)
            piece.reason = "safety_gate:media_url_required"
            return piece
        try:
            result = self._dispatch(piece, media_url)
        except Exception as exc:  # fail closed, one attempt, no retry loop
            piece.fail(FailReason.PUBLISH_ERROR, type(exc).__name__)
            return piece
        if result.ok and result.url.startswith("https://"):
            piece.url = result.url
            piece.transition(State.PUBLISHED, "published_unverified")
        else:
            piece.fail(FailReason.PUBLISH_ERROR, result.detail or "no_url")
        return piece

    def _dispatch(self, piece: Piece, media_url: str) -> PublishResult:
        """Per-platform API calls. Each needs a live test before cutover."""
        p, env = piece.platform, self.env
        if p == "linkedin":
            data = self.transport(
                "https://api.linkedin.com/v2/ugcPosts",
                {"author": env["LI_AUTHOR_URN"],
                 "lifecycleState": "PUBLISHED",
                 "specificContent": {"com.linkedin.ugc.ShareContent": {
                     "shareCommentary": {"text": piece.text},
                     "shareMediaCategory": "NONE"}},
                 "visibility": {"com.linkedin.ugc.MemberNetworkVisibility":
                                "PUBLIC"}},
                {"Authorization": f"Bearer {env['LINKEDIN_ACCESS_TOKEN']}",
                 "X-Restli-Protocol-Version": "2.0.0"})
            urn = data.get("id", "")
            return PublishResult(bool(urn),
                                 f"https://www.linkedin.com/feed/update/{urn}/"
                                 if urn else "", "linkedin_no_id")
        if p == "instagram":
            return self._publish_instagram(piece, media_url)
        if p == "facebook":
            return self._publish_facebook(piece, media_url)
        return PublishResult(False, "", f"{p}_adapter_not_live_tested")

    # Meta Graph flow ported 2026-12-21 from old publisher code read via
    # GitHub API (meta_graph.py/instagram.py/facebook.py, Graph v24.0).
    # Mock-tested; live proof still requires a watched first run because
    # secret values exist only in GitHub Actions.
    _GRAPH = "https://graph.facebook.com/v24.0"

    @staticmethod
    def _err(data: dict, fallback: str) -> str:
        err = data.get("error") if isinstance(data, dict) else None
        if isinstance(err, dict):
            return str(err.get("message") or fallback)[:200]
        return fallback

    def _publish_instagram(self, piece: Piece, media_url: str) -> PublishResult:
        acct = self.env["INSTAGRAM_ACCOUNT_ID"]
        token = self.env["INSTAGRAM_ACCESS_TOKEN"]
        auth = {"Authorization": f"Bearer {token}"}
        data = self.form_transport(
            f"{self._GRAPH}/{acct}/media",
            {"image_url": media_url, "caption": piece.text,
             "access_token": token}, auth)
        container = str(data.get("id") or "")
        if not container:
            return PublishResult(False, "", self._err(data, "ig_container_failed"))
        # Poll until FINISHED; ERROR/EXPIRED/timeout must not publish.
        for attempt in range(13):
            status_data = self.get_transport(
                f"{self._GRAPH}/{container}",
                {"fields": "status_code,status"}, auth)
            status = str(status_data.get("status_code") or "")
            if status == "FINISHED":
                break
            if status in ("ERROR", "EXPIRED"):
                return PublishResult(False, "", f"ig_container_{status.lower()}")
            if attempt == 12:
                return PublishResult(False, "", "ig_container_timeout")
            self.sleep(5)
        data = self.form_transport(
            f"{self._GRAPH}/{acct}/media_publish",
            {"creation_id": container, "access_token": token}, auth)
        media_id = str(data.get("id") or "")
        if not media_id:
            return PublishResult(False, "", self._err(data, "ig_publish_failed"))
        permalink = ""
        try:
            got = self.get_transport(f"{self._GRAPH}/{media_id}",
                                     {"fields": "permalink"}, auth)
            permalink = str(got.get("permalink") or "")
        except Exception:
            permalink = ""
        return PublishResult(bool(permalink), permalink,
                             "" if permalink else "ig_permalink_missing")

    def _publish_facebook(self, piece: Piece, media_url: str) -> PublishResult:
        page = self.env["FACEBOOK_PAGE_ID"]
        token = self.env["FACEBOOK_PAGE_ACCESS_TOKEN"]
        auth = {"Authorization": f"Bearer {token}"}
        # Resolve a Page-scoped token exactly as old facebook.py did:
        # /me id check, then GET /{page}?fields=access_token.
        try:
            me = self.get_transport(f"{self._GRAPH}/me", {"fields": "id"}, auth)
            if str(me.get("id") or "") != str(page):
                got = self.get_transport(f"{self._GRAPH}/{page}",
                                         {"fields": "access_token"}, auth)
                if got.get("access_token"):
                    token = str(got["access_token"])
                    auth = {"Authorization": f"Bearer {token}"}
        except Exception:
            pass  # fall through with configured token; publish call decides
        data = self.form_transport(
            f"{self._GRAPH}/{page}/photos",
            {"message": piece.text, "url": media_url}, auth)
        post_id = str(data.get("post_id") or data.get("id") or "")
        if not post_id:
            return PublishResult(False, "", self._err(data, "fb_publish_failed"))
        url = f"https://www.facebook.com/{post_id.replace('_', '/posts/')}"
        return PublishResult(True, url, "")
