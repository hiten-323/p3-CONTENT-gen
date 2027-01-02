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

import datetime
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from .state import FailReason, HoldReason, Piece, State

AUTH_HELD = ("threads", "youtube_shorts")


def active_auth_held(env: dict | None = None) -> tuple[str, ...]:
    """Return owner-held platforms unless explicitly enabled in ENABLE_PLATFORMS."""
    raw = str((env or {}).get("ENABLE_PLATFORMS") or "")
    enabled = {x.strip().lower() for x in raw.split(",") if x.strip()}
    return tuple(p for p in AUTH_HELD if p not in enabled)


# Env var NAMES each platform needs. Values live only in GitHub secrets.
REQUIRED_ENV = {
    # Names matched 2026-12-21 to old daily.yml secret references (names only).
    "instagram": ("INSTAGRAM_ACCESS_TOKEN", "INSTAGRAM_ACCOUNT_ID"),
    "facebook": ("FACEBOOK_PAGE_ACCESS_TOKEN", "FACEBOOK_PAGE_ID"),
    "linkedin": ("LINKEDIN_ACCESS_TOKEN", "LI_AUTHOR_URN"),
    "threads": ("THREADS_ACCESS_TOKEN",),
    "youtube_shorts": ("YOUTUBE_ACCESS_TOKEN",),
}


@dataclass(frozen=True)
class PublishResult:
    ok: bool
    url: str = ""
    detail: str = ""


