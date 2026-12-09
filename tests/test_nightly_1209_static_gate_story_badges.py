"""Nightly review 9 Dec 2026: static fallbacks behind the 8.0 visual gate,
Story jar/copy product match, no YouTube badges on Shorts frames."""
import datetime as dt
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from content_generator.creative import static_gate as sg  # noqa: E402
from content_generator.creative import visual_gate  # noqa: E402


@pytest.fixture
def gate_on(monkeypatch):
    monkeypatch.setenv("STATIC_FALLBACK_VISUAL_GATE", "1")
    monkeypatch.setattr(visual_gate, "recent_layouts", lambda n=9: [])
    return monkeypatch


def _img(path: Path, colour=(120, 60, 30)) -> str:
    from PIL import Image
    Image.new("RGB", (1080, 1080), colour).save(path, quality=90)
    return str(path)


def _verdict(score):
    if score >= visual_gate.AESTHETIC_PASS:
        return {"passed": True, "reasons": [], "vision": {"score": score}}
    return {"passed": False, "reasons": [f"aesthetic_below_8.0:{score:.1f}", "text-heavy poster"],
            "vision": {"score": score}}


# ── (1) static fallbacks need 8.0 ───────────────────────────────────────────

def test_static_fallback_below_8_is_held_and_nothing_uploads(gate_on, tmp_path):
    gate_on.setattr(visual_gate, "evaluate", lambda meta, recent=(), **k: _verdict(3.0))
    held = sg.hold(_img(tmp_path / "reel_1_thumb.jpg"), label="reel_1")
    assert held["held"] is True and held["success"] is False and held["attempted"] is False
    assert held["error"].startswith("prepublish_gate:visual_gate:aesthetic_below_8.0:3.0")


def test_static_fallback_vision_outage_holds_never_passes(gate_on, tmp_path):
    """No vision score means no 8.0 proof: the gate is never lowered on an outage."""
    gate_on.setenv("VISUAL_VISION_REQUIRED", "1")
    gate_on.setattr(visual_gate, "heuristic_checks", lambda img, meta, recent=(): ([], {}))
    gate_on.setattr(visual_gate, "aesthetic_score",
                    lambda path: {"score": None, "errors": ["groq:503"], "issues": []})
    held = sg.hold(_img(tmp_path / "x.jpg"), label="instagram_post")
    assert held and "vision_score_unavailable" in held["error"]


def test_pass_is_cached_per_file_bytes_and_a_changed_file_is_scored_again(gate_on, tmp_path):
    calls = []
    gate_on.setattr(visual_gate, "evaluate", lambda meta, recent=(), **k: calls.append(1) or _verdict(8.5))
    p = _img(tmp_path / "post.jpg")
    assert sg.hold(p, label="instagram_post") is None
    assert sg.has_pass(p) and sg.hold(p, label="instagram_post") is None
    assert len(calls) == 1, "a scored file is not re-scored at publish time"
    _img(tmp_path / "post.jpg", colour=(10, 90, 10))
    assert not sg.has_pass(p)
    gate_on.setattr(visual_gate, "evaluate", lambda meta, recent=(), **k: _verdict(5.0))
    assert sg.hold(p, label="instagram_post")["held"] is True


def test_gate_render_deletes_a_failing_fallback(gate_on, tmp_path):
    gate_on.setattr(visual_gate, "evaluate", lambda meta, recent=(), **k: _verdict(4.0))
    p = _img(tmp_path / "carousel_slide_10.jpg")
    assert sg.gate_render(p, label="carousel_slide_10") is None
    assert not os.path.exists(p), "a held fallback must not stay on disk for discovery to publish"


def test_hero_card_fallback_runs_the_vision_gate(gate_on, tmp_path):
    from content_generator.creative import hero_cards
    gate_on.setattr(visual_gate, "aesthetic_score",
                    lambda path: {"provider": "t", "score": 3.0, "issues": ["text-heavy poster"]})
    assert hero_cards.render_fallback("Read the jar", day=342, idx=0, width=1080, height=1080,
                                      product="purista", label="hero_t", out_dir=str(tmp_path)) is None
    gate_on.setattr(visual_gate, "aesthetic_score",
                    lambda path: {"provider": "t", "score": 9.0, "issues": []})
    p = hero_cards.render_fallback("Read the jar", day=342, idx=0, width=1080, height=1080,
                                   product="purista", label="hero_t", out_dir=str(tmp_path))
    if p is not None:  # heuristics may hold a layout; when it returns, it carries a pass
        assert sg.has_pass(p)


