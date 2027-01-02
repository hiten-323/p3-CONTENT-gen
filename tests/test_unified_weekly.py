"""Unified engine: weekly planner + publish interface contracts."""
from datetime import date

from engine_v2.core import ShadowEngine
from engine_v2.ideas import fallback_idea
from engine_v2.publishers import Publisher
from engine_v2.state import State
from engine_v2.weekly import (build_week_packs, learning_status, plan_week,
                              weekly_report)

START = date(2026, 12, 21)  # Monday


def test_week_plan_seven_days_all_platforms():
    plans = plan_week(START)
    assert len(plans) == 7
    for plan in plans:
        assert set(plan.slots) == {"instagram", "facebook", "threads",
                                   "youtube_shorts", "linkedin"}
        assert "threads" in plan.held_platforms
        assert "youtube_shorts" in plan.held_platforms
    hooks = [p.idea.hook for p in plans if p.idea]
    assert len(hooks) == len(set(hooks))  # no repeat inside the week


def test_week_packs_dry_run_never_publishes():
    packs = build_week_packs(START, pause_config={"paused": False}, env={})
    assert packs
    for pack in packs:
        for piece in pack.pieces.values():
            assert piece.state in (State.SCHEDULED, State.HELD)
        assert pack.pieces["threads"].state is State.HELD
        assert pack.pieces["youtube_shorts"].state is State.HELD
    assert "weekly" in weekly_report(packs)


def test_kill_switch_holds_whole_week():
    packs = build_week_packs(START, pause_config={"paused": True}, env={})
    for pack in packs:
        assert all(p.state is State.HELD for p in pack.pieces.values())


def _scheduled(platform="linkedin"):
    engine = ShadowEngine()
    pack = engine.build_pack(START, fallback_idea(START),
                             pause_config={"paused": False}, env={},
                             platform_health={"threads": "auth_held",
                                              "youtube_shorts": "auth_held"})
    return pack.pieces[platform]


def test_dry_run_default_holds_not_publishes():
    piece = _scheduled()
    Publisher(env={}).publish(piece)  # no mode -> dry_run
    assert piece.state is State.HELD and "dry_run" in piece.reason


def test_live_missing_env_holds_auth_not_failed():
    piece = _scheduled()
    Publisher(env={}).publish(piece, mode="live")
    assert piece.state is State.HELD
    assert "missing_env" in piece.reason


def test_live_auth_held_platforms_refuse_before_network():
    calls = []
    pub = Publisher(env={"THREADS_ACCESS_TOKEN": "x", "THREADS_USER_ID": "y"},
                    transport=lambda *a: calls.append(a) or {})
    engine = ShadowEngine()
    pack = engine.build_pack(START, fallback_idea(START),
                             pause_config={"paused": False}, env={})
    piece = pack.pieces["threads"]
    if piece.state is State.SCHEDULED:
        pub.publish(piece, mode="live")
        assert piece.state is State.HELD
        assert "owner_choice" in piece.reason
    assert calls == []


def test_live_linkedin_mock_publishes_unverified_then_no_fake_verify():
    piece = _scheduled("linkedin")
    env = {"LINKEDIN_ACCESS_TOKEN": "t", "LI_AUTHOR_URN": "urn:li:person:x"}
    pub = Publisher(env=env,
                    transport=lambda url, payload, headers: {"id": "urn:li:share:1"})
    pub.publish(piece, mode="live")
    assert piece.state is State.PUBLISHED
    assert piece.web_verified is False  # until link actually opened/checked
    assert piece.url.startswith("https://www.linkedin.com/")


def test_live_transport_error_fails_closed_once():
    piece = _scheduled("linkedin")
    env = {"LINKEDIN_ACCESS_TOKEN": "t", "LI_AUTHOR_URN": "urn:li:person:x"}
    def boom(*a):
        raise RuntimeError("down")
    Publisher(env=env, transport=boom).publish(piece, mode="live")
    assert piece.state is State.FAILED


def test_learning_collect_only_below_threshold():
    samples = [{"reach": 500, "state": "published"}] * 5
    status = learning_status(samples)
    assert status["may_steer_generation"] is False
    assert status["mode"] == "collect_only"
    many = [{"reach": 500, "state": "published"}] * 30
    assert learning_status(many)["may_steer_generation"] is True


