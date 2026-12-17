"""Nightly 17 Dec 2026 zero-post day: brand-rejection regen, feedback routing,
UTM caption tagging, tolerant vision JSON, kept reel render, evening backstop."""
import datetime as dt
import os

import pytest


def test_linkedin_prompt_bans_invented_anecdotes():
    from content_generator.prompts import linkedin
    text = linkedin._build_base(("Label", "Read the label"), "")
    assert "HARD RULE" in text and "NO INVENTED ANECDOTES" in text
    for word in ("buyer", "retailer", "co-packer", "customer", "family"):
        assert word in text


def _lessons():
    return {"lessons": [
        {"id": "growth_reel_fb|generic_hook|generic_hook", "code": "generic_hook", "gate": "generic_hook",
         "label": "growth_reel_fb", "platform": "growth_reel_fb", "last_seen": "2026-12-17",
         "fix": "Open on one concrete jar detail.", "status": "gate_holding"},
        {"id": "growth_reel_fb|llm_viral|llm_viral", "code": "llm_viral", "gate": "llm_viral",
         "label": "growth_reel_fb", "platform": "growth_reel_fb", "last_seen": "2026-12-17",
         "fix": "Give one save reason.", "status": "advisory_published"},
        {"id": "growth_reel_fb|product_truth|product_truth", "code": "product_truth", "gate": "product_truth",
         "label": "growth_reel_fb", "platform": "growth_reel_fb", "last_seen": "2026-12-15",
         "reason": "brand: ['Contains banned claim wording: fresh', 'product truth: published links require utm_source, utm_medium and utm_campaign']",
         "fix": "", "status": "gate_holding"},
        {"id": "linkedin_post|llm_viral|llm_viral", "code": "llm_viral", "gate": "llm_viral",
         "label": "linkedin_post", "platform": "linkedin", "last_seen": "2026-12-17",
         "fix": "The founder story angle is strong. Sharpen the hook around the label.", "status": "advisory_published"},
        {"id": "linkedin_post|product_truth|product_truth", "code": "product_truth", "gate": "product_truth",
         "label": "linkedin_post", "platform": "linkedin", "last_seen": "2026-12-17",
         "feedback": "Lead with the retail friction point shop owners face.",
         "fix": "Judge: the founder story format grounds the brand.", "status": "gate_holding"},
    ]}


@pytest.fixture
def lessons_dir(tmp_path, monkeypatch):
    import json
    from content_generator.core import daily_feedback as df
    (tmp_path / "obstacle_lessons.json").write_text(json.dumps(_lessons()))
    (tmp_path / "published_posts.json").write_text("[]")
    monkeypatch.setattr(df, "_LEARNING_DIR", tmp_path)
    monkeypatch.setattr(df, "_POSTS_PATH", tmp_path / "published_posts.json")
    monkeypatch.setattr(df, "_LESSONS_PATH", tmp_path / "obstacle_lessons.json")
    return tmp_path


def test_growth_reel_fb_feedback_includes_product_truth(lessons_dir):
    from content_generator.core.daily_feedback import build_feedback_block
    block = build_feedback_block("growth_reel_fb", "2026-12-17")
    assert "product_truth" in block
    assert "utm_source" in block


def test_linkedin_feedback_drops_founder_story_praise(lessons_dir):
    from content_generator.core.daily_feedback import build_feedback_block
    block = build_feedback_block("linkedin_post", "2026-12-17")
    assert "founder story angle is strong" not in block.lower()
    assert "founder story format" not in block.lower()
    assert "Sharpen the hook around the label." in block


def test_growth_reel_fb_caption_link_gets_facebook_utm():
    from content_generator.scheduler import daily
    piece = {"caption": "Purista caption text.\n\nShop Purity Beans: https://p3online.in",
             "cta": "Shop Purity Beans: https://p3online.in", "featured_product": "Purista",
             "script": [{"on_screen": "ONE INGREDIENT", "spoken": "x"}]}
    daily._inject_brand_into_piece("growth_reel_fb", piece)
    assert "utm_source=facebook" in piece["caption"]
    assert "utm_medium=" in piece["caption"] and "utm_campaign=" in piece["caption"]
    assert "http" not in piece["script"][0]["on_screen"]


def test_brand_rejected_linkedin_is_queued_outside_window(monkeypatch):
    from content_generator.scheduler import retry_unposted as ru
    content = {"linkedin_post": {"hook": "A Mumbai retailer held our prototype jar", "body": "x"}}
    monkeypatch.setattr(ru, "brand_rejection_reasons",
                        lambda label, piece: ["product truth: unverifiable anecdote"] if label == "linkedin_post" and piece else [])
    queued = ru.brand_rejected_labels(content, [])
    assert "linkedin_post" in queued
    live = [{"slot": "generate", "platform": "linkedin", "asset": "", "status": "VERIFIED_LIVE"}]
    assert "linkedin_post" not in ru.brand_rejected_labels(content, live)
    content["brand_regen_rounds"] = {"linkedin_post": ru.BRAND_REGEN_MAX_ROUNDS}
    assert "linkedin_post" not in ru.brand_rejected_labels(content, [])