def test_carousel_cover_held_holds_the_whole_carousel(gate_on, monkeypatch):
    """Run 48214453265 held slide 1, then run 48232335533 posted it as a fallback."""
    from content_generator.creative import real_jar_composer as rjc
    monkeypatch.setattr(rjc, "_compose_carousel_slide_impl", lambda *a, **k: None)
    slides = [{"heading": "Cover"}, {"heading": "Two"}, {"heading": "Three"}]
    monkeypatch.setenv("IDEA_SLIDES", "0")
    assert rjc.compose_carousel_slides(slides, 342, product="purista") == []


def test_composer_returns_a_fallback_only_after_it_clears_8(gate_on, monkeypatch, tmp_path):
    from content_generator.creative import real_jar_composer as rjc
    p = _img(tmp_path / "instagram_post_day342.jpg")
    monkeypatch.setattr(rjc, "_compose_post_image_impl", lambda *a, **k: p)
    gate_on.setattr(visual_gate, "evaluate", lambda meta, recent=(), **k: _verdict(6.0))
    assert rjc.compose_post_image(headline="x", day=342, label="instagram_post_day342") is None
    p = _img(tmp_path / "instagram_post_day342.jpg")
    gate_on.setattr(visual_gate, "evaluate", lambda meta, recent=(), **k: _verdict(8.4))
    assert rjc.compose_post_image(headline="x", day=342, label="instagram_post_day342") == p


@pytest.fixture
def ig_feed(gate_on, monkeypatch, tmp_path):
    from content_generator.publisher import instagram as ig
    from content_generator.publisher import prepublish_gate
    from content_generator.creative import rendered_asset_qa, jar_provenance
    imgs = [_img(tmp_path / f"carousel_slide_{i}.jpg") for i in (1, 2, 3)]
    posted = []
    monkeypatch.setattr(ig, "is_configured", lambda: True)
    monkeypatch.setattr(prepublish_gate, "authorize_publish", lambda c, p: {"allowed": True, "reason": ""})
    monkeypatch.setattr(ig, "_extract_caption", lambda content, day=0: "caption")
    monkeypatch.setattr(ig, "_find_carousel_images", lambda content: list(imgs))
    monkeypatch.setattr(rendered_asset_qa, "audit_rendered_images", lambda paths: {"ok": True, "issues": []})
    monkeypatch.setattr(jar_provenance, "verify_creative_suite", lambda paths: (True, []))
    monkeypatch.setattr(ig, "_post_carousel", lambda paths, cap: posted.append(paths) or {"success": True, "media_id": "1"})
    monkeypatch.setattr(ig, "_post_single_image", lambda path, cap: posted.append([path]) or {"success": True, "media_id": "1"})
    return {"ig": ig, "imgs": imgs, "posted": posted}


def test_instagram_carousel_cta_slide_below_8_holds_the_post(ig_feed, gate_on):
    last = ig_feed["imgs"][-1]
    gate_on.setattr(visual_gate, "evaluate",
                    lambda meta, recent=(), **k: _verdict(4.0 if meta["path"] == last else 8.6))
    res = ig_feed["ig"].post_content({}, day=342)
    assert res["held"] is True and ig_feed["posted"] == []


def test_instagram_carousel_posts_when_cover_and_cta_clear_8(ig_feed, gate_on):
    gate_on.setattr(visual_gate, "evaluate", lambda meta, recent=(), **k: _verdict(8.6))
    assert ig_feed["ig"].post_content({}, day=342)["success"] is True
    assert ig_feed["posted"] == [ig_feed["imgs"]]


def test_facebook_static_image_below_8_is_held(gate_on, monkeypatch, tmp_path):
    from content_generator.publisher import facebook as fb
    from content_generator.publisher import prepublish_gate
    img = _img(tmp_path / "facebook_post_day342.jpg")
    sent = []
    monkeypatch.setattr(fb, "is_configured", lambda: True)
    monkeypatch.setattr(prepublish_gate, "authorize_publish", lambda c, p: {"allowed": True, "reason": ""})
    monkeypatch.setattr(fb, "resolve_page_access_token", lambda page, tok: "t")
    monkeypatch.setattr(fb, "_post_to_page", lambda *a, **k: sent.append(a) or {"success": True, "post_id": "1"})
    gate_on.setattr(visual_gate, "evaluate", lambda meta, recent=(), **k: _verdict(5.0))
    res = fb.post_content({"facebook_post": {"hook": "h", "body": "b"}}, day=342, preferred_image=img)
    assert res["held"] is True and sent == []


