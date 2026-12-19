"""4 Dec 2026 blockers: keep close drafts, publish cleared assets on their own,
and stop the LLM 429 storm from burning the editorial clock.

No gate is changed: 8.0 editorial and 9.0 viral are read from the scorers.
"""
from __future__ import annotations

import copy
import datetime as dt
import json

import pytest

from content_generator.core import best_draft, first_pass, viral_gate
from content_generator.core.publish_bar import clears_quality_bar


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    for k in ("XAI_API_KEY", "GROK_API_KEY", "DEEPSEEK_API_KEY", "OPENROUTER_API_KEY",
              "OPENROUTER_MODELS", "FIRST_PASS_SELF_CRITIQUE", "FIRST_PASS_ROUNDS",
              "FIRST_PASS_CLOUD_FALLBACKS", "GEMINI_API_KEY", "NVIDIA_API_KEY", "GROQ_API_KEY",
              "SAMBANOVA_API_KEY", "INSTAGRAM_PAUSED"):
        monkeypatch.delenv(k, raising=False)
    first_pass._DEADLINE["at"] = None
    yield
    first_pass._DEADLINE["at"] = None


def _scored(hook, editorial, viral, passed=None):
    vp = {"overall": viral, "passed": bool(passed if passed is not None else viral >= 9.0)}
    return {"hook": hook, "caption": hook, "editorial_score": {"overall": editorial, "verdict": "PASS"},
            "viral_potential": vp}


def test_gates_unchanged():
    assert viral_gate.PASS_MARK == 9.0
    assert first_pass._editorial_threshold() >= 8.0
    src = open(viral_gate.__file__, encoding="utf-8").read()
    assert "100%" in src  # blanket ban still lives in viral_gate.py


# ── Fix 1: keep close drafts ────────────────────────────────────────────────

@pytest.mark.usefixtures("strict_viral_bar")
def test_best_draft_keeps_the_higher_scored_draft_and_its_true_scores():
    tracker = best_draft.BestDraft()
    close = _scored("CLOSE", 8.9, 8.29)
    tracker.offer(close, 0)
    tracker.offer(_scored("WORSE", 8.9, 7.57), 1)
    tracker.offer({"hook": "unscored"}, 2)
    assert tracker.better_than(_scored("WORSE", 8.9, 7.57))
    restored = tracker.restore()
    assert restored["hook"] == "CLOSE"
    assert restored["viral_potential"]["overall"] == 8.29
    assert not clears_quality_bar(restored)  # still needs 9.0 viral
    assert "editorial 8.9" in best_draft.held_summary(restored)
    assert "viral 8.29 < 9.0" in best_draft.held_summary(restored)
    assert tracker.close()


def test_first_pass_close_draft_keeps_five_rounds_after_a_regression(monkeypatch):
    monkeypatch.setenv("FIRST_PASS_SELF_CRITIQUE", "true")
    drafts = iter([{"v": i} for i in range(1, 10)])
    prompts = []

    def call(prompt, label, tokens):
        prompts.append(prompt)
        return next(drafts)

    scores = {1: {"passed": False, "stage": "viral", "editorial": 8.8, "viral": 8.5},
              2: {"passed": False, "stage": "editorial", "editorial": 7.0, "viral": None},
              3: {"passed": False, "stage": "editorial", "editorial": 7.1, "viral": None},
              4: {"passed": False, "stage": "viral", "editorial": 8.6, "viral": 8.0},
              5: {"passed": False, "stage": "viral", "editorial": 8.7, "viral": 8.1}}
    best, record = first_pass.generate("carousel", "BASE", 100, call=call,
                                       evaluator=lambda l, d: scores[d["v"]])
    # Old cap followed the latest round and stopped at 3 after the regression.
    assert record["rounds"] == 5
    assert best == {"v": 1} and record["best"]["viral"] == 8.5
    # Rewrites after a regression start from the best (v1) draft, not v2/v3.
    assert '"v": 1' in prompts[2] and '"v": 2' not in prompts[2]
    assert '"v": 1' in prompts[3]