class Publisher:
    """Injectable transport for tests; default does real HTTPS POST JSON."""

    def __init__(self, env: dict | None = None, transport=None,
                 get_transport=None, form_transport=None, sleep=None,
                 bytes_transport=None):
        self.env = dict(os.environ if env is None else env)
        self.transport = transport or self._https_post
        self.get_transport = get_transport or self._https_get
        self.form_transport = form_transport or transport or self._https_post_form
        self.bytes_transport = bytes_transport or self._https_put_bytes
        self.sleep = sleep or time.sleep
        self.diag: list[str] = []
        self._extra_secrets: set[str] = set()

    def _mask(self, value: str) -> str:
        s = str(value or "").strip()
        if len(s) >= 6:
            self._extra_secrets.add(s)
        return s

    def _redact(self, text: str) -> str:
        out = str(text or "")
        for v in list(self.env.values()) + list(self._extra_secrets):
            if isinstance(v, str) and len(v) >= 6 and v.strip():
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
                    codes = [str(err[k]) for k in ("code", "error_subcode")
                             if err.get(k) not in (None, "")]
                    if codes:
                        msg += " [code=" + "/".join(codes) + "]"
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
            data = json.loads(resp.read(65536) or b"{}")
            if isinstance(data, dict):
                if not data.get("id"):
                    restli = resp.headers.get("x-restli-id") or resp.headers.get("X-RestLi-Id") or ""
                    if restli:
                        data["id"] = str(restli).strip()
                loc = resp.headers.get("location") or resp.headers.get("Location") or ""
                if loc and not data.get("location"):
                    data["location"] = str(loc).strip()
            return data

    @staticmethod
    def _https_put_bytes(url: str, raw: bytes, headers: dict) -> dict:
        req = urllib.request.Request(url, data=raw, method="PUT", headers=headers)
        with urllib.request.urlopen(req, timeout=180) as resp:  # noqa: S310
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
            data = json.loads(resp.read(65536) or b"{}")
            if isinstance(data, dict):
                if not data.get("id"):
                    restli = resp.headers.get("x-restli-id") or resp.headers.get("X-RestLi-Id") or ""
                    if restli:
                        data["id"] = str(restli).strip()
                loc = resp.headers.get("location") or resp.headers.get("Location") or ""
                if loc and not data.get("location"):
                    data["location"] = str(loc).strip()
            return data

    @staticmethod
    def _https_put_bytes(url: str, raw: bytes, headers: dict) -> dict:
        req = urllib.request.Request(url, data=raw, method="PUT", headers=headers)
        with urllib.request.urlopen(req, timeout=180) as resp:  # noqa: S310
            return json.loads(resp.read(65536) or b"{}")

    def _linkedin_api_version(self) -> str:
        override = str(self.env.get("LI_API_VERSION") or "").strip()
        if override:
            return override
        today = datetime.date.today()
        prev_month = today.replace(day=1) - datetime.timedelta(days=1)
        return prev_month.strftime("%Y%m")

    def _linkedin_member_urn(self, token: str, author: str = "") -> str:
        """Resolve a member/person URN when the configured author URN is rejected."""
        if author.startswith("urn:li:person:"):
            mid = author.split(":", 3)[3].strip()
            if mid.isdigit():
                self.diag.append("li_urn:converted")
                return f"urn:li:member:{mid}"
        auth_header = {"Authorization": f"Bearer {token}"}
        try:
            me = self.get_transport(
                "https://api.linkedin.com/v2/me", {}, auth_header)
            mid = self._mask(str(me.get("id") or "").strip())
            if mid.isdigit():
                self.diag.append("li_me:numeric")
                return f"urn:li:member:{mid}"
            if mid:
                self.diag.append("li_me:non_numeric")
                return f"urn:li:person:{mid}"
            self.diag.append("li_me:no_id")
        except Exception as exc:
            self.diag.append(f"li_me:{self._exc_detail(exc)}")
        try:
            info = self.get_transport(
                "https://api.linkedin.com/v2/userinfo", {}, auth_header)
            sub = self._mask(str(info.get("sub") or "").strip())
            if sub:
                self.diag.append("li_userinfo:sub")
                return f"urn:li:member:{sub}" if sub.isdigit() else f"urn:li:person:{sub}"
            self.diag.append("li_userinfo:no_sub")
        except Exception as exc:
            self.diag.append(f"li_userinfo:{self._exc_detail(exc)}")
        return ""

    @staticmethod
    def _extract_ig_id(val) -> str:
        if isinstance(val, dict):
            val = val.get("id")
        s = str(val or "").strip()
        return s if s.isdigit() else ""

    def _instagram_account_candidates(self, ig_auth: dict) -> list[tuple[str, str, dict]]:
        """Collect IG Business/User ID candidates without trusting a FB /me ID blindly."""
        acct = str(self.env.get("INSTAGRAM_ACCOUNT_ID") or "").strip()
        ig_token = str(self.env.get("INSTAGRAM_ACCESS_TOKEN") or "").strip()
        self.diag.append("ig_acct:" + (
            "digits" if acct.isdigit() else "other" if acct else "empty"))
        me_id = ""
        try:
            me = self.get_transport(
                f"{self._GRAPH}/me", {"fields": "id"}, ig_auth)
            mid = self._mask(str(me.get("id") or "").strip())
            if mid.isdigit():
                self.diag.append("ig_me:ok")
                me_id = mid
            else:
                self.diag.append("ig_me:bad_id")
        except Exception as exc:
            self.diag.append(f"ig_me:{self._exc_detail(exc)}")

        linked_ids: list[str] = []
        fb_token = str(self.env.get("FACEBOOK_PAGE_ACCESS_TOKEN") or "").strip()
        tokens: list[tuple[str, str, dict]] = [("ig", ig_token, ig_auth)]
        if fb_token and fb_token != ig_token:
            tokens.append(("fb", fb_token, {"Authorization": f"Bearer {fb_token}"}))
        elif not fb_token:
            self.diag.append("fb_ig:no_token")

        page_ids: list[str] = []
        for candidate in (acct, str(self.env.get("FACEBOOK_PAGE_ID") or "").strip()):
            if candidate.isdigit() and candidate not in page_ids:
                page_ids.append(candidate)

        field_specs = (
            "instagram_business_account{id,username},connected_instagram_account{id,username}",
            "instagram_business_account",
            "connected_instagram_account",
            "instagram_account_id",
        )
        field_keys = ("instagram_business_account", "connected_instagram_account", "instagram_account_id")

        def add_linked(ig_id: str) -> None:
            ig_id = self._mask(ig_id)
            if ig_id and ig_id not in linked_ids:
                linked_ids.append(ig_id)

        for tlabel, _tok, auth_hdr in tokens:
            try:
                acct_spec = "id," + field_specs[0]
                accounts = None
                for spec in (acct_spec, "id,instagram_business_account", "id,instagram_account_id"):
                    try:
                        accounts = self.get_transport(
                            f"{self._GRAPH}/me/accounts", {"fields": spec}, auth_hdr)
                        break
                    except urllib.error.HTTPError as exc:
                        if exc.code == 400 and spec != "id,instagram_account_id":
                            continue
                        raise
                rows = accounts.get("data") if isinstance(accounts, dict) else None
                if isinstance(rows, list):
                    ordered = [r for r in rows if isinstance(r, dict) and str(r.get("id") or "") in page_ids]
                    ordered += [r for r in rows if isinstance(r, dict) and r not in ordered]
                    found_here = False
                    for row in ordered:
                        for fk in field_keys:
                            ig_id = self._extract_ig_id(row.get(fk))
                            if ig_id:
                                add_linked(ig_id)
                                self.diag.append(f"{tlabel}_accounts:{fk}")
                                found_here = True
                    if not found_here:
                        self.diag.append(f"{tlabel}_accounts:none")
            except Exception as exc:
                self.diag.append(f"{tlabel}_accounts:{self._exc_detail(exc)}")

            lookup_pages = list(page_ids)
            if tlabel == "fb" and not lookup_pages:
                try:
                    fb_me = self.get_transport(f"{self._GRAPH}/me", {"fields": "id"}, auth_hdr)
                    pid = self._mask(str(fb_me.get("id") or "").strip())
                    if pid.isdigit():
                        lookup_pages.append(pid)
                    else:
                        self.diag.append("fb_page:bad_id")
                except Exception as exc:
                    self.diag.append(f"fb_page:{self._exc_detail(exc)}")

            for pid in lookup_pages:
                for spec in field_specs:
                    try:
                        got = self.get_transport(
                            f"{self._GRAPH}/{pid}", {"fields": spec}, auth_hdr)
                        found_here = False
                        for fk in field_keys:
                            ig_id = self._extract_ig_id(got.get(fk))
                            if ig_id:
                                add_linked(ig_id)
                                self.diag.append(f"{tlabel}_ig:{fk}")
                                found_here = True
                        if found_here:
                            break
                        self.diag.append(f"{tlabel}_ig:{spec}:none")
                        break
                    except urllib.error.HTTPError as exc:
                        if exc.code == 400 and spec != field_specs[-1]:
                            continue
                        self.diag.append(f"{tlabel}_ig:{self._exc_detail(exc)}")
                        break
                    except Exception as exc:
                        self.diag.append(f"{tlabel}_ig:{self._exc_detail(exc)}")
                        break

        out: list[tuple[str, str, dict]] = []
        seen: set[tuple[str, str]] = set()
        for cid in linked_ids:
            if (cid, ig_token) not in seen:
                seen.add((cid, ig_token))
                out.append((cid, ig_token, ig_auth))
        if me_id and (me_id, ig_token) not in seen:
            seen.add((me_id, ig_token))
            out.append((me_id, ig_token, ig_auth))
        if fb_token and fb_token != ig_token:
            fb_auth = {"Authorization": f"Bearer {fb_token}"}
            for cid in linked_ids:
                if (cid, fb_token) not in seen:
                    seen.add((cid, fb_token))
                    out.append((cid, fb_token, fb_auth))
        return out

    def _instagram_account_id(self, ig_auth: dict) -> str:
        """Resolve primary IG user ID from token or linked FB Page."""
        candidates = self._instagram_account_candidates(ig_auth)
        return candidates[0][0] if candidates else ""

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

    def _can_refresh_youtube(self) -> bool:
        return all(self.env.get(k) for k in
                   ("YOUTUBE_REFRESH_TOKEN", "YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET"))

    def _refresh_youtube_token(self) -> str:
        if not self._can_refresh_youtube():
            return ""
        data = self.form_transport(
            "https://oauth2.googleapis.com/token",
            {"grant_type": "refresh_token",
             "refresh_token": self.env["YOUTUBE_REFRESH_TOKEN"],
             "client_id": self.env["YOUTUBE_CLIENT_ID"],
             "client_secret": self.env["YOUTUBE_CLIENT_SECRET"]},
            {},
        )
        token = self._mask(str(data.get("access_token") or "").strip())
        if token:
            self.env["YOUTUBE_ACCESS_TOKEN"] = token
        return token

    def missing_env(self, platform: str) -> list[str]:
        missing = [k for k in REQUIRED_ENV.get(platform, ())
                   if not self.env.get(k)]
        if platform == "linkedin" and "LINKEDIN_ACCESS_TOKEN" in missing \
                and self._can_refresh_linkedin():
            missing = [k for k in missing if k != "LINKEDIN_ACCESS_TOKEN"]
        if platform == "youtube_shorts" and "YOUTUBE_ACCESS_TOKEN" in missing \
                and self._can_refresh_youtube():
            missing = [k for k in missing if k != "YOUTUBE_ACCESS_TOKEN"]
        if platform == "facebook" and missing == ["FACEBOOK_PAGE_ID"] \
                and self.env.get("FACEBOOK_PAGE_ACCESS_TOKEN"):
            return []
        return missing

    def publish(self, piece: Piece, *, mode: str = "dry_run",
                media_url: str = "", video_path: str = "") -> Piece:
        self.diag = []
        if piece.state is not State.SCHEDULED:
            return piece
        if mode != "live":
            piece.hold(HoldReason.SHADOW_MODE)
            piece.reason = "shadow_mode:dry_run"
            return piece
        if piece.platform in active_auth_held(self.env):
            piece.hold(HoldReason.AUTH_HELD)
            piece.reason = "auth_held:owner_choice"
            return piece
        missing = self.missing_env(piece.platform)
        if missing:
            piece.hold(HoldReason.AUTH_HELD)
            piece.reason = "auth_held:missing_env=" + ",".join(missing)
            return piece
        if piece.platform in ("instagram", "facebook") \
                and not media_url.startswith("https://"):
            piece.hold(HoldReason.SAFETY)
            piece.reason = "safety_gate:media_url_required"
            return piece
        try:
            result = self._dispatch(piece, media_url, video_path=video_path)
        except Exception as exc:  # fail closed, one attempt, no retry loop
            detail = self._exc_detail(exc)
            if self.diag:
                detail += " [" + ";".join(self.diag[-8:]) + "]"
            if piece.platform == "threads" and "HTTP401" in detail:
                # Invalid/expired credential is an auth hold, like a missing
                # one: it must not fail the whole daily run when the other
                # platforms publish. Report/watchdog still surface the hold.
                piece.hold(HoldReason.AUTH_HELD)
                piece.reason = "auth_held:invalid_token:" + detail
                return piece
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

    def _dispatch(self, piece: Piece, media_url: str, *,
                  video_path: str = "") -> PublishResult:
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
            li_version = self._linkedin_api_version()
            refreshed = False
            author_retried = False
            ugc_author_retried = False
            use_ugc_fallback = False
            for _ in range(6):
                if use_ugc_fallback:
                    endpoint = "https://api.linkedin.com/v2/ugcPosts"
                    headers = {
                        "Authorization": f"Bearer {token}",
                        "X-Restli-Protocol-Version": "2.0.0",
                    }
                    payload = {
                        "author": author,
                        "lifecycleState": "PUBLISHED",
                        "specificContent": {"com.linkedin.ugc.ShareContent": {
                            "shareCommentary": {"text": piece.text},
                            "shareMediaCategory": "NONE"}},
                        "visibility": {"com.linkedin.ugc.MemberNetworkVisibility": "PUBLIC"},
                    }
                else:
                    endpoint = "https://api.linkedin.com/rest/posts"
                    headers = {
                        "Authorization": f"Bearer {token}",
                        "LinkedIn-Version": li_version,
                        "X-Restli-Protocol-Version": "2.0.0",
                    }
                    payload = {
                        "author": author,
                        "commentary": piece.text,
                        "visibility": "PUBLIC",
                        "distribution": {
                            "feedDistribution": "MAIN_FEED",
                            "targetEntities": [],
                            "thirdPartyDistributionChannels": [],
                        },
                        "lifecycleState": "PUBLISHED",
                        "isReshareDisabledByAuthor": False,
                    }
                try:
                    data = self.transport(endpoint, payload, headers)
                    break
                except urllib.error.HTTPError as exc:
                    tag = "li_ugc" if use_ugc_fallback else "li_rest"
                    self.diag.append(f"{tag}:HTTP{exc.code}")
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
                    if exc.code in (403, 422) and not refreshed \
                            and self._can_refresh_linkedin():
                        refreshed = True
                        fresh = self._refresh_linkedin_token()
                        if fresh and fresh != token:
                            token = fresh
                            use_ugc_fallback = False
                            author_retried = False
                            ugc_author_retried = False
                            continue
                    if not use_ugc_fallback and exc.code in (403, 404, 422, 426):
                        use_ugc_fallback = True
                        continue
                    if use_ugc_fallback and exc.code in (403, 422) \
                            and not ugc_author_retried:
                        ugc_author_retried = True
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
        if p == "threads":
            return self._publish_threads(piece, media_url)
        if p == "youtube_shorts":
            return self._publish_youtube_shorts(piece, video_path)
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

        def create_container(account_id: str, tok: str, auth_hdr: dict) -> dict:
            try:
                return self.form_transport(
                    f"{self._GRAPH}/{account_id}/media",
                    {"image_url": media_url, "caption": piece.text,
                     "access_token": tok}, auth_hdr)
            except urllib.error.HTTPError as exc:
                self.diag.append(f"ig_media_create:HTTP{exc.code}")
                raise

        try:
            data = create_container(acct, token, auth)
        except urllib.error.HTTPError as exc:
            if exc.code not in (400, 404):
                raise
            candidates = [
                c for c in self._instagram_account_candidates(auth)
                if not (c[0] == acct and c[1] == token)
            ]
            if not candidates:
                raise
            last_exc = exc
            data = {}
            for cand_id, cand_tok, cand_auth in candidates:
                try:
                    data = create_container(cand_id, cand_tok, cand_auth)
                    acct, token, auth = cand_id, cand_tok, cand_auth
                    break
                except urllib.error.HTTPError as cand_exc:
                    if cand_exc.code not in (400, 403, 404):
                        raise
                    last_exc = cand_exc
            else:
                raise last_exc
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

    _THREADS = "https://graph.threads.net/v1.0"

    def _publish_threads(self, piece: Piece, media_url: str) -> PublishResult:
        token = str(self.env["THREADS_ACCESS_TOKEN"]).strip().strip('"').strip("'")
        auth = {"Authorization": f"Bearer {token}"}
        env_user_id = self._mask(str(self.env.get("THREADS_USER_ID") or "").strip())

        def resolve_me() -> str:
            try:
                me = self.get_transport(f"{self._THREADS}/me", {"fields": "id"}, auth)
                return self._mask(str(me.get("id") or "").strip())
            except Exception as exc:
                self.diag.append(f"th_me:{self._exc_detail(exc)}")
                return ""

        # The token's own /me id is authoritative. A stale THREADS_USER_ID
        # made the first container create fail HTTP400 "The requested
        # resource does not exist" on 2027-01-01/02, and the retry's
        # container then raced the status poll (same 400), failing the
        # piece until a later run. Resolve /me first; env id is fallback.
        user_id = resolve_me() or env_user_id
        if not user_id:
            return PublishResult(False, "", "threads_user_id_unresolved")
        if env_user_id and env_user_id != user_id:
            self.diag.append("th_user_id:env_mismatch_me_used")

        def create_container(*, allow_image: bool) -> dict:
            payload = {"access_token": token, "text": piece.text[:500]}
            if allow_image and media_url.startswith("https://"):
                payload["media_type"] = "IMAGE"
                payload["image_url"] = media_url
            else:
                payload["media_type"] = "TEXT"
            # A 400/404 here created nothing, so retrying is safe; Meta
            # intermittently answers "resource does not exist" for a
            # container create that succeeds seconds later.
            for attempt in range(3):
                try:
                    return self.form_transport(
                        f"{self._THREADS}/{urllib.parse.quote(user_id, safe='')}/threads",
                        payload, auth)
                except urllib.error.HTTPError as exc:
                    self.diag.append(f"th_create:HTTP{exc.code}")
                    if exc.code not in (400, 404) or attempt == 2:
                        raise
                    self.sleep(5 * (attempt + 1))

        use_image = media_url.startswith("https://")
        try:
            data = create_container(allow_image=use_image)
        except urllib.error.HTTPError as exc:
            if exc.code not in (400, 404) or not use_image:
                raise
            # Image container refused repeatedly: fall back to text so
            # the day still gets its Threads post.
            self.diag.append("th_create:image_fallback_text")
            data = create_container(allow_image=False)
        container = str(data.get("id") or "")
        if not container:
            return PublishResult(False, "", self._err(data, "threads_container_failed"))
        for attempt in range(20):
            try:
                status_data = self.get_transport(
                    f"{self._THREADS}/{urllib.parse.quote(container, safe='')}",
                    {"fields": "status,error_message"}, auth)
            except urllib.error.HTTPError as exc:
                # Fresh containers are not always readable immediately;
                # a transient 400/404/5xx is "not ready", not failure.
                if exc.code not in (400, 404, 500, 502, 503):
                    raise
                self.diag.append(f"th_status:HTTP{exc.code}")
                status_data = {}
            status = str(status_data.get("status") or "").upper()
            if status in ("FINISHED", "PUBLISHED"):
                break
            if status in ("ERROR", "EXPIRED"):
                return PublishResult(False, "", f"threads_container_{status.lower()}")
            if attempt == 19:
                return PublishResult(False, "", "threads_container_timeout")
            self.sleep(3)
        pub_data = {}
        for attempt in range(3):
            try:
                pub_data = self.form_transport(
                    f"{self._THREADS}/{urllib.parse.quote(user_id, safe='')}/threads_publish",
                    {"creation_id": container, "access_token": token}, auth)
                break
            except urllib.error.HTTPError as exc:
                self.diag.append(f"th_publish:HTTP{exc.code}")
                if exc.code not in (400, 404) or attempt == 2:
                    raise
                self.sleep(5 * (attempt + 1))
        post_id = str(pub_data.get("id") or "")
        if not post_id:
            return PublishResult(False, "", self._err(pub_data, "threads_publish_failed"))
        permalink = ""
        for _ in range(2):
            try:
                got = self.get_transport(
                    f"{self._THREADS}/{urllib.parse.quote(post_id, safe='')}",
                    {"fields": "permalink"}, auth)
                permalink = str(got.get("permalink") or "").strip()
                if permalink:
                    break
            except Exception:
                permalink = ""
            self.sleep(2)
        return PublishResult(bool(permalink), permalink,
                             "" if permalink else f"threads_permalink_missing:{post_id}")

    _YT_UPLOAD = "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status"

    def _publish_youtube_shorts(self, piece: Piece, video_path: str = "") -> PublishResult:
        from pathlib import Path
        vp = Path(video_path or str(self.env.get("YOUTUBE_VIDEO_PATH") or ""))
        if not vp.is_file() or vp.stat().st_size <= 0:
            return PublishResult(False, "", "youtube_video_missing")
        raw = vp.read_bytes()
        token = self._mask(str(self.env.get("YOUTUBE_ACCESS_TOKEN") or "").strip())
        if not token:
            token = self._refresh_youtube_token()
        if not token:
            return PublishResult(False, "", "youtube_token_missing")

        lines = [ln.strip() for ln in piece.text.splitlines() if ln.strip()]
        title = (lines[0] if lines else "Purity Beans")[:100]
        desc = piece.text.strip()
        if "#shorts" not in desc.lower():
            desc = f"{desc}\n\n#Shorts"
        metadata = {
            "snippet": {
                "title": title,
                "description": desc[:5000],
                "tags": ["PurityBeans", "PureCoffee", "InstantCoffee", "Shorts"],
                "categoryId": "22",
            },
            "status": {
                "privacyStatus": "public",
                "selfDeclaredMadeForKids": False,
            },
        }
        refreshed = False
        init_data: dict = {}
        for _ in range(2):
            headers = {
                "Authorization": f"Bearer {token}",
                "X-Upload-Content-Type": "video/mp4",
                "X-Upload-Content-Length": str(len(raw)),
            }
            try:
                init_data = self.transport(self._YT_UPLOAD, metadata, headers)
                break
            except urllib.error.HTTPError as exc:
                self.diag.append(f"yt_init:HTTP{exc.code}")
                if exc.code == 401 and not refreshed and self._can_refresh_youtube():
                    refreshed = True
                    fresh = self._refresh_youtube_token()
                    if fresh:
                        token = fresh
                        continue
                raise
        upload_url = str(init_data.get("location") or init_data.get("upload_url") or "").strip()
        if not upload_url:
            return PublishResult(False, "", self._err(init_data, "youtube_upload_url_missing"))
        up_data = self.bytes_transport(
            upload_url,
            raw,
            {"Authorization": f"Bearer {token}",
             "Content-Type": "video/mp4",
             "Content-Length": str(len(raw))},
        )
        video_id = str((up_data or {}).get("id") or "").strip()
        if not video_id:
            return PublishResult(False, "", self._err(up_data or {}, "youtube_upload_no_id"))
        return PublishResult(True, f"https://www.youtube.com/shorts/{video_id}", "")