def test_reel_1_static_fallback_after_a_held_video_needs_8(gate_on, monkeypatch, tmp_path):
    """Run 48349442787: Ken Burns scored 3.0 and was held; the static image went live anyway."""
    from content_generator.scheduler import slots as sl
    import content_generator.publisher.instagram as ig
    import content_generator.creative.reel_video as rv
    import content_generator.publisher.publishing_ledger as pl
    import content_generator.core.publish_bar as pb
    import content_generator.creative.jar_provenance as jp
    from content_generator.creative import rendered_asset_qa
    feed = _img(tmp_path / "reel_1_thumb_feed45.jpg")
    calls, fbm = [], []
    monkeypatch.setattr(sl, "_reel_records", lambda on_date: [])
    monkeypatch.setattr(ig, "is_configured", lambda: True)
    monkeypatch.setattr(ig, "_assemble_caption", lambda body, piece, day: body)
    monkeypatch.setattr(rv, "build_reel_video", lambda reel, day, label="", on_date=None: None)
    monkeypatch.setattr(pl, "publish_with_ledger",
                        lambda platform, content, slot, day, publish, asset="": calls.append(platform) or publish())
    monkeypatch.setattr(ig, "_post_single_image", lambda path, cap: {"success": True, "media_id": "1"})
    monkeypatch.setattr(pb, "quality_block", lambda piece, label: "")
    monkeypatch.setattr(sl, "_find_hero_video", lambda: None)
    monkeypatch.setattr(sl, "_track", lambda *a, **k: None)
    monkeypatch.setattr(sl, "_mirror_to_facebook", lambda *a, **k: fbm.append(1) or {"success": True})
    monkeypatch.setattr(sl, "_find_reel_thumbnail", lambda date_str=None: feed)
    monkeypatch.setattr(jp, "verify_jar_provenance", lambda path: {"verified": True})
    monkeypatch.setattr(ig, "prepare_feed_image", lambda image: feed)
    monkeypatch.setattr(rendered_asset_qa, "audit_rendered_images", lambda paths: {"ok": True, "issues": []})
    gate_on.setattr(visual_gate, "evaluate", lambda meta, recent=(), **k: _verdict(3.0))
    pack = {"reel_1": {"hook": "a", "caption": "Reel one. #PurityBeans"}}
    out = sl._publish_slot_reel("evening", 342, {"day_number": 342}, pack, dt.date(2026, 12, 9))
    assert "contract" in out
    assert calls == [] and fbm == [], "no Instagram image and no Facebook mirror for a failing still"


def test_gate_threshold_is_still_8():
    assert visual_gate.AESTHETIC_PASS == 8.0


# ── (2) Story jar must match its copy ───────────────────────────────────────

def test_story_uses_its_own_product_not_the_rotation_jar():
    from content_generator.publisher.instagram import _story_product
    content = {"stories": {"story_1": {"featured_product": "Purica Gourmet Arabica Granules"}},
               "featured_product": "Purista"}
    product, mismatch = _story_product(content, "THE WEEKDAY CUP TEST", "Filter or instant?", "Purista")
    assert "purica" in product.lower() and mismatch == []


def test_story_copy_naming_another_product_than_the_jar_is_a_mismatch():
    from content_generator.publisher.instagram import _story_product
    content = {"stories": {"story_1": {"featured_product": "Purista"}}}
    _, mismatch = _story_product(content, "Tap a Purica granule", "Listen.", "Purista")
    assert mismatch and "purica" in mismatch[0]


def test_story_video_holds_on_product_mismatch(monkeypatch):
    from content_generator.creative import story_video
    from content_generator.scheduler import daily
    monkeypatch.setattr(daily, "_remember_obstacle", lambda *a, **k: None)
    monkeypatch.setenv("ENABLE_STORY_VIDEO", "true")
    rendered = []
    from content_generator.creative import premium_cards
    monkeypatch.setattr(premium_cards, "render_story_video", lambda *a, **k: rendered.append(1) or {})
    out = story_video.build_story_video(headline="Tap a Purica granule", sub="Listen.", day=342,
                                        product="Purista", reference_text="x")
    assert out is None and rendered == []


# ── (6) no platform badges on Shorts ────────────────────────────────────────

def test_shorts_frames_have_no_youtube_badge_or_part_counter():
    from content_generator.creative import cinematic_frame, cinematic_motion
    badge, _ = cinematic_frame.onscreen_chrome("short", "purista")
    assert badge == ""
    for mod in (cinematic_frame, cinematic_motion):
        src = Path(mod.__file__).read_text(encoding="utf-8")
        assert '"YOUTUBE SHORTS' not in src
        assert 'f"PART {' not in src


def test_yt_hook_is_four_whole_words_or_fewer():
    from content_generator.creative.hero_cards import yt_hook
    for text in ("Your 4 PM black coffee tastes harsh because of the jar you picked",
                 "Read the jar.", "One ingredient. That is the whole label."):
        assert len(yt_hook(text, "purista").split()) <= 4
    assert yt_hook("Read the jar.") == "Read the jar."