def test_first_pass_weak_draft_still_stops_at_three(monkeypatch):
    monkeypatch.setenv("FIRST_PASS_SELF_CRITIQUE", "true")
    drafts = iter([{"v": i} for i in range(1, 10)])
    weak = {"passed": False, "stage": "viral", "editorial": 8.2, "viral": 7.1}
    _best, record = first_pass.generate("carousel", "B", 100, call=lambda *a: next(drafts),
                                        evaluator=lambda l, d: weak)
    assert record["rounds"] == 3


def test_first_pass_close_draft_continues_in_grace_after_budget(monkeypatch):
    monkeypatch.setenv("FIRST_PASS_SELF_CRITIQUE", "true")
    first_pass._DEADLINE["at"] = 0.0  # soft budget already spent
    monkeypatch.setattr(first_pass, "_close_grace_left", lambda: True)
    drafts = iter([{"v": i} for i in range(1, 10)])
    close = {"passed": False, "stage": "viral", "editorial": 8.9, "viral": 8.3}
    _best, record = first_pass.generate("reel_1", "B", 100, call=lambda *a: next(drafts),
                                        evaluator=lambda l, d: close)
    assert record["rounds"] == 5

    drafts = iter([{"v": i} for i in range(1, 10)])
    weak = {"passed": False, "stage": "viral", "editorial": 8.9, "viral": 7.2}
    _best, record = first_pass.generate("reel_1", "B", 100, call=lambda *a: next(drafts),
                                        evaluator=lambda l, d: weak)
    assert record["rounds"] == 1


def _editorial_harness(monkeypatch, scores, *, deadline_after=None, grace=False):
    """Run daily._do_editorial on linkedin_post with scripted scores."""
    from content_generator.scheduler import daily
    from content_generator.agents import editorial
    from content_generator.providers import llm_router
    from content_generator.core import fallback_ladder, viral_gate as vg
    import content_generator.scheduler.watchdog as watchdog

    seq = iter(scores)
    reviewed = []
    regen_inputs = []
    counter = {"n": 0}

    monkeypatch.setattr(llm_router, "any_provider_available", lambda: True)
    monkeypatch.setattr(daily, "_fssai_scrub", lambda c: None)
    monkeypatch.setattr(daily, "_schema_issues", lambda label, piece: [])
    monkeypatch.setattr(daily, "_validate_piece_copy", lambda label, piece: (True, []))
    monkeypatch.setattr(daily, "_growth_gate_reason", lambda c, l, p: "")
    monkeypatch.setattr(daily, "_remember_obstacle", lambda *a, **k: None)
    monkeypatch.setattr(daily, "_remember_fixed", lambda *a, **k: None)
    monkeypatch.setattr(daily, "_inject_brand_into_piece", lambda label, piece: None)
    monkeypatch.setattr(watchdog, "_alert", lambda *a, **k: None)
    monkeypatch.setattr(fallback_ladder, "rung_for", lambda n: "feedback")
    monkeypatch.setattr(fallback_ladder, "is_banned_claim_failure", lambda fb: False)
    monkeypatch.setattr(fallback_ladder, "max_attempts", lambda: 5)
    monkeypatch.setattr(daily, "_max_regen", lambda: 1)

    def review(piece, label=None):
        ed, viral = next(seq)
        reviewed.append(piece.get("hook"))
        piece["_next_viral"] = viral
        return {"overall": ed, "verdict": "PASS" if ed >= 8.0 else "REJECT", "feedback": "fb",
                "shareability": ed, "saveability": ed, "emotion_pull": ed,
                "hook_strength": ed, "brand_clarity": ed}

    monkeypatch.setattr(editorial, "review_content", review)
    monkeypatch.setattr(vg, "enabled", lambda: True)
    monkeypatch.setattr(vg, "evaluate", lambda label, piece: {
        "overall": piece.pop("_next_viral"), "passed": False, "dimensions": {}})
    monkeypatch.setattr(vg, "feedback_for", lambda label, v, attempt: f"viral {v.get('overall')}")

    def regen(label, piece, feedback, content, from_scratch=False):
        regen_inputs.append(piece.get("hook"))
        counter["n"] += 1
        return {"hook": f"REWRITE{counter['n']}", "caption": f"REWRITE{counter['n']}"}

    monkeypatch.setattr(daily, "_regenerate_piece", regen)
    monkeypatch.setattr(daily, "_apply_regeneration", lambda label, base, improved: dict(improved))

    calls = {"n": 0}

    def deadline_passed():
        calls["n"] += 1
        return deadline_after is not None and calls["n"] > deadline_after

    monkeypatch.setattr(daily, "_editorial_deadline_passed", deadline_passed)
    monkeypatch.setattr(daily, "_editorial_close_grace_left", lambda: grace)
    content = {"date": "2026-12-04", "day_number": 337, "featured_product": "Bold",
               "linkedin_post": {"hook": "FIRST", "caption": "FIRST"}}
    daily._do_editorial(content, only={"linkedin_post"})
    return content, reviewed, regen_inputs


