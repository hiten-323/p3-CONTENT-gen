"""DCG-22: refreshed Shopify price snapshot + freshness check; owner override for every content type.

Everything is mocked: no network, no platform calls, no LLM.
"""
import datetime as dt
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from content_generator.core import owner_override as oo  # noqa: E402
from content_generator.core import price_truth as pt  # noqa: E402
from content_generator.scheduler import owner_override_publish as runner  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
ALL_LABELS = {"reel_1", "growth_reel", "growth_reel_fb", "instagram_post", "carousel",
              "facebook_post", "linkedin_post", "yt_short", "evening_yt_short"}


@pytest.fixture(autouse=True)
def _reset():
    oo.deactivate()
    yield
    oo.deactivate()


# ── prices ────────────────────────────────────────────────────────────────────
def test_snapshot_has_every_sku_and_the_live_bold_prices():
    snap = json.loads((ROOT / "config" / "shopify_prices.json").read_text(encoding="utf-8"))
    assert set(snap["products"]) == set(pt.HANDLE_TO_SLUG.values())
    bold = {v["title"]: v["price"] for v in snap["products"]["bold"]["variants"]}
    assert bold == {"50 gms": 215.0, "100 gms": 329.0}  # live store 8 Dec 2026; the old file said 239/369
    for product in snap["products"].values():
        assert product["variants"] and all(v["price"] > 0 for v in product["variants"])
    assert snap["source"] in ("public_products_json", "shopify_admin_api")
    assert dt.datetime.fromisoformat(snap["fetched_at"]).year >= 2026


def test_current_bold_price_passes_and_an_invented_one_does_not():
    assert not pt.price_findings("Bold 100g is ₹329 on p3online.in.")
    assert pt.price_findings("Bold 100g is just ₹349 today.")


def _write_snapshot(tmp_path, when):
    path = tmp_path / "shopify_prices.json"
    path.write_text(json.dumps({"source": "x", "fetched_at": when.isoformat(), "products": {}}), encoding="utf-8")
    return path


def test_freshness_check_flags_an_old_snapshot_and_passes_a_new_one(tmp_path):
    now = dt.datetime(2026, 12, 8, tzinfo=dt.timezone.utc)
    path = _write_snapshot(tmp_path, now - dt.timedelta(days=3))
    assert pt.snapshot_age_days(path, now) == pytest.approx(3.0, abs=0.01)
    assert pt.stale_snapshot_warning(path, now) == ""
    _write_snapshot(tmp_path, now - dt.timedelta(days=55))
    warn = pt.stale_snapshot_warning(path, now)
    assert "55 days old" in warn and "refresh" in warn


def test_freshness_check_reports_a_missing_or_unreadable_snapshot(tmp_path):
    assert pt.snapshot_age_days(tmp_path / "nope.json") is None
    assert "missing" in pt.stale_snapshot_warning(tmp_path / "nope.json")
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert pt.snapshot_age_days(bad) is None


def test_daily_refresh_logs_a_stale_warning_but_never_raises(monkeypatch, caplog):
    from content_generator.core import price_truth
    from content_generator.scheduler import daily
    monkeypatch.setattr(price_truth, "refresh", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("offline")))
    monkeypatch.setattr(price_truth, "stale_snapshot_warning", lambda *a, **k: "shopify_prices.json is 99 days old")
    with caplog.at_level("ERROR"):
        daily._refresh_shopify_prices()
    assert "STALE" in caplog.text


# ── owner override: every content type, nothing else relaxed ──────────────────
def test_every_content_type_is_a_valid_target_and_order_covers_all():
    assert set(oo.TARGET_PLATFORM) == ALL_LABELS
    assert set(oo.ORDER) == ALL_LABELS and len(oo.ORDER) == len(ALL_LABELS)
    assert set(oo.parse_targets(", ".join(sorted(ALL_LABELS)))) == ALL_LABELS
    assert oo.parse_targets("evening_yt_short, carousel, instagram_post")[:3] == \
        ["instagram_post", "carousel", "evening_yt_short"]


@pytest.mark.parametrize("name", ["threads_post", "stories", "blog_post", "reel_2", "whatever"])
def test_other_content_types_still_cannot_be_overridden(name):
    with pytest.raises(ValueError):
        oo.parse_targets(name)
    with pytest.raises(ValueError):
        oo.activate([name], "2026-12-08", "ok")


