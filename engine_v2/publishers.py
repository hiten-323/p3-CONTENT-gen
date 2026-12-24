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
import urllib.error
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
        self.diag: list[str] = []

    def _redact(self, text: str) -> str:
        out = str(text or "")
        for k, v in self.env.items():
            if any(tok in k.upper() for tok in ("TOKEN", "SECRET", "KEY", "PASS")) \
                    and isinstance(v, str) and len(v) >= 6:
                out = out.replace(v, "***")
                quoted = urllib.parse.quote(v, safe="")
                if quoted and quoted != v:
                    out = out.replace(quoted, "***")
        return " ".join(out.split())[:200]

    def _exc_detail(self, exc: Exception) -> str:
        if isinstance(exc, urllib.error.HTTPError):
            msg = ""
            try:
                raw = exc.read().decode("utf-8", "replace").strip()
                parsed = json.loads(raw) if raw.startswith("{") else {}
                err = parsed.get("error") if isinstance(parsed, dict) else None
                if isinstance(err, dict):
                    msg = str(err.get("message") or raw)
                else:
                    msg = str(parsed.get("message") or raw)
            except Exception:
                msg = str(getattr(exc, "reason", "") or "")
            cleaned = self._redact(msg)
            return f"HTTP{exc.code}:{cleaned}" if cleaned else f"HTTP{exc.code}"
        return self._redact(type(exc).__name__)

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

    def _linkedin_member_urn(self, token: str, author: str = "") -> str:
        """Resolve a member URN when the configured author URN is rejected."""
        if author.startswith("urn:li:person:"):
            mid = author.split(":", 3)[3].strip()
            if mid.isdigit():
                self.diag.append("li_urn:converted")
                return f"urn:li:member:{mid}"
        try:
            me = self.get_transport(
                "https://api.linkedin.com/v2/me", {},
                {"Authorization": f"Bearer {token}"})
            mid = str(me.get("id") or "").strip()
            if mid.isdigit():
                self.diag.append("li_me:numeric")
                return f"urn:li:member:{mid}"
            self.diag.append("li_me:non_numeric" if mid else "li_me:no_id")
        except Exception as exc:
            self.diag.append(f"li_me:{self._exc_detail(exc)}")
        return ""

    def _instagram_account_id(self, ig_auth: dict) -> str:
        """Resolve IG user ID from token, or the linked IG account on the FB Page."""
        acct = str(self.env.get("INSTAGRAM_ACCOUNT_ID") or "").strip()
        self.diag.append("ig_acct:" + (
            "digits" if acct.isdigit() else "other" if acct else "empty"))
        try:
            me = self.get_transport(
                f"{self._GRAPH}/me", {"fields": "id"}, ig_auth)
            mid = str(me.get("id") or "").strip()
            if mid.isdigit():
                self.diag.append("ig_me:ok")
                return mid
            self.diag.append("ig_me:bad_id")
        except Exception as exc:
            self.diag.append(f"ig_me:{self._exc_detail(exc)}")
        fb_token = str(self.env.get("FACEBOOK_PAGE_ACCESS_TOKEN") or "").strip()
        if not fb_token:
            self.diag.append("fb_ig:no_token")
            return ""
        fb_auth = {"Authorization": f"Bearer {fb_token}"}
        for field in ("instagram_business_account", "instagram_account_id"):
            try:
                accounts = self.get_transport(
                    f"{self._GRAPH}/me/accounts",
                    {"fields": "id," + field}, fb_auth)
                rows = accounts.get("data") if isinstance(accounts, dict) else None
                if isinstance(rows, list):
                    for row in rows:
                        ig_id = str(row.get(field) or "").strip()
                        if ig_id.isdigit():
                            self.diag.append(f"fb_accounts:{field}")
                            return ig_id
                self.diag.append("fb_accounts:none")
            except Exception as exc:
                self.diag.append(f"fb_accounts:{field}:{self._exc_detail(exc)}")
            try:
                page = str(self.env.get("FACEBOOK_PAGE_ID") or "").strip()
                if not page:
                    me = self.get_transport(
                        f"{self._GRAPH}/me", {"fields": "id"}, fb_auth)
                    page = str(me.get("id") or "").strip()
                if page.isdigit():
                    got = self.get_transport(
                        f"{self._GRAPH}/{page}", {"fields": field}, fb_auth)
                    ig_id = str(got.get(field) or "").strip()
                    if ig_id.isdigit():
                        self.diag.append(f"fb_ig:{field}")
                        return ig_id
                    self.diag.append(f"fb_ig:{field}:none")
                else:
                    self.diag.append("fb_page:bad_id")
            except Exception as exc:
                self.diag.append(f"fb_ig:{field}:{self._exc_detail(exc)}")
        return ""

    def _can_refresh_linkedin(self) -> bool:
        return all(self.env.get(k) for k in
                   ("LI_REFRESH_TOKEN", "LI_CLIENT_ID", "LI_CLIENT_SECRET"))

    def _refresh_linkedin_token(self) -> str:
        if not self._can_refresh_linkedin():
            return ""
        data = self.form_transport(
            "https://www.linkedin.com/oauth/v2/accessToken",
            {"grant_type": "refresh_token",
             "refresh_token": self.env["LI_REFRESH_TOKEN"],
             "client_id": self.env["LI_CLIENT_ID"],
             "client_secret": self.env["LI_CLIENT_SECRET"]},
            {},
        )
        token = str(data.get("access_token") or "").strip()
        if token:
            self.env["LINKEDIN_ACCESS_TOKEN"] = token
        return token

    def missing_env(self, platform: str) -> list[str]:
        missing = [k for k in REQUIRED_ENV.get(platform, ())
                   if not self.env.get(k)]
        if platform == "linkedin" and "LINKEDIN_ACCESS_TOKEN" in missing \
                and self._can_refresh_linkedin():
            missing = [k for k in missing if k != "LINKEDIN_ACCESS_TOKEN"]
        if platform == "facebook" and missing == ["FACEBOOK_PAGE_ID"] \
                and self.env.get("FACEBOOK_PAGE_ACCESS_TOKEN"):
            return []
        return missing

    def publish(self, piece: Piece, *, mode: str = "dry_run",
                media_url: str = "") -> Piece:
        self.diag = []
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
            detail = self._exc_detail(exc)
            if self.diag:
                detail += " [" + ";".join(self.diag[-8:]) + "]"
            piece.fail(FailReason.PUBLISH_ERROR, detail)
            return piece
        if result.ok and result.url.startswith("https://"):
            piece.url = result.url
            piece.transition(State.PUBLISHED, "published_unverified")
        else:
            detail = self._redact(result.detail) or "no_url"
            if self.diag:
                detail += " [" + ";".join(self.diag[-8:]) + "]"
            piece.fail(FailReason.PUBLISH_ERROR, detail)
        return piece

    def _dispatch(self, piece: Piece, media_url: str) -> PublishResult:
        """Per-platform API calls."""
        p, env = piece.platform, self.env
        if p == "linkedin":
            token = env.get("LINKEDIN_ACCESS_TOKEN", "")
            if not token:
                token = self._refresh_linkedin_token()
            if not token:
                return PublishResult(False, "", "linkedin_token_missing")
            author = str(env.get("LI_AUTHOR_URN") or "").strip()
            self.diag.append("li_author:" + (
                author.split(":")[2] if author.startswith("urn:li:") else "other"))
            payload = {
                "author": author,
                "lifecycleState": "PUBLISHED",
                "specificContent": {"com.linkedin.ugc.ShareContent": {
                    "shareCommentary": {"text": piece.text},
                    "shareMediaCategory": "NONE"}},
                "visibility": {"com.linkedin.ugc.MemberNetworkVisibility": "PUBLIC"},
            }
            refreshed = False
            author_retried = False
            for _ in range(3):
                payload["author"] = author
                try:
                    data = self.transport(
                        "https://api.linkedin.com/v2/ugcPosts", payload,
                        {"Authorization": f"Bearer {token}",
                         "X-Restli-Protocol-Version": "2.0.0"})
                    break
                except urllib.error.HTTPError as exc:
                    self.diag.append(f"li_post:HTTP{exc.code}")
                    if exc.code == 401 and not refreshed \
                            and self._can_refresh_linkedin():
                        refreshed = True
                        fresh = self._refresh_linkedin_token()
                        if fresh:
                            token = fresh
                            continue
                    if exc.code == 422 and not author_retried:
                        author_retried = True
                        derived = self._linkedin_member_urn(token, author)
                        if derived and derived != author:
                            author = derived
                            continue
                    raise
            else:
                return PublishResult(False, "", "linkedin_no_response")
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
        acct = str(self.env["INSTAGRAM_ACCOUNT_ID"]).strip()
        token = self.env["INSTAGRAM_ACCESS_TOKEN"]
        auth = {"Authorization": f"Bearer {token}"}

        def create_container(account_id: str) -> dict:
            try:
                return self.form_transport(
                    f"{self._GRAPH}/{account_id}/media",
                    {"image_url": media_url, "caption": piece.text,
                     "access_token": token}, auth)
            except urllib.error.HTTPError as exc:
                self.diag.append(f"ig_media_create:HTTP{exc.code}")
                raise

        try:
            data = create_container(acct)
        except urllib.error.HTTPError as exc:
            if exc.code not in (400, 404):
                raise
            resolved = self._instagram_account_id(auth)
            if not resolved or resolved == acct:
                raise
            acct = resolved
            data = create_container(acct)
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
        try:
            data = self.form_transport(
                f"{self._GRAPH}/{acct}/media_publish",
                {"creation_id": container, "access_token": token}, auth)
        except urllib.error.HTTPError as exc:
            self.diag.append(f"ig_media_publish:HTTP{exc.code}")
            raise
        media_id = str(data.get("id") or "")
        if not media_id:
            return PublishResult(False, "", self._err(data, "ig_publish_failed"))
        permalink = ""
        for _ in range(2):
            try:
                got = self.get_transport(f"{self._GRAPH}/{media_id}",
                                         {"fields": "permalink"}, auth)
                permalink = str(got.get("permalink") or "")
                if permalink:
                    break
            except Exception:
                permalink = ""
            self.sleep(2)
        return PublishResult(bool(permalink), permalink,
                             "" if permalink else f"ig_permalink_missing:{media_id}")

    def _publish_facebook(self, piece: Piece, media_url: str) -> PublishResult:
        page = self.env.get("FACEBOOK_PAGE_ID", "").strip()
        token = self.env["FACEBOOK_PAGE_ACCESS_TOKEN"]
        auth = {"Authorization": f"Bearer {token}"}
        # Resolve Page ID and Page-scoped token when missing or user-scoped.
        try:
            me = self.get_transport(f"{self._GRAPH}/me", {"fields": "id"}, auth)
            me_id = str(me.get("id") or "")
            if not page:
                accounts = self.get_transport(
                    f"{self._GRAPH}/me/accounts", {"fields": "id,access_token"}, auth)
                rows = accounts.get("data") if isinstance(accounts, dict) else None
                if isinstance(rows, list) and rows:
                    page = str(rows[0].get("id") or "")
                    if rows[0].get("access_token"):
                        token = str(rows[0]["access_token"])
                        auth = {"Authorization": f"Bearer {token}"}
                elif me_id:
                    page = me_id
            elif me_id != str(page):
                got = self.get_transport(f"{self._GRAPH}/{page}",
                                         {"fields": "access_token"}, auth)
                if got.get("access_token"):
                    token = str(got["access_token"])
                    auth = {"Authorization": f"Bearer {token}"}
        except Exception:
            pass  # fall through with configured token; publish call decides
        if not page:
            return PublishResult(False, "", "facebook_page_id_unresolved")
        data = self.form_transport(
            f"{self._GRAPH}/{page}/photos",
            {"message": piece.text, "url": media_url}, auth)
        post_id = str(data.get("post_id") or data.get("id") or "")
        if not post_id:
            return PublishResult(False, "", self._err(data, "fb_publish_failed"))
        url = f"https://www.facebook.com/{post_id.replace('_', '/posts/')}"
        return PublishResult(True, url, "")
