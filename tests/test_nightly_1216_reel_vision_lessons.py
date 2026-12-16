"""Nightly 16 Dec 2026: reel/Short template, feed fallback, vision fallbacks, lesson routing."""
import datetime as dt
import json
import os

import pytest
from PIL import Image


# ── 1. ad_creator end card and jar framing ─────────────────────────────────

def test_end_card_uses_piece_hook_not_shop_line(tmp_path):
    from content_generator.creative import ad_creator as ac
    out = tmp_path / "end.png"
    ac.end_card_overlay("Bold Premium Instant Coffee", str(out), hook="Read the back label")
    assert Image.open(out).size == (ac.W, ac.H)
    src = open(ac.__file__, encoding="utf-8").read()
    assert 'head = "Shop Purity Beans"' not in src
    assert 'url = "p3online.in"' not in src


def test_end_card_hook_is_four_words_or_fewer_and_has_no_url():
    from content_generator.creative import ad_creator as ac
    hook = ac.end_card_hook({"hook_text_overlay": "Read the back label before you buy https://p3online.in/?utm_source=x"}, "bold")
    assert 1 <= len(hook.split()) <= 4
    assert "p3online" not in hook.lower() and "http" not in hook.lower()
    assert len(ac.end_card_hook({}, "bold").split()) <= 4


def test_caption_events_end_card_carries_hook():
    from content_generator.creative import ad_creator as ac
    shots = ac.plan_timeline("fast_cut_curiosity", 0.5)
    script = {"hook": "Read the back label", "lines": ["Bold is agglomerated"], "cta": "Comment CUP",
              "end_hook": "Read the back label"}
    events = ac.caption_events(script, shots, "CUP")
    shop = [e for e in events if e["style"] == "shop"]
    assert shop and shop[0]["text"] == "Read the back label"
    assert not any("shop p3online" in e["text"].lower() for e in events)


def test_jar_base_stays_inside_zoom_crop():
    from content_generator.creative import ad_creator as ac
    # tilt_up starts top-aligned: the bottom (1 - 1/1.16) of the still is cropped.
    visible_bottom = 1.0 / ac.MAX_ZOOM
    assert ac.SAFE_BASE_FRAC < visible_bottom
    assert ac.SAFE_BASE_FRAC - ac.MAX_JAR_SCALE >= ac.SAFE_TOP_FRAC - 1e-6


def test_stills_keep_whole_jar_with_bottom_margin(tmp_path):
    from content_generator.creative import ad_creator as ac
    shots = [{"kind": k, "start": 0, "seconds": 1, "motion": "tilt_up"}
             for k in ("jar_low", "hook_text", "hook_split", "end_card", "jar_hero")]
    paths = ac._render_stills("bold", shots, str(tmp_path), 3, [])
    limit = int(ac.SH / ac.MAX_ZOOM) + 2
    for p in paths:
        im = Image.open(p).convert("RGB")
        # Below the visible line the frame is backdrop/surface, never jar pixels:
        # the jar label is light, so a jar cut by the crop would leave bright pixels.
        band = im.crop((0, limit, ac.SW, ac.SH))
        px = list(band.getdata())
        bright = sum(1 for r, g, b in px if r > 170 and g > 150 and b > 170)
        assert bright / len(px) < 0.01, p


# ── 1b. Ken Burns fallback and reel-thumbnail feed fallback ─────────────────

