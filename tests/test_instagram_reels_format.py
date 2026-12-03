"""Instagram Reels format, morning-window, and copy-contract tests."""
from __future__ import annotations

import datetime as dt

from content_generator.core import reel_schedule as rs
from content_generator.core.daily_feedback import build_feedback_block
from content_generator.core.utm import default_campaign
from content_generator.core.viral_gate import HOOK_TEMPLATES, PASS_MARK
from content_generator.prompts import reels as reels_prompt
from content_generator.publisher.reels_format import (
    hook_is_repeated,
    hook_is_weak,
    sanitize_caption,
    sanitize_cta,
    sanitize_hook,
    sanitize_reel,
    shop_url,
)


def test_gates_unchanged():
    assert PASS_MARK == 9.0


def test_repeated_label_hook_is_banned_and_rewritten():
    raw = "I read the label so you don't have to: this jar is honest."
    assert hook_is_repeated(raw)
    assert hook_is_weak(raw)
    out = sanitize_hook(raw, fallback="This Purica jar lists one ingredient")
    assert "read the label so you" not in out.lower()
    assert "Purica" in out
    # The viral-gate template bank must not keep priming this hook.
    blob = " ".join(HOOK_TEMPLATES.get("reel", []) if isinstance(HOOK_TEMPLATES, dict) else sum(HOOK_TEMPLATES.values(), []) if isinstance(HOOK_TEMPLATES, dict) else [])
    # HOOK_TEMPLATES is format -> list
    from content_generator.core import viral_gate as vg
    templates = " ".join(vg.HOOK_TEMPLATES.get("reel", vg.HOOK_TEMPLATES.get("reels", [])))
    if not templates:
        templates = " ".join(str(v) for v in vg.HOOK_TEMPLATES.values()) if isinstance(vg.HOOK_TEMPLATES, dict) else " ".join(vg.HOOK_TEMPLATES)
    assert "i read the label so you" not in templates.lower()


def test_cta_drops_ig_handle_and_caption_has_utm_and_hashtag_cap():
    raw = (
        "I read the label so you don't have to.\n\n"
        "This coffee bean mix costs ₹8–12 a cup. Follow @purepantryprovisions\n"
        "#One #Two #Three #Four #Five #Six #Seven"
    )
    out = sanitize_caption(raw, hook="This Purica jar lists one ingredient.", cta="Follow @purepantryprovisions", date="2026-11-27")
    assert "@purepantryprovisions" not in out.lower()
    assert "bean" not in out.lower() or "purity beans" in out.lower()
    assert "₹8" not in out and "8–12" not in out
    assert "Purity Beans" in out
    assert "utm_source=instagram" in out
    assert "utm_medium=reel" in out
    campaign = default_campaign("instagram", date="2026-11-27")
    assert f"utm_campaign={campaign}" in out
    tags = [p for p in out.split() if p.startswith("#")]
    assert 3 <= len(tags) <= 5
    assert any(t.lower() == "#puritybeans" for t in tags)
    assert "Save this" in sanitize_cta("Follow @purepantryprovisions")


def test_verified_ultra_blend_per_cup_is_kept():
    text = "Retail Ultra Blend 100g at ₹309 makes at least 66 cups, about ₹5 a cup."
    out = sanitize_caption(text, date="2026-11-27")
    assert "₹309" in out and "66 cups" in out


def test_sanitize_reel_piece_and_shop_url():
    piece = sanitize_reel({
        "hook": "I read the label so you don't have to",
        "hook_text_overlay": "One ingredient on Purica",
        "cta": "Follow @purepantryprovisions",
        "caption": "Bean story. #A #B #C #D #E #F",
        "hashtags": ["#A", "#B", "#C", "#D", "#E", "#F"],
    }, date="2026-12-01")
    assert not hook_is_repeated(piece["hook"])
    assert "@purepantryprovisions" not in piece["cta"].lower()
    assert 3 <= len(piece["hashtags"]) <= 5
    url = shop_url(date="2026-12-01")
    assert url.startswith("https://p3online.in")
    assert "utm_campaign=" in url


def test_growth_reel_window_stays_open_after_18_until_evening_slot():
    assert rs.reel_window_open("growth_reel", 18, 30)
    assert rs.GROWTH_REEL_CUTOFF_IST == (21, 53)
    assert rs.MAX_REELS_PER_DAY == 2
    assert rs.MIN_REEL_GAP_HOURS == 3


def test_reels_prompt_enforces_format_and_bans():
    prompt = reels_prompt.build("reel_1", ("tension", "x"), "21:53", "", "", 1)
    assert "REELS FORMAT" in prompt
    assert "@purepantryprovisions" not in prompt
    assert "3-5 hashtags" in prompt
    assert "I read the label so you don't have to" in prompt  # as a banned example
    lowered = prompt.lower()
    # meritorious praise no longer asks for "bean"
    assert "merits (bean," not in lowered


def test_reels_learning_section_is_present_in_daily_feedback(tmp_path, monkeypatch):
    """Reels share the Instagram platform bucket; the next-day block must name the winner."""
    import content_generator.core.daily_feedback as df
    posts_path = tmp_path / "published_posts.json"
    import json
    posts_path.write_text(json.dumps([{
        "media_id": "ig_reel_1",
        "platform": "instagram",
        "format": "reel",
        "published_at": "2026-11-27T04:30:00+00:00",
        "hook": "This Purica jar lists one ingredient",
        "measurement_snapshots": [{"window": "24h", "metrics": {"likes": 40, "comments": 6, "views": 800, "saves": 12}}],
    }]), encoding="utf-8")
    monkeypatch.setattr(df, "_POSTS_PATH", posts_path)
    block = build_feedback_block("instagram", today="2026-11-28")
    assert "MEASURED RESULTS" in block
    assert "Purica" in block
    assert "TOP PERFORMER" in block
