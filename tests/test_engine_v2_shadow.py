"""engine_v2 shadow-mode contracts. Stdlib + pytest only, no network."""
from datetime import date, timedelta

import pytest

from engine_v2 import Idea, ShadowEngine, State, is_paused
from engine_v2.adapters import PLATFORMS, adapt
from engine_v2.core import hook_similarity, idempotency_key
from engine_v2.facts import validate_text
from engine_v2.report import build_daily_report, compare_shadow
from engine_v2.state import InvalidTransition, Piece
from engine_v2.verify import CheckResult, verify_link

DAY = date(2026, 12, 21)
IDEA = Idea("idea-1", "Chicory is not the villain. Hiding the ratio is.",
            "Ultra Blend is 80% Arabica and 20% chicory, printed on the jar.")


def scheduled_pack(engine=None, **kw):
    engine = engine or ShadowEngine()
    return engine, engine.build_pack(DAY, IDEA, **kw)


# -- shadow cannot publish ---------------------------------------------------
def test_shadow_refuses_publisher_and_live_mode():
    with pytest.raises(ValueError):
        ShadowEngine(publisher=object())
    with pytest.raises(ValueError):
        ShadowEngine(mode="live")


def test_shadow_publish_holds_never_publishes():
    engine, pack = scheduled_pack()
    engine.publish_pack(pack)
    for piece in pack.pieces.values():
        assert piece.state is State.HELD
        assert piece.reason == "shadow_mode"
        assert not piece.url and not piece.web_verified


def test_pack_has_one_piece_per_platform_scheduled():
    _, pack = scheduled_pack()
    assert set(pack.pieces) == set(PLATFORMS)
    assert all(p.state is State.SCHEDULED for p in pack.pieces.values())


# -- kill switch -------------------------------------------------------------
def test_kill_switch_config_and_env():
    assert is_paused({"paused": True}, {})
    assert is_paused({"paused": False}, {"PUBLISHING_PAUSED": "true"})
    assert not is_paused({"paused": False}, {})
    assert not is_paused(None, None)


def test_kill_switch_holds_whole_pack():
    _, pack = scheduled_pack(pause_config={"paused": True})
    assert pack.pack_hold == "kill_switch"
    assert all(p.state is State.HELD and p.reason == "kill_switch"
               for p in pack.pieces.values())


# -- caps, idempotency, dedup -------------------------------------------------
def test_idempotent_rerun_returns_same_pieces():
    engine, pack1 = scheduled_pack()
    pack2 = engine.build_pack(DAY, IDEA)
    for platform in PLATFORMS:
        assert pack2.pieces[platform] is pack1.pieces[platform]
    assert idempotency_key(DAY, "idea-1", "instagram") == \
        pack1.pieces["instagram"].idempotency_key


def test_one_idea_per_day_cap():
    engine, _ = scheduled_pack()
    other = Idea("idea-2", "A completely different hook about mornings",
                 "Bold is pure instant agglomerated coffee.")
    pack = engine.build_pack(DAY, other)
    assert pack.pack_hold == "daily_cap"
    assert all(p.state is State.HELD for p in pack.pieces.values())


def test_30_day_dedup_and_expiry():
    engine, _ = scheduled_pack()
    repeat = Idea("idea-3", "Chicory is not the villain, hiding the ratio is",
                  "Ultra Blend is 80% Arabica and 20% chicory.")
    pack = engine.build_pack(DAY + timedelta(days=10), repeat)
    assert pack.pack_hold == "dedup_30d"
    later = engine.build_pack(DAY + timedelta(days=31),
                              Idea("idea-4", repeat.hook, repeat.body))
    assert later.pack_hold == ""


def test_hook_similarity():
    assert hook_similarity("a b c", "a b c") == 1.0
    assert hook_similarity("a b", "c d") == 0.0


# -- facts / safety gate ------------------------------------------------------
@pytest.mark.parametrize("text", [
    "Ultra Blend is 70/30 coffee and chicory.",
    "Our 70% coffee 30% chicory blend.",
    "Ultra Blend, zero chicory, pure coffee.",
    "A chicory-free jar for everyone.",
    "Ultra Blend is 100% pure coffee.",
])
def test_fact_contradictions_rejected(text):
    assert validate_text(text)


@pytest.mark.parametrize("text", [
    "My wife tasted it and smiled.",
    "A customer told us it changed his mornings.",
    "Yesterday we rejected a whole batch.",
    "We almost signed a distribution contract.",
])
def test_invented_anecdotes_rejected(text):
    assert any(v.rule == "invented_anecdote" for v in validate_text(text))