def test_waiver_only_lifts_the_viral_hold_for_the_named_new_labels():
    from content_generator.core.publish_bar import quality_block
    piece = {"editorial_score": {"overall": 8.3}, "viral": {"overall": 6.0, "honesty": []},
             "hook": "Read the jar.", "ladder_exhausted": True, "publish_blocked": "ladder_exhausted"}
    assert quality_block(piece, "carousel")  # normal path: held
    oo.activate(["carousel", "evening_yt_short"], "2026-12-08", "owner approved")
    assert quality_block(piece, "carousel") == ""
    assert quality_block(piece, "evening_yt_short") == ""
    assert quality_block(piece, "instagram_post")  # not named: still held
    assert quality_block(piece, "facebook_post")
    low = dict(piece, editorial_score={"overall": 7.9})
    assert "8.0" in quality_block(low, "carousel")  # editorial floor is never waived
    bad = dict(piece, hook="Now 100% pure coffee")
    assert "honesty" in quality_block(bad, "evening_yt_short")  # the 100% ban still applies


def test_audit_stamp_is_per_asset_and_never_marks_a_sibling():
    oo.activate(["carousel", "evening_yt_short"], "2026-12-08", "owner approved")
    assert oo.audit_for_platform("instagram", "carousel")["label"] == "carousel"
    assert oo.audit_for_platform("instagram", "instagram_post") is None
    assert oo.audit_for_platform("youtube", "evening_yt_short")["label"] == "evening_yt_short"
    assert oo.audit_for_platform("youtube", "yt_short") is None
    assert oo.audit_for_platform("youtube")["label"] == "evening_yt_short"  # legacy row without an asset
    assert oo.audit_for_platform("linkedin", "") is None


def test_dated_utm_platforms_for_new_labels():
    piece = {"cta": "Shop https://p3online.in/products/bold"}
    assert runner.add_dated_utm(piece, "carousel", "2026-12-08") == 1
    assert "utm_source=instagram" in piece["cta"]
    piece = {"cta": "Shop https://p3online.in/products/bold"}
    runner.add_dated_utm(piece, "evening_yt_short", "2026-12-08")
    assert "utm_source=youtube" in piece["cta"]


# ── runner paths (all mocked) ─────────────────────────────────────────────────
class _Ledger:
    def __init__(self):
        self.calls = []

    def __call__(self, platform, content, slot, day, publish, asset=""):
        self.calls.append({"platform": platform, "slot": slot, "asset": asset, "content": content})
        return publish()


@pytest.fixture
def ledger(monkeypatch):
    from content_generator.publisher import publishing_ledger
    led = _Ledger()
    monkeypatch.setattr(publishing_ledger, "publish_with_ledger", led)
    return led


def _approve(monkeypatch, **pieces):
    from content_generator.core import editorial_engine
    monkeypatch.setattr(editorial_engine, "approved_assets", lambda content: dict(pieces))


@pytest.mark.parametrize("label,other", [("instagram_post", "carousel"), ("carousel", "instagram_post")])
def test_instagram_feed_posts_only_the_named_piece_in_the_morning_slot(monkeypatch, ledger, label, other):
    from content_generator.publisher import instagram
    posted = []
    _approve(monkeypatch, instagram_post={"caption": "p"}, carousel={"slides": [1]})
    monkeypatch.setattr(instagram, "is_configured", lambda: True)
    monkeypatch.setattr(instagram, "_find_carousel_images", lambda c: [])
    monkeypatch.setattr(instagram, "post_content", lambda c, day=0: posted.append(c) or {"success": True, "media_id": "1"})
    from content_generator.core import instagram_pause
    monkeypatch.setattr(instagram_pause, "instagram_paused", lambda: False)
    res = runner._publish_text_or_video(label, {"date": "2026-12-08"}, 341, "2026-12-08")
    assert res["success"] is True
    assert ledger.calls == [{"platform": "instagram", "slot": "morning", "asset": label, "content": ledger.calls[0]["content"]}]
    assert posted[0][label] and posted[0][other] == {}


def test_a_piece_the_gates_did_not_approve_is_never_published(monkeypatch, ledger):
    _approve(monkeypatch, carousel={"slides": [1]})
    res = runner._publish_text_or_video("instagram_post", {}, 341, "2026-12-08")
    assert res["success"] is False and "did not pass the canonical gate" in res["error"]
    res = runner._publish_text_or_video("evening_yt_short", {}, 341, "2026-12-08")
    assert res["success"] is False
    assert ledger.calls == []