def test_live_instagram_graph_flow_mock():
    piece = _scheduled("instagram")
    calls = []
    def form(url, payload, headers):
        calls.append(("POST", url, payload))
        if url.endswith("/media"):
            return {"id": "container1"}
        if url.endswith("/media_publish"):
            return {"id": "media1"}
        return {}
    def get(url, params, headers):
        calls.append(("GET", url, params))
        if params.get("fields") == "permalink":
            return {"permalink": "https://www.instagram.com/p/ABC/"}
        return {"status_code": "FINISHED"}
    env = {"INSTAGRAM_ACCESS_TOKEN": "t", "INSTAGRAM_ACCOUNT_ID": "123"}
    Publisher(env=env, form_transport=form, get_transport=get).publish(
        piece, mode="live", media_url="https://example.com/jar.jpg")
    assert piece.state is State.PUBLISHED
    assert piece.url == "https://www.instagram.com/p/ABC/"
    assert piece.web_verified is False
    assert [c[1].rsplit("/", 1)[-1] for c in calls] == [
        "media", "container1", "media_publish", "media1"]


def test_live_instagram_container_error_never_publishes():
    piece = _scheduled("instagram")
    env = {"INSTAGRAM_ACCESS_TOKEN": "t", "INSTAGRAM_ACCOUNT_ID": "123"}
    pub = Publisher(env=env,
                    form_transport=lambda *a: {"id": "c1"},
                    get_transport=lambda *a: {"status_code": "ERROR"})
    pub.publish(piece, mode="live", media_url="https://example.com/jar.jpg")
    assert piece.state is State.FAILED
    assert "ig_container_error" in piece.reason


def test_live_facebook_graph_flow_mock_resolves_page_token():
    piece = _scheduled("facebook")
    calls = []
    def form(url, payload, headers):
        calls.append((url, payload, headers))
        return {"post_id": "111_222"}
    def get(url, params, headers):
        if url.endswith("/me"):
            return {"id": "999"}
        return {"access_token": "page-token"}
    env = {"FACEBOOK_PAGE_ACCESS_TOKEN": "user-token",
           "FACEBOOK_PAGE_ID": "111"}
    Publisher(env=env, form_transport=form, get_transport=get).publish(
        piece, mode="live", media_url="https://example.com/jar.jpg")
    assert piece.state is State.PUBLISHED
    assert piece.url == "https://www.facebook.com/111/posts/222"
    assert calls[0][0].endswith("/111/photos")
    assert calls[0][2]["Authorization"] == "Bearer page-token"


def test_daily_cli_saves_state_and_report(tmp_path, monkeypatch):
    from engine_v2.cli import main
    from engine_v2.persistence import StateStore
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("ENABLE_PLATFORMS", raising=False)
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "publishing_pause.json").write_text('{"paused": false}')
    state_dir = tmp_path / "state"
    monkeypatch.setenv("ENGINE_ALLOW_FRESH_STATE", "1"); assert main(["daily", "--date", "2026-12-22", "--live",
                 "--state-dir", str(state_dir)]) == 0
    state = StateStore(state_dir).load()
    record = state["days"]["2026-12-22"]
    assert record["idea"]["hook"]
    assert record["mode"] == "live"
    assert set(record["pieces"]) == {"instagram", "facebook", "threads",
                                     "youtube_shorts", "linkedin"}
    assert record["pieces"]["threads"]["reason"] == "auth_held"
    assert (state_dir / "reports" / "2026-12-22.md").is_file()
    assert state["history"][0]["day"] == "2026-12-22"


def test_live_http_error_detail_redacts_secrets():
    import io
    import urllib.error
    piece = _scheduled("linkedin")
    env = {"LINKEDIN_ACCESS_TOKEN": "super_secret_tok", "LI_AUTHOR_URN": "urn:li:person:x"}

    def boom(*_a):
        raise urllib.error.HTTPError(
            "https://api.linkedin.com/v2/ugcPosts", 401, "Unauthorized", {},
            io.BytesIO(b'{"message": "Invalid token super_secret_tok"}'),
        )

    Publisher(env=env, transport=boom).publish(piece, mode="live")
    assert piece.state is State.FAILED
    assert "HTTP401:" in piece.reason
    assert "super_secret_tok" not in piece.reason
    assert "***" in piece.reason


