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
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "publishing_pause.json").write_text('{"paused": false}')
    state_dir = tmp_path / "state"
    assert main(["daily", "--date", "2026-12-22",
                 "--state-dir", str(state_dir)]) == 0
    state = StateStore(state_dir).load()
    record = state["days"]["2026-12-22"]
    assert record["idea"]["hook"]
    assert record["mode"] == "dry_run"
    assert set(record["pieces"]) == {"instagram", "facebook", "threads",
                                     "youtube_shorts", "linkedin"}
    assert record["pieces"]["threads"]["reason"] == "auth_held"
    assert (state_dir / "reports" / "2026-12-22.md").is_file()
    assert state["history"][0]["day"] == "2026-12-22"
