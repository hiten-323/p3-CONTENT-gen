"""Learning loop must carry real signal into tomorrow's prompt (1 Dec 2026 audit)."""
from __future__ import annotations

import json

from content_generator.analytics import insights_fetcher, platform_learning
from content_generator.analytics.creative_meta import creative_summary
from content_generator.core import daily_feedback
from content_generator.core.obstacle_lessons import _MAX_COUNT, compact_lessons
from content_generator.ops.ledger_sync import merge_lessons


def _canon(count=5, last="2026-11-30"):
    return {"id": "instagram|generic_hook|generic_hook", "platform": "instagram", "gate": "generic_hook",
            "code": "generic_hook", "reason": "generic hook", "count": count, "last_seen": last}


def _legacy(i, count=3):
    return {"id": f"instagram|generic_hook|old free text {i}", "platform": "instagram", "gate": "generic_hook",
            "reason": "the hook is generic", "feedback": "generic hook", "count": count, "last_seen": "2026-11-01"}


def test_compaction_is_idempotent_and_does_not_reinflate_counts():
    data = {"lessons": [_canon(5)] + [_legacy(i) for i in range(50)]}
    once = compact_lessons(data)
    twice = compact_lessons(once)
    assert once == twice
    row = once["lessons"][0]
    # The canonical row already absorbed the legacy history on an earlier save.
    assert row["count"] == 5


def test_engine_state_merge_with_legacy_rows_stays_small_and_stable():
    local = compact_lessons({"lessons": [_canon(7)]})
    remote = {"lessons": [_canon(7)] + [_legacy(i) for i in range(2000)]}
    merged = merge_lessons(local, remote)
    assert len(merged["lessons"]) == 1
    assert merged["lessons"][0]["count"] == 7
    again = merge_lessons(merged, remote)
    assert again["lessons"][0]["count"] == 7


def test_legacy_rows_fold_once_and_counts_are_clamped():
    folded = compact_lessons({"lessons": [_legacy(i, 2) for i in range(4)]})
    assert folded["lessons"][0]["count"] == 8
    huge = compact_lessons({"lessons": [_canon(2_865_642)]})
    # A count at the cap is rebased to the days the lesson was seen, not kept at 9999.
    assert huge["lessons"][0]["count"] < _MAX_COUNT


def _post(platform, published_at, hook, metrics):
    # 9 Dec: measured results are per content type, so the evening Short reads its own posts.
    return {"platform": platform, "published_at": published_at, "hook": hook, "format": "evening_yt_short",
            "measurement_snapshots": [{"window": "24h", "metrics": metrics}]}


def test_feedback_widens_window_and_names_winner_without_raw_counts(tmp_path, monkeypatch):
    posts = [
        _post("youtube", "2026-11-12T08:00:00", "The coffee mistake every kitchen makes", {"views": 405}),
        _post("youtube", "2026-11-13T08:00:00", "Read this jar label tonight", {"views": 8}),
        _post("youtube", "2026-11-14T08:00:00", "youtube_short", {"views": 900}),
        _post("youtube", "2026-11-15T08:00:00", "This 100% pure jar is fresh", {"views": 999}),
    ]
    lessons = {"lessons": [dict(_canon(2_000_000, "2026-11-30"), platform="youtube",
                                fix="later draft passed the same gates")]}
    (tmp_path / "p.json").write_text(json.dumps(posts))
    (tmp_path / "l.json").write_text(json.dumps(lessons))
    monkeypatch.setattr(daily_feedback, "_POSTS_PATH", tmp_path / "p.json")
    monkeypatch.setattr(daily_feedback, "_LESSONS_PATH", tmp_path / "l.json")
    block = daily_feedback.build_feedback_block("evening_yt_short", "2026-12-01")
    assert "LAST 30 DAYS" in block
    assert "The coffee mistake every kitchen makes" in block
    assert "Read this jar label tonight" in block
    assert "youtube_short" not in block            # label is not a hook
    assert "100%" not in block and "fresh" not in block.lower()
    assert "2000000" not in block and "x," not in block
    assert "later draft passed" not in block
    assert "concrete jar" in block                 # default fix replaces a non-fix
    assert len(block) <= 900


def test_creative_summary_and_sync_fill_hook():
    content = {"threads_post": {"text": "Your label lists two things.\nSecond line", "cta": "Tell me yours"}}
    summary = creative_summary(content, "threads", "")
    assert summary["hook"] == "Your label lists two things."
    post = {"hook": "", "topic": "", "format": "generate"}
    assert platform_learning._apply_creative(post, {"creative": dict(summary, format="threads_post")})
    assert post["hook"] == "Your label lists two things." and post["format"] == "threads_post"


def test_finish_attempt_persists_creative(tmp_path, monkeypatch):
    from content_generator.publisher import publishing_ledger as ledger
    monkeypatch.setattr(ledger, "_PATH", tmp_path / "ledger.json")
    monkeypatch.setattr("content_generator.publisher.platform_verification.verify_remote_post",
                        lambda platform, record: {"state": "found", "method": "test"})
    ticket = {"allowed": True, "key": "2026-12-01|evening|threads|pb_x",
              "record": {"platform": "threads", "attempt_count": 1, "content_date": "2026-12-01"}}
    saved = ledger.finish_attempt(ticket, {"success": True, "post_id": "1", "creative": {"hook": "H"}})
    assert saved["creative"] == {"hook": "H"}


def test_meta_metric_names_are_current():
    assert "post_impressions" not in platform_learning.FB_POST_METRICS
    assert "post_engaged_users" not in platform_learning.FB_POST_METRICS
    assert "post_media_view" in platform_learning.FB_POST_METRICS
    assert "impressions" not in insights_fetcher.ACCOUNT_METRICS


def test_account_metric_failures_do_not_block_media_reads(monkeypatch):
    insights_fetcher._reset_circuit()
    for _ in range(insights_fetcher._MAX_CONSECUTIVE_FAILURES):
        insights_fetcher._note_failure("acct/insights", "(#100) The value must be a valid insights metric")
    assert insights_fetcher._circuit_open
    insights_fetcher._release_breaker_after_account_metrics()
    assert not insights_fetcher._circuit_open
    insights_fetcher._reset_circuit()