def test_saved_17_dec_linkedin_is_brand_rejected():
    import json
    path = "/tmp/p3es1217/output/content_2026-12-17.json"
    if not os.path.exists(path):
        pytest.skip("engine-state snapshot not on this box")
    from content_generator.scheduler import retry_unposted as ru
    piece = json.load(open(path))["linkedin_post"]
    reasons = ru.brand_rejection_reasons("linkedin_post", piece)
    assert reasons and any("anecdote" in r for r in reasons)


TOLERANT = [
    ('{"score": 8.2, "issues": ["jar small"]}', 8.2),
    ('{"score": 6.0 "thumb_stop": 5.0, "issues": ["too much copy",]}', 5.0),
    ("{'score': 8.0, 'issues': ['ok']}", 8.0),
    ('Result:\n```json\n{"score": 7.5, "issues": ["The jar is \"small\", flat" "text"]}\n```', 7.5),
]


@pytest.mark.parametrize("reply,expected", TOLERANT)
def test_vision_reply_parsed_tolerantly(reply, expected):
    from content_generator.creative import visual_gate as vg
    score, _issues = vg._parse(reply)
    assert score == pytest.approx(expected)


def test_vision_reply_without_score_still_fails():
    from content_generator.creative import visual_gate as vg
    with pytest.raises(ValueError):
        vg._parse("I cannot evaluate this image.")


def test_kept_passed_render_reused_only_if_gate_passes(tmp_path, monkeypatch):
    from content_generator.creative import ad_creator as ac
    monkeypatch.setenv("CREATIVE_OUTPUT_DIR", str(tmp_path))
    kept = ac.passed_copy_path(str(tmp_path / "growth_reel_day350_2026-12-17_ad.mp4"))
    open(kept, "wb").write(b"0" * 20_000)
    assert ac.reuse_passed_render("growth_reel", 350, "2026-12-17", gate=lambda p: {"passed": True}) == kept
    assert ac.reuse_passed_render("growth_reel", 350, "2026-12-17",
                                  gate=lambda p: {"passed": False, "reasons": ["aesthetic_below_8.0:5.0"]}) is None
    assert ac.reuse_passed_render("reel_1", 350, "2026-12-17", gate=lambda p: {"passed": True}) is None


def test_upload_transfer_retries_400(tmp_path, monkeypatch):
    from content_generator.publisher import instagram as ig
    video = tmp_path / "r.mp4"
    video.write_bytes(b"0" * 100)
    monkeypatch.setenv("INSTAGRAM_ACCOUNT_ID", "1")
    monkeypatch.setenv("INSTAGRAM_ACCESS_TOKEN", "t")
    monkeypatch.setattr(ig.meta_graph if hasattr(ig, "meta_graph") else ig, "graph_request",
                        lambda *a, **k: {"id": "c1", "uri": "https://upload"}, raising=False)
    calls = []

    class Resp:
        def __init__(self, code):
            self.status_code = code
    import requests

    def fake_post(uri, headers=None, data=None, timeout=None):
        calls.append(uri)
        return Resp(400 if len(calls) == 1 else 200)
    monkeypatch.setattr(requests, "post", fake_post)
    from content_generator.publisher import meta_graph
    monkeypatch.setattr(meta_graph, "graph_request", lambda *a, **k: {"id": "c1", "uri": "https://upload"})
    monkeypatch.setattr(meta_graph, "wait_for_container", lambda *a, **k: None)
    monkeypatch.setattr(ig, "_publish_container", lambda *a, **k: {"success": True, "media_id": "m"})
    res = ig._post_direct_binary(str(video), {"media_type": "REELS"}, label="reel")
    assert res.get("success") is True
    assert len(calls) == 2


IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def _utc(y, m, d, hh, mm):
    return dt.datetime(y, m, d, hh, mm, tzinfo=IST).astimezone(dt.timezone.utc).isoformat().replace("+00:00", "Z")


def test_evening_backstop_decision():
    from content_generator.scheduler import evening_backstop as eb
    day = dt.datetime(2026, 12, 17, 22, 10, tzinfo=IST)
    morning = [{"created_at": _utc(2026, 12, 17, 12, 7), "event": "schedule", "status": "completed"}]
    assert eb.decide(day, morning) == "dispatch"
    assert eb.decide(day.replace(hour=21, minute=50), morning) == "skip:before_2205_ist"
    evening = morning + [{"created_at": _utc(2026, 12, 17, 21, 58), "event": "schedule", "status": "in_progress"}]
    assert eb.decide(day, evening) == "skip:evening_run_started"
    dispatched = morning + [{"created_at": _utc(2026, 12, 17, 22, 6), "event": "workflow_dispatch",
                             "status": "queued", "display_title": "evening"}]
    assert eb.decide(day.replace(minute=20), dispatched).startswith("skip:")
    assert eb.decide(day, morning, evening_targets_pending=False) == "skip:evening_targets_done"
    yesterday = [{"created_at": _utc(2026, 12, 16, 23, 0), "event": "schedule", "status": "completed"}]
    assert eb.decide(day, yesterday) == "dispatch"