def test_instagram_jar_provenance_check_still_runs(monkeypatch, ledger):
    from content_generator.publisher import instagram
    from content_generator.creative import jar_provenance
    from content_generator.core import instagram_pause
    _approve(monkeypatch, carousel={"slides": [1]})
    monkeypatch.setattr(instagram, "is_configured", lambda: True)
    monkeypatch.setattr(instagram, "_find_carousel_images", lambda c: ["a.jpg"])
    monkeypatch.setattr(instagram, "post_content", lambda *a, **k: pytest.fail("must not post"))
    monkeypatch.setattr(instagram_pause, "instagram_paused", lambda: False)
    monkeypatch.setattr(jar_provenance, "verify_creative_suite", lambda imgs: (False, ["not a real jar"]))
    res = runner._publish_text_or_video("carousel", {}, 341, "2026-12-08")
    assert res["success"] is False and "real_jar_unverified" in res["error"]
    assert ledger.calls == []


def test_facebook_pieces_use_the_scheduler_paths_and_slots(monkeypatch):
    from content_generator.scheduler import slots
    seen = {}
    _approve(monkeypatch, facebook_post={"body": "b"}, growth_reel_fb={"caption": "c"})
    monkeypatch.setattr(slots, "_mirror_to_facebook",
                        lambda content, day, slot, **k: seen.update(post=(slot, content["facebook_post"])) or {"success": True})
    monkeypatch.setattr(slots, "_publish_evening_fb_independent",
                        lambda content, approved, slot, day, only_asset="": seen.update(fb=(slot, only_asset)) or {"success": True})
    assert runner._publish_text_or_video("facebook_post", {}, 341, "2026-12-08")["success"]
    assert runner._publish_text_or_video("growth_reel_fb", {}, 341, "2026-12-08")["success"]
    assert seen["post"] == ("morning", {"body": "b"})
    assert seen["fb"] == ("evening", "growth_reel_fb")


def test_growth_reel_uses_the_morning_slot_and_reel_1_the_evening_slot(monkeypatch):
    from content_generator.scheduler import slots
    got = []
    _approve(monkeypatch, growth_reel={"caption": "g"}, reel_1={"caption": "r"})
    monkeypatch.setattr(slots, "_publish_slot_reel",
                        lambda slot, day, content, approved, d, only_asset="", **k:
                        got.append((slot, only_asset, k)) or {"result": {"success": True}, "chosen": only_asset})
    assert runner._publish_reel({}, 341, "2026-12-08", "growth_reel")["success"]
    assert runner._publish_reel({}, 341, "2026-12-08", "reel_1")["success"]
    assert [(s, o) for s, o, _ in got] == [("morning", "growth_reel"), ("evening", "reel_1")]
    assert all(k == {"allow_image_fallback": False, "mirror_facebook": False} for _, _, k in got)


def _short_setup(monkeypatch, tmp_path, build):
    from content_generator.creative import short_video
    from content_generator.publisher import youtube
    from content_generator.scheduler import slots
    creative = tmp_path / "creative"
    creative.mkdir()
    monkeypatch.setenv("CREATIVE_OUTPUT_DIR", str(creative))
    (creative / "short_video_day341_2026-12-08.mp4").write_bytes(b"YT_SHORT_RENDER")
    (creative / "short_video_day341_2026-12-08_ad.mp4").write_bytes(b"YT_SHORT_AD")
    (creative / "reel_1_video_day341_2026-12-08.mp4").write_bytes(b"REEL")
    monkeypatch.setattr(youtube, "is_configured", lambda: True)
    monkeypatch.setattr(short_video, "build_short_video", build)
    uploaded = []

    def upload(content, approved, slot, day, only_asset=""):
        uploaded.append((only_asset, Path(youtube.find_native_short(content)).read_bytes()))
        return {"success": True, "video_id": "abc"}

    monkeypatch.setattr(slots, "_publish_evening_youtube", upload)
    return creative, uploaded