def test_live_threads_invalid_token_holds_auth_not_failed():
    import io
    import urllib.error
    piece = _scheduled("threads")
    piece.state = State.GENERATED
    piece.transition(State.SAFETY_CHECKED)
    piece.transition(State.SCHEDULED)
    env = {"THREADS_ACCESS_TOKEN": " bad_tok ", "THREADS_USER_ID": "123",
           "ENABLE_PLATFORMS": "threads"}

    def boom(*_a):
        raise urllib.error.HTTPError(
            "https://graph.threads.net/v1.0/123/threads", 401, "Unauthorized", {},
            io.BytesIO(b'{"error": {"message": "Invalid OAuth access token"}}'),
        )

    Publisher(env=env, form_transport=boom).publish(
        piece, mode="live", media_url="https://example.com/x.jpg")
    assert piece.state is State.HELD
    assert piece.reason.startswith("auth_held:invalid_token:HTTP401")
    assert "bad_tok" not in piece.reason


def test_live_error_detail_redacts_secret_sourced_ids_and_urns():
    import io
    import urllib.error
    piece = _scheduled("linkedin")
    env = {
        "LINKEDIN_ACCESS_TOKEN": "super_secret_tok",
        "LI_AUTHOR_URN": "urn:li:person:1y554Enr4U",
    }

    def boom(*_a):
        raise urllib.error.HTTPError(
            "https://api.linkedin.com/v2/ugcPosts", 422, "Unprocessable Entity", {},
            io.BytesIO(b'{"message": "author urn:li:person:1y554Enr4U does not match"}'),
        )

    Publisher(env=env, transport=boom).publish(piece, mode="live")
    assert piece.state is State.FAILED
    assert "1y554Enr4U" not in piece.reason
    assert "super_secret_tok" not in piece.reason
    assert "***" in piece.reason


def test_live_linkedin_refreshes_on_401():
    import io
    import urllib.error
    piece = _scheduled("linkedin")
    env = {
        "LINKEDIN_ACCESS_TOKEN": "expired_tok",
        "LI_AUTHOR_URN": "urn:li:person:x",
        "LI_REFRESH_TOKEN": "ref_tok",
        "LI_CLIENT_ID": "cid",
        "LI_CLIENT_SECRET": "csec",
    }
    posts = []

    def post(url, payload, headers):
        posts.append(headers.get("Authorization"))
        if len(posts) == 1:
            raise urllib.error.HTTPError(url, 401, "Unauthorized", {}, io.BytesIO(b'{}'))
        return {"id": "urn:li:share:99"}

    def form(url, payload, headers):
        assert payload["grant_type"] == "refresh_token"
        return {"access_token": "fresh_tok"}

    Publisher(env=env, transport=post, form_transport=form).publish(piece, mode="live")
    assert piece.state is State.PUBLISHED
    assert posts == ["Bearer expired_tok", "Bearer fresh_tok"]


def test_live_facebook_resolves_missing_page_id_from_me_accounts():
    piece = _scheduled("facebook")
    calls = []

    def get(url, params, headers):
        if url.endswith("/me"):
            return {"id": "user1"}
        if url.endswith("/me/accounts"):
            return {"data": [{"id": "page777", "access_token": "pgtok"}]}
        return {}

    def form(url, payload, headers):
        calls.append((url, headers["Authorization"]))
        return {"post_id": "page777_888"}

    env = {"FACEBOOK_PAGE_ACCESS_TOKEN": "usertok"}
    pub = Publisher(env=env, form_transport=form, get_transport=get)
    assert pub.missing_env("facebook") == []
    pub.publish(piece, mode="live", media_url="https://example.com/jar.jpg")
    assert piece.state is State.PUBLISHED
    assert piece.url == "https://www.facebook.com/page777/posts/888"
    assert calls == [("https://graph.facebook.com/v24.0/page777/photos", "Bearer pgtok")]