@pytest.mark.usefixtures("strict_viral_bar")
def test_ladder_exhaustion_holds_the_best_draft_not_the_last(monkeypatch):
    # 4 Dec LinkedIn: 9.0 editorial / 7.71 viral, then weaker rewrites.
    content, reviewed, regen_inputs = _editorial_harness(
        monkeypatch, [(9.0, 7.71), (7.2, 6.0), (7.0, 6.1), (6.9, 5.0), (7.1, 6.0), (6.5, 5.5)])
    piece = content["linkedin_post"]
    assert piece["hook"] == "FIRST"
    assert piece["editorial_score"]["overall"] == 9.0
    assert piece["viral_potential"]["overall"] == 7.71
    assert piece["ladder_exhausted"] is True
    assert "best draft kept (editorial 9.0, viral 7.71 < 9.0)" in piece["hold_reason"]
    assert not clears_quality_bar(piece)


def test_close_draft_rewrites_start_from_the_best_draft(monkeypatch):
    content, _reviewed, regen_inputs = _editorial_harness(
        monkeypatch, [(8.9, 8.29), (8.0, 6.0), (8.1, 6.2), (8.0, 6.0), (8.2, 6.1), (8.0, 6.0)])
    # After the first regression every rewrite is based on the 8.9/8.29 draft.
    assert regen_inputs[0] == "FIRST"
    assert all(h == "FIRST" for h in regen_inputs[1:])
    assert content["linkedin_post"]["viral_potential"]["overall"] == 8.29


@pytest.mark.usefixtures("strict_viral_bar")
def test_time_budget_restores_best_draft_with_true_scores(monkeypatch):
    content, reviewed, _ = _editorial_harness(
        monkeypatch, [(8.5, 7.0), (6.0, 5.0), (6.1, 5.0)], deadline_after=2)
    piece = content["linkedin_post"]
    assert piece["hook"] == "FIRST"
    assert piece["editorial_score"]["overall"] == 8.5
    assert "editorial time budget reached" in piece["editorial_error"]
    assert "best draft kept (editorial 8.5, viral 7.00 < 9.0)" in piece["editorial_error"]


def test_time_budget_keeps_close_draft_rounds_within_grace(monkeypatch):
    scores = [(8.9, 8.3)] + [(8.0, 6.0)] * 8
    content, reviewed, _ = _editorial_harness(monkeypatch, scores, deadline_after=1, grace=True)
    # 5 scored close rounds even though the soft deadline passed after round 1.
    assert len(reviewed) == 5
    assert content["linkedin_post"]["viral_potential"]["overall"] == 8.3

    content, reviewed, _ = _editorial_harness(monkeypatch, [(8.9, 7.0)] + [(8.0, 6.0)] * 8,
                                              deadline_after=1, grace=True)
    assert len(reviewed) == 1  # not close (viral < 8.0): no extra rounds