def test_evening_short_uploads_its_own_render_never_the_yt_short_one(monkeypatch, tmp_path):
    def build(piece, day, label="short_video", on_date=None):
        out = Path(os.environ["CREATIVE_OUTPUT_DIR"]) / f"short_video_day{day}_{on_date.isoformat()}_ad.mp4"
        out.write_bytes(b"EVENING_RENDER")
        return str(out)

    creative, uploaded = _short_setup(monkeypatch, tmp_path, build)
    _approve(monkeypatch, evening_yt_short={"title": "t", "scenes": [1, 2, 3]})
    res = runner._publish_text_or_video("evening_yt_short", {"date": "2026-12-08"}, 341, "2026-12-08")
    assert res["success"] is True
    assert uploaded == [("evening_yt_short", b"EVENING_RENDER")]
    # the stored yt_short render and the reel are back, byte for byte, with nothing left behind
    assert (creative / "short_video_day341_2026-12-08.mp4").read_bytes() == b"YT_SHORT_RENDER"
    assert (creative / "short_video_day341_2026-12-08_ad.mp4").read_bytes() == b"YT_SHORT_AD"
    assert (creative / "reel_1_video_day341_2026-12-08.mp4").read_bytes() == b"REEL"
    assert not list(creative.glob("*.held_by_override"))


def test_evening_short_render_failure_fails_closed_and_restores_files(monkeypatch, tmp_path):
    creative, uploaded = _short_setup(monkeypatch, tmp_path, lambda *a, **k: None)
    _approve(monkeypatch, evening_yt_short={"title": "t", "scenes": [1, 2, 3]})
    res = runner._publish_text_or_video("evening_yt_short", {"date": "2026-12-08"}, 341, "2026-12-08")
    assert res == {"success": False, "error": "native_short_not_rendered"}
    assert uploaded == []
    assert (creative / "short_video_day341_2026-12-08.mp4").read_bytes() == b"YT_SHORT_RENDER"
    assert not list(creative.glob("*.held_by_override"))


def test_evening_short_files_are_restored_even_when_the_upload_raises(monkeypatch, tmp_path):
    from content_generator.scheduler import slots

    def build(piece, day, label="short_video", on_date=None):
        out = Path(os.environ["CREATIVE_OUTPUT_DIR"]) / f"short_video_day{day}_{on_date.isoformat()}.mp4"
        out.write_bytes(b"EVENING_RENDER")
        return str(out)

    creative, _ = _short_setup(monkeypatch, tmp_path, build)
    monkeypatch.setattr(slots, "_publish_evening_youtube", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    _approve(monkeypatch, evening_yt_short={"title": "t", "scenes": [1, 2, 3]})
    with pytest.raises(RuntimeError):
        runner._publish_text_or_video("evening_yt_short", {"date": "2026-12-08"}, 341, "2026-12-08")
    assert (creative / "short_video_day341_2026-12-08.mp4").read_bytes() == b"YT_SHORT_RENDER"
    assert not list(creative.glob("*.held_by_override"))


def test_run_dispatches_each_new_label_and_isolates_failures(monkeypatch):
    pack = {"date": "2026-12-08", "day_number": 341, "carousel": {"x": 1}, "instagram_post": {"x": 1},
            "evening_yt_short": {"x": 1}, "growth_reel": {"x": 1}}
    monkeypatch.setattr(runner, "load_pack", lambda date, ref="": pack)
    from content_generator.core import live_piece_guard
    from content_generator.publisher import publishing_ledger
    monkeypatch.setattr(live_piece_guard, "live_labels", lambda content, records: set())
    monkeypatch.setattr(publishing_ledger, "records_for_content_date", lambda d: [])
    monkeypatch.setattr(owner_gate := oo, "waiver_block", lambda piece: "")
    calls = []

    def fake_text(label, content, day, date=""):
        calls.append(label)
        if label == "carousel":
            raise RuntimeError("boom")
        return {"success": True, "post_id": label}

    monkeypatch.setattr(runner, "_publish_text_or_video", fake_text)
    monkeypatch.setattr(runner, "_publish_reel", lambda content, day, date, label="reel_1": calls.append(label) or {"success": True})
    out = runner.run(["instagram_post", "carousel", "evening_yt_short", "growth_reel"], "2026-12-08", "owner ok")
    assert calls == ["instagram_post", "carousel", "evening_yt_short", "growth_reel"]
    assert out["carousel"]["success"] is False and "RuntimeError" in out["carousel"]["error"]
    assert out["instagram_post"]["success"] and out["evening_yt_short"]["success"] and out["growth_reel"]["success"]
    assert not oo.active()  # always deactivates


def test_workflow_description_names_the_new_labels():
    text = (ROOT / ".github" / "workflows" / "owner-override-publish.yml").read_text(encoding="utf-8")
    head = text.split("Check inputs", 1)[0]
    for label in ("instagram_post", "carousel", "evening_yt_short", "growth_reel"):
        assert label in head