def test_live_instagram_resolves_account_id_on_400():
    import io
    import urllib.error
    piece = _scheduled("instagram")
    calls = []

    seen_params = []

    def get(url, params, headers):
        seen_params.append(params)
        if url.endswith("/me"):
            return {"id": "17841400000012345"}
        if url.endswith("/ig_container"):
            return {"status_code": "FINISHED"}
        if url.endswith("/ig_media_1"):
            return {"permalink": "https://www.instagram.com/p/ABC123/"}
        return {}

    def form(url, payload, headers):
        calls.append(url)
        if "/stale_acct/media" in url:
            raise urllib.error.HTTPError(
                url, 400, "Bad Request", {},
                io.BytesIO(b'{"error": {"message": "Unsupported post request."}}'))
        if url.endswith("/17841400000012345/media"):
            return {"id": "ig_container"}
        if url.endswith("/17841400000012345/media_publish"):
            return {"id": "ig_media_1"}
        return {}

    env = {"INSTAGRAM_ACCESS_TOKEN": "igtok", "INSTAGRAM_ACCOUNT_ID": "stale_acct"}
    pub = Publisher(env=env, form_transport=form, get_transport=get)
    pub.publish(piece, mode="live", media_url="https://example.com/jar.jpg")
    assert piece.state is State.PUBLISHED
    assert piece.url == "https://www.instagram.com/p/ABC123/"
    assert calls[-2:] == [
        "https://graph.facebook.com/v24.0/17841400000012345/media",
        "https://graph.facebook.com/v24.0/17841400000012345/media_publish",
    ]
    assert seen_params[0] == {"fields": "id"}


def test_live_instagram_resolves_ig_business_account_from_page():
    import io
    import urllib.error
    piece = _scheduled("instagram")

    def get(url, params, headers):
        if url.endswith("/me") and headers["Authorization"] == "Bearer igtok":
            raise urllib.error.HTTPError(
                url, 400, "Bad Request", {},
                io.BytesIO(b'{"error": {"message": "cannot_access_user_username_field"}}'))
        if url.endswith("/me/accounts"):
            raise urllib.error.HTTPError(
                url, 400, "Bad Request", {},
                io.BytesIO(b'{"error": {"message": "Tried accessing nonexisting field"}}'))
        if url.endswith("/61569670577224"):
            return {"instagram_business_account": "178414999999"}
        if url.endswith("/ig_container2"):
            return {"status_code": "FINISHED"}
        if url.endswith("/ig_media_2"):
            return {"permalink": "https://www.instagram.com/p/XYZ789/"}
        return {}

    def form(url, payload, headers):
        if "/stale_acct/media" in url:
            raise urllib.error.HTTPError(
                url, 400, "Bad Request", {},
                io.BytesIO(b'{"error": {"message": "Unsupported post request."}}'))
        if url.endswith("/178414999999/media"):
            return {"id": "ig_container2"}
        if url.endswith("/178414999999/media_publish"):
            return {"id": "ig_media_2"}
        return {}

    env = {"INSTAGRAM_ACCESS_TOKEN": "igtok",
           "INSTAGRAM_ACCOUNT_ID": "stale_acct",
           "FACEBOOK_PAGE_ACCESS_TOKEN": "fbtok",
           "FACEBOOK_PAGE_ID": "61569670577224"}
    pub = Publisher(env=env, form_transport=form, get_transport=get)
    pub.publish(piece, mode="live", media_url="https://example.com/jar.jpg")
    assert piece.state is State.PUBLISHED
    assert piece.url == "https://www.instagram.com/p/XYZ789/"


def test_live_linkedin_converts_numeric_person_urn_on_422():
    import io
    import urllib.error
    piece = _scheduled("linkedin")
    authors = []

    def post(url, payload, headers):
        authors.append(payload["author"])
        if len(authors) == 1:
            raise urllib.error.HTTPError(
                url, 422, "Unprocessable Entity", {},
                io.BytesIO(b'{"message": "author does not match urn:li:member"}'),
            )
        return {"id": "urn:li:share:9999"}

    def forbidden_get(*_a, **_kw):
        raise AssertionError("/v2/me should not be needed for numeric person URN")

    env = {"LINKEDIN_ACCESS_TOKEN": "litok", "LI_AUTHOR_URN": "urn:li:person:1234567"}
    pub = Publisher(env=env, transport=post, get_transport=forbidden_get)
    pub.publish(piece, mode="live")
    assert piece.state is State.PUBLISHED
    assert piece.url == "https://www.linkedin.com/feed/update/urn:li:share:9999/"
    assert authors == ["urn:li:person:1234567", "urn:li:member:1234567"]