# ── Fix 2: publish cleared assets independently ─────────────────────────────

def _cleared_story_content():
    return {"date": "2026-12-03", "day_number": 336, "featured_product": "Ultra Blend",
            "stories": {"story_1": _scored(
                "Most people spend more than you'd expect a month on coffee without realizing it.",
                8.7, 9.12, passed=True)}}


def test_slot_finished_only_when_the_slots_own_asset_published():
    from content_generator.scheduler import slots
    assert not slots.slot_finished({"status": "held", "reason": "llm_viral_readiness_failed"})
    assert not slots.slot_finished({"status": "published", "published_platforms": ["youtube"]})
    assert slots.slot_finished({"status": "published", "published_platforms": ["instagram", "facebook"]})
    assert slots.slot_finished({"status": "held", "reason": "already_published — reel_1 is live"})


def test_held_evening_slot_does_not_mark_already_ran(tmp_path, monkeypatch):
    from content_generator.scheduler import slots
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(slots, "_measure_before_slot", lambda slot: None)
    monkeypatch.setattr("content_generator.core.founder_policy.policy",
                        lambda: {"auto_publish": True})
    day = dt.date(2026, 12, 3)
    monkeypatch.setattr(slots, "_execute_publish_slot",
                        lambda slot, on_date=None, only_asset="": slots._held(slot, 336, {}, "llm_viral_readiness_failed"))
    first = slots.run_publish_slot("evening", on_date=day)
    assert first["status"] == "held"
    second = slots.run_publish_slot("evening", on_date=day)
    assert second.get("reason") != "already_ran"

    monkeypatch.setattr(slots, "_execute_publish_slot",
                        lambda slot, on_date=None, only_asset="": {"status": "published",
                                                                   "published_platforms": ["instagram"]})
    slots.run_publish_slot("evening", on_date=day)
    third = slots.run_publish_slot("evening", on_date=day)
    assert third.get("reason") == "already_ran"


@pytest.mark.usefixtures("strict_viral_bar")
def test_cleared_story_publishes_while_feed_is_held(monkeypatch):
    from content_generator.scheduler import slots
    from content_generator.publisher import publishing_ledger, instagram
    calls = []
    monkeypatch.setattr(instagram, "post_story", lambda content, day=0: {"success": True, "media_id": "s1"})
    monkeypatch.setattr(publishing_ledger, "publish_with_ledger",
                        lambda platform, content, slot, day, fn, asset="": calls.append(platform) or fn())
    out = slots.publish_cleared_independents(_cleared_story_content(), {}, "morning", 336)
    assert calls == ["instagram_story"] and out["instagram_story"]["success"]

    calls.clear()
    held = _cleared_story_content()
    held["stories"]["story_1"]["viral_potential"] = {"overall": 8.4, "passed": False}
    assert slots.publish_cleared_independents(held, {}, "morning", 336) == {}
    assert calls == []  # a held Story never writes a prepublish row here


@pytest.mark.usefixtures("strict_viral_bar")
def test_evening_fb_piece_publishes_when_reel_is_held(monkeypatch):
    from content_generator.scheduler import slots
    sent = []
    monkeypatch.setattr(slots, "_mirror_to_facebook",
                        lambda content, day, slot, **kw: sent.append(kw) or {"success": True})
    fb = _scored("FB native hook", 8.6, 9.3, passed=True)
    assert slots._publish_evening_fb_independent({}, {"growth_reel_fb": fb}, "evening", 1)["success"]
    assert sent and sent[0]["mirror_label"] == "growth_reel_fb"
    sent.clear()
    weak = _scored("FB weak", 8.6, 8.0)
    assert slots._publish_evening_fb_independent({}, {"growth_reel_fb": weak}, "evening", 1) is None
    assert sent == []


