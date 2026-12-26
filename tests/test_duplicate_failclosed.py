"""Duplicate-post window + fail-open state load guards (26 Dec audit #1/#3)."""
from datetime import date

from engine_v2 import cli
from engine_v2.persistence import StateStore, empty_state, live_state_problem
from engine_v2.state import State


def _setup(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "publishing_pause.json").write_text('{"paused": false}')
    monkeypatch.setattr(
        cli, "resolve_media_url",
        lambda *a, **k: "https://cdn.shopify.com/s/files/1/0712/6315/8459/files/pb12.webp")
    monkeypatch.setattr(cli, "check_link", lambda p, u: type(
        "C", (), {"status": "unreachable", "detail": "http_403"})())
    return tmp_path / "state"


class _FakePub:
    posted = []
    seen_intent = {}

    def __init__(self, env=None):
        pass

    def publish(self, piece, *, mode="dry_run", media_url=""):
        if piece.state is not State.SCHEDULED:
            return piece
        _FakePub.posted.append(piece.platform)
        piece.url = f"https://www.{piece.platform}.com/p/1/"
        piece.transition(State.PUBLISHED, "published_unverified")
        return piece


def test_live_empty_state_fails_closed(tmp_path, monkeypatch):
    state_dir = _setup(tmp_path, monkeypatch)
    _FakePub.posted = []
    monkeypatch.setattr(cli, "Publisher", _FakePub)
    monkeypatch.delenv("ENGINE_ALLOW_FRESH_STATE", raising=False)
    rc = cli.main(["daily", "--date", "2026-12-26", "--live",
                   "--state-dir", str(state_dir)])
    assert rc == 2
    assert _FakePub.posted == []


def test_live_state_problem_units():
    day = date(2026, 12, 26)
    assert live_state_problem(empty_state(), day)
    assert not live_state_problem(empty_state(), day, allow_fresh=True)
    stale = empty_state()
    stale["days"] = {"2026-12-20": {"idea": {}, "pieces": {}}}
    stale["meta"] = {"generation": 5, "saved_at": "2026-12-20T00:00:00+00:00"}
    assert "state_stale" in live_state_problem(stale, day)
    fresh = empty_state()
    fresh["days"] = {"2026-12-25": {"idea": {}, "pieces": {}}}
    fresh["meta"] = {"generation": 6, "saved_at": "2026-12-25T00:00:00+00:00"}
    assert not live_state_problem(fresh, day)


def test_save_stamps_generation(tmp_path):
    store = StateStore(tmp_path)
    state = empty_state()
    store.save(state)
    assert state["meta"]["generation"] == 1
    store.save(state)
    assert store.load()["meta"]["generation"] == 2


def test_intent_claimed_before_publish_and_ambiguous_rerun_holds(
        tmp_path, monkeypatch):
    state_dir = _setup(tmp_path, monkeypatch)
    monkeypatch.setenv("ENGINE_ALLOW_FRESH_STATE", "1")
    seen = {}

    class CheckingPub(_FakePub):
        def publish(self, piece, *, mode="dry_run", media_url=""):
            if piece.state is State.SCHEDULED and piece.platform == "instagram":
                rec = StateStore(state_dir).load()["days"]["2026-12-26"]
                seen["intent"] = rec["intent"]["instagram"]["status"]
                seen["piece"] = rec["pieces"]["instagram"]["state"]
            return super().publish(piece, mode=mode, media_url=media_url)

    _FakePub.posted = []
    monkeypatch.setattr(cli, "Publisher", CheckingPub)
    rc = cli.main(["daily", "--date", "2026-12-26", "--live",
                   "--state-dir", str(state_dir)])
    assert rc == 0
    # Claim was already persisted when the publish call happened.
    assert seen == {"intent": "claimed", "piece": "scheduled"}
    rec = StateStore(state_dir).load()["days"]["2026-12-26"]
    assert rec["intent"]["instagram"]["status"] == "published"

    # Simulate crash-after-post: intent claimed, outcome never recorded.
    store = StateStore(state_dir)
    state = store.load()
    rec = state["days"]["2026-12-26"]
    rec["intent"]["facebook"] = {"status": "claimed",
                                 "idempotency_key": "x",
                                 "claimed_at": "2026-12-26T09:53:00+05:30"}
    rec["pieces"]["facebook"]["state"] = "scheduled"
    rec["pieces"]["facebook"]["url"] = ""
    store.save(state)

    _FakePub.posted = []
    monkeypatch.delenv("ENGINE_ALLOW_FRESH_STATE", raising=False)
    rc = cli.main(["daily", "--date", "2026-12-26", "--live",
                   "--state-dir", str(state_dir)])
    assert rc == 0
    assert "facebook" not in _FakePub.posted  # held, not duplicated
    rec = StateStore(state_dir).load()["days"]["2026-12-26"]
    assert rec["pieces"]["facebook"]["state"] == "held"
    assert rec["pieces"]["facebook"]["reason"].startswith("intent_ambiguous")

    # Third run still holds (manual check required, never auto-repost).
    _FakePub.posted = []
    rc = cli.main(["daily", "--date", "2026-12-26", "--live",
                   "--state-dir", str(state_dir)])
    assert rc == 0
    assert "facebook" not in _FakePub.posted