def test_live_linkedin_resolves_member_urn_on_422():
    import io
    import urllib.error
    piece = _scheduled("linkedin")
    authors = []

    def post(url, payload, headers):
        authors.append(payload["author"])
        if len(authors) == 1:
            raise urllib.error.HTTPError(
                url, 422, "Unprocessable Entity", {},
                io.BytesIO(b'{"message": "author does not match urn:li:member"}'),
            )
        return {"id": "urn:li:share:4242"}

    env = {"LINKEDIN_ACCESS_TOKEN": "litok", "LI_AUTHOR_URN": "urn:li:person:old"}
    pub = Publisher(
        env=env, transport=post,
        get_transport=lambda url, params, headers: {"id": "98765"},
    )
    pub.publish(piece, mode="live")
    assert piece.state is State.PUBLISHED
    assert piece.url == "https://www.linkedin.com/feed/update/urn:li:share:4242/"
    assert authors == ["urn:li:person:old", "urn:li:member:98765"]


def test_cli_partial_retry_never_double_posts_and_verifies_links(tmp_path, monkeypatch):
    from engine_v2 import cli
    from engine_v2.http_checker import LinkCheck
    from engine_v2.persistence import StateStore
    from engine_v2.state import FailReason

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ENGINE_ALLOW_FRESH_STATE", "1")  # genuine first run
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "publishing_pause.json").write_text('{"paused": false}')
    state_dir = tmp_path / "state"
    posted = []
    attempts = {"instagram": 0}

    class FakePub:
        def __init__(self, env=None):
            self.calls = 0

        def publish(self, piece, *, mode="dry_run", media_url=""):
            if piece.state is not State.SCHEDULED:
                return piece
            posted.append(piece.platform)
            attempts[piece.platform] = attempts.get(piece.platform, 0) + 1
            if piece.platform == "linkedin":
                piece.url = "https://www.linkedin.com/feed/update/urn:li:share:1/"
                piece.transition(State.PUBLISHED, "published_unverified")
            elif piece.platform == "instagram" and attempts["instagram"] == 1:
                piece.fail(FailReason.PUBLISH_ERROR, "HTTP500:temp")
            else:
                piece.url = f"https://www.{piece.platform}.com/p/123/"
                piece.transition(State.PUBLISHED, "published_unverified")
            return piece

    def fake_check(platform, url):
        if platform == "linkedin":
            return LinkCheck("web_verified", url, 200, "http_ok_allowlisted_host")
        return LinkCheck("unreachable", url, 403, "http_403_cannot_verify")

    monkeypatch.setattr(cli, "Publisher", FakePub)
    monkeypatch.setattr(cli, "resolve_media_url", lambda *a, **k: "https://cdn.shopify.com/s/files/1/0712/6315/8459/files/pb12.webp?width=1024")
    monkeypatch.setattr(cli, "check_link", fake_check)

    # First live run: instagram fails -> exit 1; linkedin reaches link_verified; facebook published_unverified (403 wall)
    rc1 = cli.main(["daily", "--date", "2026-12-23", "--live", "--state-dir", str(state_dir)])
    assert rc1 == 1
    st1 = StateStore(state_dir).load()["days"]["2026-12-23"]["pieces"]
    assert st1["linkedin"]["state"] == "link_verified"
    assert st1["linkedin"]["web_verified"] is True
    assert st1["facebook"]["state"] == "published"
    assert st1["facebook"]["web_verified"] is False
    assert st1["instagram"]["state"] == "failed"

    # Second live run: only retries instagram; never re-posts linkedin/facebook -> exit 0
    posted.clear()
    rc2 = cli.main(["daily", "--date", "2026-12-23", "--live", "--state-dir", str(state_dir)])
    assert rc2 == 0
    assert posted == ["instagram"]
    st2 = StateStore(state_dir).load()["days"]["2026-12-23"]["pieces"]
    assert st2["instagram"]["state"] == "published"