def test_retry_counts_a_cleared_story_as_approved_and_runs_morning(monkeypatch):
    from content_generator.scheduler import retry_unposted as ru
    from content_generator.core import editorial_engine
    monkeypatch.setattr(editorial_engine, "approved_assets", lambda content: {})
    approved = ru._approved(_cleared_story_content())
    assert "stories" in approved
    assert ru.slots_for_targets(["ig_story"], set(), approved) == {"morning"}
    assert "carousel" in ru.labels_to_regen(["carousel"], approved, [])


@pytest.mark.usefixtures("strict_viral_bar")
def test_cleared_story_carries_over_midnight(monkeypatch):
    from content_generator.scheduler import retry_unposted as ru
    assert ru.STORY_CARRYOVER_UNTIL_IST == 6
    assert ru.story_carryover_due("2026-12-03", [], _cleared_story_content())
    held = _cleared_story_content()
    held["stories"]["story_1"]["viral_potential"] = {"overall": 7.0, "passed": False}
    assert not ru.story_carryover_due("2026-12-03", [], held)
    live = [{"content_date": "2026-12-03", "slot": "morning", "platform": "instagram_story",
             "status": "VERIFIED_LIVE", "asset": ""}]
    assert not ru.story_carryover_due("2026-12-03", live, _cleared_story_content())


def test_evening_independent_assets_wait_for_the_evening_clock():
    from content_generator.scheduler import retry_unposted as ru
    approved = {"growth_reel_fb": {"x": 1}, "evening_yt_short": {"x": 1}}
    todo = ["reel_1", "evening_fb", "evening_youtube"]
    assert ru.evening_independent_assets(todo, approved, 21, 0) == []
    assert ru.evening_independent_assets(todo, approved, 22, 43) == ["growth_reel_fb", "evening_yt_short"]
    assert ru.evening_independent_assets(["reel_1"], approved, 22, 43) == []


def test_successful_publish_writes_ledger_publish_log_and_posts(tmp_path, monkeypatch):
    from content_generator.publisher import publishing_ledger as pl
    from content_generator.publisher import platform_verification as verifier
    from content_generator.analytics import platform_learning
    monkeypatch.setattr(verifier, "verify_remote_post",
                        lambda platform, record: {"state": "found", "method": "test", "detail": "ok"})
    ledger = tmp_path / "publishing_ledger.json"
    monkeypatch.setattr(pl, "_PATH", ledger)
    monkeypatch.setattr(platform_learning, "LEDGER_PATH", ledger)
    monkeypatch.setattr(platform_learning, "POSTS_PATH", tmp_path / "published_posts.json")
    content = {"date": "2026-12-04", "generation_id": "g", "_asset_metadata": [{"content_id": "c"}]}
    res = pl.publish_with_ledger("threads", content, "generate", 337,
                                 lambda: {"success": True, "media_id": "t-1",
                                          "permalink": "https://www.threads.net/@x/post/1",
                                          "verified_live": True})
    assert res["success"]
    rows = json.loads(ledger.read_text())["records"]
    assert any(r.get("remote_id") == "t-1" for r in rows.values())
    log = json.loads((tmp_path / "publish_log.json").read_text())
    assert log[-1]["platform"] == "threads" and log[-1]["results"]["threads"]["media_id"] == "t-1"
    posts = json.loads((tmp_path / "published_posts.json").read_text())
    assert any(p.get("media_id") == "t-1" for p in posts)


def test_publish_state_files_are_persisted_to_engine_state():
    from content_generator.ops import engine_state
    assert "output/publish_log.json" in engine_state.STATE_PATTERNS
    assert engine_state.LEDGER in engine_state.MERGED and engine_state.POSTS in engine_state.MERGED


# ── Fix 3: LLM routing under 429 storms ─────────────────────────────────────

