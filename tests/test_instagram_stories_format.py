"""Instagram Stories format, early scoring, and 18-23.9h measurement window."""
from __future__ import annotations

import inspect
import json

from content_generator.analytics import platform_learning as pl
from content_generator.core.utm import default_campaign
from content_generator.core.viral_gate import PASS_MARK
from content_generator.prompts import stories as stories_prompt
from content_generator.publisher.product_links import story_link_line, story_link_sticker_url
from content_generator.publisher.story_copy import STORY_COPY_BANK, sanitize_story_line
from content_generator.scheduler import daily as daily_sched


def test_gates_unchanged():
    assert PASS_MARK == 9.0


def test_stories_are_scored_before_linkedin_and_youtube():
    src = inspect.getsource(daily_sched._do_editorial)
    i_stories = src.index('("stories"')
    i_li = src.index('("linkedin_post"')
    i_yt = src.index('("yt_short"')
    assert i_stories < i_li < i_yt


def test_story_window_is_eighteen_to_just_under_twenty_four_hours():
    assert pl.STORY_WINDOW_MIN_HOURS == 18
    assert 23.0 <= pl.STORY_WINDOW_MAX_HOURS < 24


def test_story_sanitize_drops_dense_prices_hashtags_and_comment_ctas():
    raw = "₹309 a cup #CoffeeLabel Comment TRY for the link, and these beans are fresh."
    out = sanitize_story_line(raw, max_words=12)
    assert "#" not in out
    assert "comment" not in out.lower()
    assert "₹" not in out
    assert "bean" not in out.lower()
    assert len(out.split()) <= 12


def test_story_link_sticker_has_dated_utm_and_no_comment_cta():
    url = story_link_sticker_url(date="2026-11-27")
    assert "utm_source=instagram" in url
    assert "utm_medium=story" in url
    assert f"utm_campaign={default_campaign('instagram', date='2026-11-27')}" in url
    line = story_link_line("Comment LINK for the shop #Coffee", date="2026-11-27")
    assert "comment" not in line.lower()
    assert "#" not in line
    assert "utm_campaign=" in line
    assert "p3online.in" in line


def test_stories_prompt_is_minimal_and_bans_prices_hashtags_comment_ctas():
    prompt = stories_prompt.build(day=1)
    assert "STORY FORMAT" in prompt
    assert "hashtag" in prompt.lower()
    assert "dated" in prompt.lower() or "utm_campaign" in prompt.lower()
    assert "Real product photo" in prompt or "real product photo" in prompt.lower()


def test_story_bank_has_no_bean_health_or_price_claims():
    from content_generator.core.claim_verifier import verify_claims
    blob = " ".join(h + " " + s for h, s in STORY_COPY_BANK)
    import re
    assert not re.search(r"(?<![Pp]urity )\bbeans?\b", blob, re.I)
    assert "crash" not in blob.lower()
    assert "₹" not in blob
    for h, s in STORY_COPY_BANK:
        assert not verify_claims(f"{h}. {s}")


def test_story_due_at_nineteen_hours_not_missed(tmp_path, monkeypatch):
    import datetime as dt
    posts_path = tmp_path / "published_posts.json"
    now = dt.datetime(2026, 11, 28, 5, 0, tzinfo=dt.timezone.utc)
    published = now - dt.timedelta(hours=19)
    posts_path.write_text(json.dumps([{
        "media_id": "story1", "asset_id": "ig_story_1", "platform": "instagram_story",
        "published_at": published.isoformat(),
        "insights_recorded": False, "measurement_snapshots": [],
        "fetch_attempts_by_window": {}, "failed_windows": [],
    }]), encoding="utf-8")
    monkeypatch.setattr(pl, "POSTS_PATH", posts_path)
    monkeypatch.setattr(pl, "_fetch_platform_metrics", lambda post: ({"views": 40, "replies": 2}, "ok"))
    result = pl.fetch_pending_platform_metrics(now=now)
    row = json.loads(posts_path.read_text(encoding="utf-8"))[0]
    assert result["snapshots"] == 1
    assert row["measurement_snapshots"][0]["window"] == "24h"
    assert row["measurement_snapshots"][0]["actual_age_hours"] == 19