def test_cli_uses_research_seeds_before_fallback(tmp_path, monkeypatch):
    import json
    from engine_v2 import cli
    from engine_v2.persistence import StateStore

    monkeypatch.chdir(tmp_path)
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "publishing_pause.json").write_text('{"paused": false}')
    (tmp_path / "config" / "research_seeds.json").write_text(json.dumps({
        "version": 1,
        "seeds": [{
            "topic": "label check",
            "angle": "Ultra Blend puts 80% Arabica and 20% chicory right on front.",
            "body": "Bold is pure instant agglomerated coffee and Purica is freeze-dried gourmet Arabica.",
            "source": "https://p3online.in",
            "observed_at": "2026-12-22",
        }],
    }))
    state_dir = tmp_path / "state"
    # Thursday: Wednesday is the weekly honest-review format day.
    monkeypatch.setenv("ENGINE_ALLOW_FRESH_STATE", "1"); assert cli.main(["daily", "--date", "2026-12-24", "--live", "--state-dir", str(state_dir)]) == 0
    rec = StateStore(state_dir).load()["days"]["2026-12-24"]
    assert rec["idea_source"] == "research_seeds"
    assert "80% Arabica" in rec["idea"]["hook"]


def test_live_instagram_extracts_nested_business_account_after_fb_me_id():
    import io
    import urllib.error
    piece = _scheduled("instagram")
    posted = []

    def get(url, params, headers):
        if url.endswith("/me"):
            # FB User token /me returns FB user ID (not IG account ID)
            return {"id": "999000111"}
        if url.endswith("/me/accounts"):
            return {"data": [{"id": "61569670577224",
                              "instagram_business_account": {"id": "178414888888", "username": "puritybeans"}}]}
        if url.endswith("/61569670577224"):
            return {"instagram_business_account": {"id": "178414888888", "username": "puritybeans"}}
        if url.endswith("/ig_c_ok"):
            return {"status_code": "FINISHED"}
        if url.endswith("/ig_m_ok"):
            return {"permalink": "https://www.instagram.com/p/NESTED123/"}
        return {}

    def form(url, payload, headers):
        posted.append(url)
        if "/61569670577224/media" in url or "/999000111/media" in url:
            raise urllib.error.HTTPError(
                url, 400, "Bad Request", {},
                io.BytesIO(b'{"error": {"message": "Unsupported post request."}}'))
        if url.endswith("/178414888888/media"):
            return {"id": "ig_c_ok"}
        if url.endswith("/178414888888/media_publish"):
            return {"id": "ig_m_ok"}
        return {}

    env = {"INSTAGRAM_ACCESS_TOKEN": "igtok",
           "INSTAGRAM_ACCOUNT_ID": "61569670577224",
           "FACEBOOK_PAGE_ACCESS_TOKEN": "fbtok",
           "FACEBOOK_PAGE_ID": "61569670577224"}
    pub = Publisher(env=env, form_transport=form, get_transport=get)
    pub.publish(piece, mode="live", media_url="https://example.com/jar.jpg")
    assert piece.state is State.PUBLISHED
    assert piece.url == "https://www.instagram.com/p/NESTED123/"
    assert "https://graph.facebook.com/v24.0/178414888888/media" in posted


def test_live_linkedin_posts_via_rest_posts_with_person_urn():
    piece = _scheduled("linkedin")
    calls = []

    def post(url, payload, headers):
        calls.append((url, payload, headers))
        return {"id": "urn:li:share:777888"}

    env = {"LINKEDIN_ACCESS_TOKEN": "litok", "LI_AUTHOR_URN": "urn:li:person:1y554Enr4U"}
    pub = Publisher(env=env, transport=post)
    pub.publish(piece, mode="live")
    assert piece.state is State.PUBLISHED
    assert piece.url == "https://www.linkedin.com/feed/update/urn:li:share:777888/"
    assert calls[0][0] == "https://api.linkedin.com/rest/posts"
    assert calls[0][1]["author"] == "urn:li:person:1y554Enr4U"
    assert calls[0][1]["commentary"] == piece.text
    assert calls[0][2]["X-Restli-Protocol-Version"] == "2.0.0"
    assert calls[0][2]["LinkedIn-Version"].isdigit()