def test_ken_burns_contains_whole_jar(tmp_path):
    from content_generator.creative import ken_burns as kb
    src = "brand_assets/approved_photos/bold/bold_100g_cutout_hires.png"
    dest = kb._contain_jar(src, (kb.W, kb.H), str(tmp_path / "c.jpg"), "bold")
    im = Image.open(dest).convert("RGB")
    assert im.size == (kb.W, kb.H)
    # bottom strip under the jar base is surface, not label
    band = im.crop((0, int(kb.H * (kb.KB_BASE_FRAC + 0.08)), kb.W, kb.H))
    px = list(band.getdata())
    light = sum(1 for r, g, b in px if r > 170 and g > 150 and b > 170)
    assert light / len(px) < 0.01
    # the jar is present in the middle
    mid = im.crop((kb.W // 2 - 50, int(kb.H * 0.6), kb.W // 2 + 50, int(kb.H * 0.7)))
    assert max(sum(p) for p in mid.getdata()) > 450


def test_ken_burns_assemble_does_not_cover_crop_jars(tmp_path, monkeypatch):
    from content_generator.creative import ken_burns as kb
    jar = tmp_path / "bold_cutout.png"
    Image.open("brand_assets/approved_photos/bold/bold_100g_cutout_hires.png").save(jar)
    calls = []
    real = kb._contain_jar
    monkeypatch.setattr(kb, "_contain_jar", lambda *a, **k: (calls.append(a[0]), real(*a, **k))[1])
    plan = kb.shot_plan(6, 1, split=True)
    out = kb._assemble([str(jar)], [], plan, str(tmp_path), "bold")
    assert out and len(calls) == len(out)


def test_reel_thumbnail_feed_fallback_contains_instead_of_cropping(tmp_path):
    from content_generator.publisher import instagram as ig
    src = tmp_path / "reel_1_thumb_day349_2026-12-16.jpg"
    im = Image.new("RGB", (1080, 1920), (40, 20, 60))
    # markers at the very top and very bottom that a center crop would remove
    for y in range(0, 40):
        for x in range(1080):
            im.putpixel((x, y), (250, 20, 20))
            im.putpixel((x, 1919 - y), (20, 250, 20))
    im.save(src, quality=95)
    out = ig.prepare_feed_image(str(src))
    res = Image.open(out).convert("RGB")
    assert res.size == (1080, 1350)
    cols = [res.getpixel((540, y)) for y in range(1350)]
    assert any(r > 180 and g < 90 for r, g, b in cols), "top of the card was cropped"
    assert any(g > 180 and r < 90 for r, g, b in cols), "bottom of the card was cropped"


def test_non_thumb_tall_images_keep_existing_crop(tmp_path):
    from content_generator.publisher import instagram as ig
    src = tmp_path / "story_frame.jpg"
    Image.new("RGB", (1080, 1920), (40, 20, 60)).save(src)
    assert Image.open(ig.prepare_feed_image(str(src))).size == (1080, 1350)


def test_reel_thumbnail_retry_has_no_follow_pill(monkeypatch):
    from content_generator.creative import real_jar_composer as rjc
    assert rjc._is_reel_thumb("reel_1_thumb_day349")
    assert not rjc._is_reel_thumb("instagram_story_day349")


# ── 3. vision providers ─────────────────────────────────────────────────────

def test_hf_vision_default_replaced_dead_model(monkeypatch):
    from content_generator.creative import visual_gate as vg
    monkeypatch.delenv("HF_VISION_MODEL", raising=False)
    models = vg._hf_models()
    assert models[0] != "Qwen/Qwen2.5-VL-7B-Instruct"
    assert "Qwen/Qwen2.5-VL-7B-Instruct" not in models
    assert len(models) >= 2


def test_openrouter_vision_only_free_and_has_defaults(monkeypatch):
    from content_generator.creative import visual_gate as vg
    monkeypatch.setattr(vg, "_listed", lambda key, fn: [])
    models = vg._openrouter_models("k")
    assert models and all(m.endswith(":free") for m in models)


def test_openrouter_prefers_non_reasoning_models(monkeypatch):
    from content_generator.creative import visual_gate as vg
    vg._LIST_CACHE.pop("openrouter", None)
    monkeypatch.setattr(vg, "_get_json", lambda *a, **k: {"data": [
        {"id": "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free", "architecture": {"input_modalities": ["text", "image"]}},
        {"id": "google/gemma-4-31b-it:free", "architecture": {"input_modalities": ["text", "image"]}},
        {"id": "paid/model", "architecture": {"input_modalities": ["text", "image"]}},
    ]})
    models = vg._openrouter_models("k")
    assert models[0] == "google/gemma-4-31b-it:free"
    assert "paid/model" not in models
    vg._LIST_CACHE.pop("openrouter", None)


def test_no_vision_provider_means_hold_never_pass(monkeypatch, tmp_path):
    from content_generator.creative import visual_gate as vg
    vg._DEAD.clear(); vg._OUTAGE["n"] = 0
    p = tmp_path / "x.jpg"
    Image.new("RGB", (64, 64), (80, 40, 20)).save(p)

    def down(_):
        raise RuntimeError("down")
    monkeypatch.setattr(vg, "VISION_PROVIDERS", [("a", down), ("b", lambda _: None)])
    r = vg.aesthetic_score(str(p))
    assert r["score"] is None
    verdict = vg.evaluate({"path": str(p)}, [])
    assert verdict.get("passed") is not True
    assert vg.AESTHETIC_PASS >= 8.0
    vg._DEAD.clear(); vg._OUTAGE["n"] = 0


# ── 4. lesson routing ───────────────────────────────────────────────────────

def _write_lessons(tmp_path, rows):
    d = tmp_path / "learning"
    d.mkdir(exist_ok=True)
    (d / "obstacle_lessons.json").write_text(json.dumps({"version": 1, "lessons": rows}))
    return d


def test_ig_story_rows_reach_stories_feedback(tmp_path, monkeypatch):
    from content_generator.core import daily_feedback as df
    d = _write_lessons(tmp_path, [
        {"id": "ig_story|visual_gate_rejected|aesthetic", "label": "ig_story", "platform": "ig_story",
         "gate": "visual_gate_rejected", "code": "aesthetic", "fix": "Keep the whole jar in frame.",
         "feedback": "", "reason": "jar cut", "last_seen": "2026-12-16", "count": 2},
    ])
    monkeypatch.setattr(df, "_LESSONS_PATH", d / "obstacle_lessons.json")
    monkeypatch.setattr(df, "_POSTS_PATH", d / "none.json", raising=False)
    for key in ("stories", "ig_story"):
        block = df.build_feedback_block(key, "2026-12-16")
        assert "stories" in block.lower()
        assert "Keep the whole jar in frame." in block


def test_empty_fix_lessons_are_filled_or_skipped():
    from content_generator.core import daily_feedback as df
    today = dt.date(2026, 12, 16)
    li = {"id": "linkedin_post|brand|brand", "label": "linkedin_post", "platform": "linkedin", "gate": "brand",
          "code": "brand", "fix": "", "feedback": "", "reason": "", "last_seen": "2026-12-15"}
    st = {"id": "stories|process_match|process_match", "label": "stories", "platform": "instagram_story",
          "gate": "process_match", "code": "process_match", "fix": "",
          "feedback": "The poll headline risks being generic.", "reason": "", "last_seen": "2026-12-15"}
    lines = df._gate_lines([li], "linkedin", today, "linkedin_post")
    assert "- brand: Name Purity Beans" in "\n".join(lines)
    lines = df._gate_lines([st], "instagram", today, "stories")
    assert "- process_match: The poll headline risks being generic." in "\n".join(lines)
    unknown = dict(li, id="linkedin_post|weird|weird_code", code="weird_code", gate="weird")
    lines = df._gate_lines([unknown], "linkedin", today, "linkedin_post")
    weird = [l for l in lines if l.startswith("- weird_code")]
    assert weird == ["- weird_code: Address this gate's feedback before the next draft."]


def test_obstacle_prompt_block_maps_ig_story_and_fills_empty_fix(tmp_path, monkeypatch):
    from content_generator.core import obstacle_lessons as ol
    path = tmp_path / "obstacle_lessons.json"
    path.write_text(json.dumps({"version": 1, "lessons": [
        {"id": "stories|process_match|process_match", "label": "ig_story", "platform": "instagram_story",
         "gate": "process_match", "code": "process_match", "fix": "", "reason": "process mismatch",
         "feedback": "", "last_seen": "2026-12-15", "status": "gate_holding"},
    ]}))
    monkeypatch.setenv("OBSTACLE_LESSONS_PATH", str(path))
    block = ol.prompt_block("ig_story")
    assert "process mismatch" in block and "Fix: Freeze-dried only Purica/Purista" in block