def test_groq_never_takes_a_21k_token_prompt(monkeypatch):
    from content_generator.providers import groq
    big = ("Rule paragraph that is not a priority line. " * 40 + "\n\n") * 50  # ~21k tokens
    assert len(big) // 4 > 20000
    assert not groq.fits(big, 1500)
    assert groq.fits("short prompt", 800)
    # A mid-size prompt can still be compacted under the 8k limit.
    mid = ("Plain context paragraph. " * 20 + "\n\n") * 50 + "USER REQUEST:\nWrite the reel JSON."
    assert 5000 < len(mid) // 4 + 800 < 12000
    assert groq.fits(mid, 800)
    sent = []
    monkeypatch.setattr(groq._http, "post", lambda *a, **k: sent.append(1))
    monkeypatch.setenv("GROQ_API_KEY", "test-key-not-real")
    text, usage = groq.call(big, 1500)
    assert text is None and usage["status_code"] == 413 and sent == []


def test_big_prompt_routes_to_nvidia_and_gemini_directly():
    from content_generator.providers import llm_router as router
    order = ["xai", "gemini", "groq", "sambanova", "cerebras", "openrouter", "nvidia"]
    big = "x " * 90000
    routed = router.route_for_size(order, big, 1500, "selfcritique_reel_1")
    assert "groq" not in routed
    assert routed[:3] == ["xai", "nvidia", "gemini"]
    assert router.route_for_size(order, "small", 500) == order


def test_groq_oversize_skip_does_not_open_its_circuit(monkeypatch):
    from content_generator.providers import llm_router as router, provider_budget
    monkeypatch.setattr(provider_budget, "record", lambda *a, **k: None)
    state = router._STATES["groq"]
    state.record_success()
    fn = lambda p, m: (None, {"status_code": 413, "model": "", "error": "skipped: ~21223 tokens exceeds 8000"})
    for _ in range(5):
        assert router._try_provider("groq", fn, "p", 100, "x", 2) is None
    assert state.is_available() and state._fail_count == 0


def test_429_storm_fails_over_to_nvidia_early(monkeypatch):
    from content_generator.providers import llm_router as router, provider_budget
    monkeypatch.setattr(provider_budget, "record", lambda *a, **k: None)
    router.reset_cascade_log()
    for st in router._STATES.values():
        st.record_success()
    order = []

    def throttled(name):
        def fn(p, m):
            order.append(name)
            return None, {"status_code": 429, "model": name, "error": "rate limit (per minute)"}
        return fn

    def nvidia(p, m):
        order.append("nvidia")
        return '{"hook": "ok"}', {"model": "nv"}

    providers = [("gemini", throttled("gemini")), ("openrouter", throttled("openrouter")),
                 ("cerebras", throttled("cerebras")), ("huggingface", throttled("huggingface")),
                 ("nvidia", nvidia)]
    data = router._run_cascade(providers, "p", 100, "storm")
    assert data == {"hook": "ok"}
    assert order == ["gemini", "openrouter", "nvidia"]
    for st in router._STATES.values():
        st.record_success()


def test_cerebras_429_does_not_sleep(monkeypatch):
    from content_generator.providers import cerebras

    class Resp:
        status_code = 429
        text = "rate limited"

    monkeypatch.setenv("CEREBRAS_API_KEY", "test-key-not-real")
    monkeypatch.setattr(cerebras, "get_key", lambda: "test-key-not-real", raising=False)
    monkeypatch.setattr(cerebras._http, "post", lambda *a, **k: Resp(), raising=False)
    import time as _t
    monkeypatch.setattr(_t, "sleep", lambda s: (_ for _ in ()).throw(AssertionError("slept")))
    text, usage = cerebras.call("p", 50)
    assert text is None and usage.get("status_code") == 429


def test_5xx_retry_wait_is_short():
    from content_generator.providers import llm_router as router
    assert router._RETRY_WAIT_S <= 5