def test_live_linkedin_falls_back_to_userinfo_and_ugcposts_on_422():
    import io
    import urllib.error
    piece = _scheduled("linkedin")
    calls = []

    def get(url, params, headers):
        if url.endswith("/v2/me"):
            raise urllib.error.HTTPError(
                url, 403, "Forbidden", {},
                io.BytesIO(b'{"message": "Not enough permissions"}'))
        if url.endswith("/v2/userinfo"):
            return {"sub": "oidcSub99"}
        return {}

    def post(url, payload, headers):
        calls.append((url, payload["author"]))
        if url.endswith("/rest/posts"):
            raise urllib.error.HTTPError(
                url, 422, "Unprocessable Entity", {},
                io.BytesIO(b'{"message": "author rejected"}'))
        return {"id": "urn:li:share:555"}

    env = {"LINKEDIN_ACCESS_TOKEN": "litok", "LI_AUTHOR_URN": "urn:li:person:old"}
    pub = Publisher(env=env, transport=post, get_transport=get)
    pub.publish(piece, mode="live")
    assert piece.state is State.PUBLISHED
    assert piece.url == "https://www.linkedin.com/feed/update/urn:li:share:555/"
    assert calls == [
        ("https://api.linkedin.com/rest/posts", "urn:li:person:old"),
        ("https://api.linkedin.com/rest/posts", "urn:li:person:oidcSub99"),
        ("https://api.linkedin.com/v2/ugcPosts", "urn:li:person:oidcSub99"),
    ]


def test_live_linkedin_refreshes_token_on_403_and_publishes():
    import io
    import urllib.error
    piece = _scheduled("linkedin")
    seen_auth = []

    def post(url, payload, headers):
        seen_auth.append((url, headers["Authorization"]))
        if headers["Authorization"] == "Bearer stale_tok":
            raise urllib.error.HTTPError(url, 403, "Forbidden", {}, io.BytesIO(b"{}"))
        return {"id": "urn:li:share:9001"}

    def form(url, payload, headers):
        assert payload["grant_type"] == "refresh_token"
        return {"access_token": "fresh_tok"}

    env = {
        "LINKEDIN_ACCESS_TOKEN": "stale_tok",
        "LI_AUTHOR_URN": "urn:li:person:1y554Enr4U",
        "LI_REFRESH_TOKEN": "ref",
        "LI_CLIENT_ID": "cid",
        "LI_CLIENT_SECRET": "sec",
    }
    Publisher(env=env, transport=post, form_transport=form).publish(piece, mode="live")
    assert piece.state is State.PUBLISHED
    assert piece.url == "https://www.linkedin.com/feed/update/urn:li:share:9001/"
    assert seen_auth == [
        ("https://api.linkedin.com/rest/posts", "Bearer stale_tok"),
        ("https://api.linkedin.com/rest/posts", "Bearer fresh_tok"),
    ]


def test_live_threads_publish_flow_when_enabled():
    piece = _scheduled("threads")
    # Simulate ENABLE_PLATFORMS=threads unholding threads
    piece.state = State.GENERATED
    piece.transition(State.SAFETY_CHECKED)
    piece.transition(State.SCHEDULED)
    calls = []

    def form(url, payload, headers):
        calls.append(("POST", url, payload["media_type"] if "media_type" in payload else "publish"))
        if url.endswith("/threads"):
            return {"id": "th_c1"}
        if url.endswith("/threads_publish"):
            return {"id": "th_p1"}
        return {}

    def get(url, params, headers):
        if url.endswith("/me"):
            return {"id": "888777"}
        if url.endswith("/th_c1"):
            return {"status": "FINISHED"}
        if url.endswith("/th_p1"):
            return {"permalink": "https://www.threads.com/@hiten/post/TEST123"}
        return {}

    env = {"THREADS_ACCESS_TOKEN": "thtok", "ENABLE_PLATFORMS": "threads"}
    pub = Publisher(env=env, form_transport=form, get_transport=get)
    pub.publish(piece, mode="live", media_url="https://example.com/jar.jpg")
    assert piece.state is State.PUBLISHED
    assert piece.url == "https://www.threads.com/@hiten/post/TEST123"
    assert calls == [
        ("POST", "https://graph.threads.net/v1.0/888777/threads", "IMAGE"),
        ("POST", "https://graph.threads.net/v1.0/888777/threads_publish", "publish"),
    ]