def test_invented_price_rejected_confirmed_mrp_ok():
    assert validate_text("Only ₹199 for the jar!")
    assert validate_text("Just Rs 450 today.")
    assert not validate_text("Ultra Blend 100g MRP ₹319.")
    assert not validate_text("Purica 100g is ₹599; affiliates earn 10%.")


def test_formula_caps():
    assert validate_text("word " * 201)
    assert validate_text(" ".join(f"#tag{i}" for i in range(9)))
    assert not validate_text("Short and clear. #coffee #india")


def test_safety_gate_holds_bad_pack():
    bad = Idea("bad-1", "Zero chicory, zero compromise",
               "Ultra Blend with no chicory at ₹199.")
    pack = ShadowEngine().build_pack(DAY, bad)
    for piece in pack.pieces.values():
        assert piece.state is State.HELD
        assert piece.reason.startswith("safety_gate:")


# -- held vs failed ------------------------------------------------------------
def test_auth_and_timed_slot_are_held_not_failed():
    _, pack = scheduled_pack(platform_health={
        "threads": "auth_held", "youtube_shorts": "auth_held",
        "instagram": "timed_slot"})
    assert pack.pieces["threads"].state is State.HELD
    assert pack.pieces["threads"].reason == "auth_held"
    assert pack.pieces["instagram"].reason == "timed_slot"
    assert pack.pieces["linkedin"].state is State.SCHEDULED
    assert not any(p.state is State.FAILED for p in pack.pieces.values())


# -- state machine guards -------------------------------------------------------
def test_invalid_transitions_raise():
    piece = Piece("instagram", "text", "key")
    with pytest.raises(InvalidTransition):
        piece.transition(State.PUBLISHED)       # skips safety + schedule
    with pytest.raises(InvalidTransition):
        piece.transition(State.LINK_VERIFIED)
    piece.transition(State.SAFETY_CHECKED)
    piece.transition(State.SCHEDULED)
    piece.transition(State.PUBLISHED)
    piece.transition(State.LINK_VERIFIED)
    with pytest.raises(InvalidTransition):
        piece.transition(State.HELD)            # terminal


# -- link verification ------------------------------------------------------------
def _published(platform="linkedin"):
    piece = Piece(platform, "text", "key")
    piece.transition(State.SAFETY_CHECKED)
    piece.transition(State.SCHEDULED)
    piece.transition(State.PUBLISHED)
    return piece


def test_invalid_link_is_not_verified():
    piece = _published()
    verify_link(piece, "https://www.linkedin.com/feed/update/urn:li:share:1/",
                lambda url: CheckResult(ok=False, detail="invalid_post_link"))
    assert piece.state is State.FAILED
    assert not piece.web_verified
    assert "invalid_link" in piece.reason


def test_wrong_host_is_not_verified():
    piece = _published()
    verify_link(piece, "https://example.com/post",
                lambda url: CheckResult(ok=True, final_url=url))
    assert piece.state is State.FAILED and not piece.web_verified


def test_checked_valid_link_is_web_verified():
    piece = _published()
    seen = []
    def checker(url):
        seen.append(url)
        return CheckResult(ok=True, final_url="https://www.linkedin.com/posts/x")
    verify_link(piece, "https://www.linkedin.com/feed/update/urn:li:share:1/",
                checker)
    assert seen, "checker must actually be called with the URL"
    assert piece.state is State.LINK_VERIFIED
    assert piece.web_verified and piece.app_link_ok is None


def test_verify_requires_published_state():
    piece = Piece("instagram", "text", "key")
    with pytest.raises(ValueError):
        verify_link(piece, "https://www.instagram.com/p/x/",
                    lambda url: CheckResult(ok=True, final_url=url))


# -- adapters / report / comparison ----------------------------------------------
def test_adapters_are_pure_and_bounded():
    long_body = " ".join(["coffee"] * 300)
    assert len(adapt("threads", "Hook", long_body)) <= 500
    title = adapt("youtube_shorts", "x " * 80, "body").split("\n")[0]
    assert len(title) <= 100
    with pytest.raises(ValueError):
        adapt("myspace", "h", "b")


def test_daily_report_and_shadow_comparison():
    engine, pack = scheduled_pack(platform_health={"threads": "auth_held"})
    engine.publish_pack(pack)
    report = build_daily_report(pack)
    assert "threads | held | auth_held" in report
    assert "instagram | held | shadow_mode" in report
    old = {p: {"state": "published"} for p in PLATFORMS}
    old["threads"] = {"state": "held"}
    result = compare_shadow(old, pack)
    assert result["agree"] == result["total"] == len(PLATFORMS)
