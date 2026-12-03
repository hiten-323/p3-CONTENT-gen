"""Threads format: confident hook, 0-1 hashtags, one dated UTM link, no knocking."""
from __future__ import annotations

import json

from content_generator.core.daily_feedback import build_feedback_block
from content_generator.core.utm import default_campaign
from content_generator.core.viral_gate import PASS_MARK
from content_generator.prompts import threads as threads_prompt
from content_generator.publisher.threads_format import (
    hook_from_text,
    hook_is_weak,
    sanitize_text,
    sanitize_threads,
    shop_url,
)


def test_gates_unchanged():
    assert PASS_MARK == 9.0


def test_empty_hook_is_taken_from_the_first_line():
    piece = sanitize_threads({"text": "This Purica jar lists one ingredient.\n\nThe rest of the label is short.", "hook": ""})
    assert piece["hook"] == "This Purica jar lists one ingredient."
    assert hook_from_text(piece["text"]) == piece["hook"]


def test_hedged_and_accusatory_openers_are_rewritten():
    assert hook_is_weak("Unpopular opinion: most brands secretly cut the jar")
    assert hook_is_weak("Did you know other brands hide chicory?")
    out = sanitize_text(
        "Did you know other brands hide chicory?\n\n#One #Two #Three #Four #Five "
        "#Six #Seven #Eight #Nine #Ten #Eleven #Twelve #Thirteen #Fourteen #Fifteen\n"
        "Follow @purepantryprovisions",
        date="2026-11-27",
    )
    assert "did you know" not in out.lower()
    assert "other brands" not in out.lower()
    assert "@purepantryprovisions" not in out.lower()
    tags = [p for p in out.split() if p.startswith("#")]
    assert len(tags) <= 1
    assert "utm_source=threads" in out
    assert f"utm_campaign={default_campaign('threads', date='2026-11-27')}" in out
    assert "purity beans" in out.lower()


def test_threads_prompt_asks_for_confident_hook_one_hashtag_and_utm():
    prompt = threads_prompt.build(("LABEL", "ingredient line"), day=1)
    lowered = prompt.lower()
    assert "0 or 1 hashtag" in lowered or "at most one hashtag" in lowered or "0-1" in lowered
    assert "utm_campaign" in lowered or "dated" in lowered
    assert "never hedge" in lowered or "confident" in lowered
    assert "big coffee hides" not in lowered
    assert "no promotional links" not in lowered


def test_shop_url_is_dated():
    url = shop_url(date="2026-12-01")
    assert "utm_source=threads" in url
    assert "utm_campaign=" in url
    assert "202610" not in url


def test_threads_learning_section_uses_real_hooks(tmp_path, monkeypatch):
    import content_generator.core.daily_feedback as df
    path = tmp_path / "published_posts.json"
    path.write_text(json.dumps([{
        "media_id": "th1", "platform": "threads",
        "published_at": "2026-11-27T10:00:00",
        "hook": "This Purica jar lists one ingredient",
        "measurement_snapshots": [{"window": "24h", "metrics": {"likes": 20, "replies": 4, "views": 300}}],
    }]), encoding="utf-8")
    monkeypatch.setattr(df, "_POSTS_PATH", path)
    block = build_feedback_block("threads", today="2026-11-28")
    assert "MEASURED RESULTS" in block
    assert "Purica" in block
    assert "TOP PERFORMER" in block