def test_live_linkedin_rest_403_falls_back_to_ugc_with_userinfo_author():
    import io
    import urllib.error
    piece = _scheduled("linkedin")
    calls = []

    def get(url, params, headers):
        if url.endswith("/v2/me"):
            raise urllib.error.HTTPError(
                url, 403, "Forbidden", {},
                io.BytesIO(b'{"message": "Not enough permissions"}'))
        if url.endswith("/v2/userinfo"):
            return {"sub": "resolvedMember42"}
        return {}

    def post(url, payload, headers):
        calls.append((url, payload["author"]))
        if url.endswith("/rest/posts"):
            raise urllib.error.HTTPError(
                url, 403, "Forbidden", {},
                io.BytesIO(b'{"message": "", "status": 403}'))
        if payload["author"] == "urn:li:person:1y554Enr4U":
            raise urllib.error.HTTPError(
                url, 422, "Unprocessable Entity", {},
                io.BytesIO(b'{"message": "author does not match urn:li:member"}'),
            )
        return {"id": "urn:li:share:424242"}

    env = {"LINKEDIN_ACCESS_TOKEN": "litok", "LI_AUTHOR_URN": "urn:li:person:1y554Enr4U"}
    pub = Publisher(env=env, transport=post, get_transport=get)
    pub.publish(piece, mode="live")
    assert piece.state is State.PUBLISHED
    assert piece.url == "https://www.linkedin.com/feed/update/urn:li:share:424242/"
    assert calls == [
        ("https://api.linkedin.com/rest/posts", "urn:li:person:1y554Enr4U"),
        ("https://api.linkedin.com/v2/ugcPosts", "urn:li:person:1y554Enr4U"),
        ("https://api.linkedin.com/v2/ugcPosts", "urn:li:person:resolvedMember42"),
    ]


def test_live_youtube_shorts_refreshes_oauth_and_uploads(tmp_path):
    piece = _scheduled("youtube_shorts")
    piece.state = State.GENERATED
    piece.transition(State.SAFETY_CHECKED)
    piece.transition(State.SCHEDULED)

    vid = tmp_path / "short.mp4"
    vid.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 128)
    calls = []

    def form(url, payload, headers):
        calls.append(("TOKEN", url, payload["grant_type"]))
        return {"access_token": "yt_fresh_tok"}

    def post(url, payload, headers):
        calls.append(("INIT", url, headers["Authorization"], payload["snippet"]["title"]))
        return {"location": "https://upload.googleapis.com/resumable/abc123"}

    def put_bytes(url, raw, headers):
        calls.append(("PUT", url, len(raw), headers["Content-Type"]))
        return {"id": "SHORTS_ID_99"}

    env = {
        "YOUTUBE_CLIENT_ID": "yt_cid",
        "YOUTUBE_CLIENT_SECRET": "yt_sec",
        "YOUTUBE_REFRESH_TOKEN": "1//yt_ref",
        "ENABLE_PLATFORMS": "youtube_shorts",
    }
    pub = Publisher(env=env, transport=post, form_transport=form, bytes_transport=put_bytes)
    assert pub.missing_env("youtube_shorts") == []
    pub.publish(piece, mode="live", video_path=str(vid))
    assert piece.state is State.PUBLISHED
    assert piece.url == "https://www.youtube.com/shorts/SHORTS_ID_99"
    assert calls[0] == ("TOKEN", "https://oauth2.googleapis.com/token", "refresh_token")
    assert calls[1][0] == "INIT" and calls[1][2] == "Bearer yt_fresh_tok"
    assert calls[2] == ("PUT", "https://upload.googleapis.com/resumable/abc123", len(vid.read_bytes()), "video/mp4")
