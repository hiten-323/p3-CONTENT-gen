"""Free background sources: stock, Hugging Face, Kaggle bank, probe, gates."""
import base64
import json
import logging
import os
import subprocess
from pathlib import Path

import numpy as np
import pytest

from content_generator.core.brand_guard import EDITORIAL_THRESHOLD
from content_generator.core.fallback_ladder import PASS_FLOOR
from content_generator.core.viral_gate import PASS_MARK
from content_generator.creative import ai_backgrounds, background_probe, hf_video, kaggle_auth, kaggle_bank, stock_video
from content_generator.creative import kaggle_notebook as kn
from content_generator.creative import premium_cards as pc
from content_generator.creative import shorts_concepts as scn
from content_generator.creative.concept_backdrop import grade_toward_palette
from content_generator.creative.visual_gate import AESTHETIC_PASS, MIN_BG_MOTION

ROOT = Path(__file__).resolve().parents[1]
SECRET_NAMES = (
    "PEXELS_API_KEY", "PIXABAY_API_KEY", "HF_TOKEN", "KAGGLE_API_TOKEN", "KAGGLE_USERNAME", "KAGGLE_KEY",
    "PIXAZO_API_KEY", "RUNWAY_API_KEY",
)
_KAGGLE_ALIASES = ("KAGGLE_API_TOKEN", "KAGGLE_TOKEN", "KAGGLE_API_KEY", "KAGGLE_USERNAME", "KAGGLE_KEY")


def _choice(**extra):
    base = {
        "date": "2026-10-21", "format": "short", "concept": "steam_backlight", "scene": "steam",
        "ai_prompt": "thick white steam curling upward, photoreal",
    }
    base.update(extra)
    return base


def _plate(tmp_path, name="plate.mp4"):
    path = tmp_path / name
    path.write_bytes(b"\x00\x00\x00\x18ftyp" + b"\x00" * 80)
    return path


def _frames(*_a, **_k):
    return [np.zeros((8, 8, 3), np.uint8) for _ in range(24)]


def test_free_only_provider_allowlist_and_gates_unchanged(monkeypatch):
    assert ai_backgrounds.FREE_VIDEO_PROVIDER_ALLOWLIST == ("pexels", "pixabay")
    assert ai_backgrounds.PROVIDER_ORDER == ("pexels", "pixabay")
    assert ai_backgrounds._order(None) == ["pexels", "pixabay"]
    # A future accidental provider-order addition must still be filtered out.
    monkeypatch.setattr(ai_backgrounds, "PROVIDER_ORDER",
                        ("runway", "pexels", "hf_ltx", "pixabay", "fal_ai"))
    assert ai_backgrounds._order(None) == ["pexels", "pixabay"]
    assert not ({"kaggle_bank", "hf_ltx", "hf_wan", "pixazo", "runway",
                 "hf_cogvideo", "hf_hunyuan", "hf_wan_i2v"} & set(ai_backgrounds._order(None)))
    assert PASS_MARK == 9.0
    assert PASS_FLOOR == 8.0
    assert EDITORIAL_THRESHOLD == 8.0
    assert AESTHETIC_PASS == 8.0
    assert MIN_BG_MOTION == 12.0
    assert scn.PHASH_MIN_DISTANCE == 12
    assert scn.ROTATION_DAYS == 7
    motion = (ROOT / "content_generator/creative/cinematic_motion.py").read_text(encoding="utf-8")
    assert "variety_check" in motion and "official_jar_asset" in motion and "commit_usage" in motion
    stock = (ROOT / "content_generator/creative/stock_video.py").read_text(encoding="utf-8")
    assert "load_jar" not in stock and "CUTOUTS" not in stock


def test_queries_cover_concepts():
    assert stock_video.query_for("steam_backlight") == "coffee steam"
    assert stock_video.query_for("crema_swirl") == "coffee crema"
    assert stock_video.query_for("granule_cascade") == "instant coffee granules"
    assert stock_video.query_for("granule_dissolve") == "coffee pour"
    assert stock_video.query_for("rain_window_cafe") == "rain window cafe"
    assert stock_video.query_for("golden_hour_kitchen") == "coffee cafe"
    for concept in scn.CONCEPTS:
        assert stock_video.query_for(concept["id"]) in stock_video.QUERIES.values()


def test_vertical_hd_preferred_and_tiny_rejected():
    video = {"id": 7, "video_files": [
        {"link": "https://cdn.example/land.mp4", "width": 1920, "height": 1080},
        {"link": "https://cdn.example/vert.mp4", "width": 720, "height": 1280},
        {"link": "https://cdn.example/tiny.mp4", "width": 200, "height": 400},
    ]}
    picked = stock_video.best_pexels_file(video)
    assert picked["link"].endswith("vert.mp4")
    assert stock_video.best_pexels_file({"video_files": [{"link": "t.mp4", "width": 320, "height": 480}]}) is None
    hit = {"id": 3, "videos": {
        "large": {"url": "https://cdn.example/wide.mp4", "width": 1920, "height": 1080},
        "medium": {"url": "https://cdn.example/tall.mp4", "width": 1080, "height": 1920},
    }}
    assert stock_video.best_pixabay_file(hit)["url" if False else "link"].endswith("tall.mp4")


def test_brand_metadata_and_used_ids_skipped():
    branded = {"id": 1, "tags": "starbucks logo packaging", "videos": {
        "large": {"url": "https://cdn.example/a.mp4", "width": 1080, "height": 1920},
    }}
    clean = {"id": 2, "tags": "coffee steam cup", "user": "Asha", "videos": {
        "large": {"url": "https://cdn.example/b.mp4", "width": 1080, "height": 1920},
    }}
    used = {"id": 3, "tags": "coffee beans", "videos": {
        "large": {"url": "https://cdn.example/c.mp4", "width": 1080, "height": 1920},
    }}
    assert stock_video.clip_branded(branded)
    assert not stock_video.clip_branded(clean)
    ranked = stock_video.rank_stock_clips("pixabay", {"hits": [branded, used, clean]}, {"pixabay:3"})
    assert [video["id"] for video, _file in ranked] == [2]


def test_overlay_text_detector():
    smooth = np.zeros((96, 54, 3), np.uint8)
    smooth[:, :, 0] = np.linspace(20, 80, 96, dtype=np.uint8)[:, None]
    assert stock_video.frame_has_overlay_text(smooth) is False
    text = np.full((96, 54, 3), 30, np.uint8)
    for y in range(12, 28):
        text[y, 8:28:2] = 250
        text[y, 9:28:2] = 5
    assert stock_video.frame_has_overlay_text(text) is True


def test_stock_history_window_and_attribution(tmp_path, monkeypatch):
    hist = tmp_path / "stock.json"
    monkeypatch.setenv("STOCK_CLIP_HISTORY", str(hist))
    stock_video.reset_session()
    stock_video.remember({
        "id": "pexels:9", "source": "pexels", "date": "2026-10-01", "format": "reel",
        "concept": "steam_backlight", "attribution": {"author": "Asha", "license": "Pexels License"},
    })
    assert "pexels:9" in stock_video.recent_ids("2026-10-21")
    assert "pexels:9" not in stock_video.recent_ids("2026-11-15")
    saved = json.loads(hist.read_text())
    assert saved[0]["attribution"]["author"] == "Asha"


def test_pixabay_errors_do_not_log_the_key(monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    monkeypatch.setenv("PIXABAY_API_KEY", "supersecretpixabay")
    monkeypatch.setattr(stock_video, "_search", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("key=supersecretpixabay")))
    assert stock_video.pixabay(_choice(), "lab", 5) is None
    assert "supersecretpixabay" not in caplog.text


def test_missing_secrets_skip_to_coded_fallback(monkeypatch):
    ai_backgrounds.reset_session()
    for name in SECRET_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(kaggle_bank, "available", lambda: False)
    called = []
    monkeypatch.setattr(stock_video, "pexels", lambda *a, **k: called.append("pexels"))
    monkeypatch.setattr(stock_video, "pixabay", lambda *a, **k: called.append("pixabay"))
    monkeypatch.setattr(hf_video, "ltx", lambda *a, **k: called.append("ltx"))
    frames, source = ai_backgrounds.fetch_background(_choice(), "lab", (8, 8), 5)
    assert frames is None and source == "procedural"
    assert called == []


def test_transient_video_provider_timeout_retries_with_backoff(tmp_path, monkeypatch):
    ai_backgrounds.reset_session()
    monkeypatch.setenv("VIDEO_PROVIDER_RETRIES", "2")
    monkeypatch.setenv("VIDEO_PROVIDER_BACKOFF_S", "0")
    monkeypatch.setattr(ai_backgrounds, "_sibling_source", lambda choice: None)
    monkeypatch.setattr(ai_backgrounds, "_order", lambda avoid: ["kaggle_bank"])
    monkeypatch.setattr(ai_backgrounds, "_configured", lambda name: True)
    monkeypatch.setattr(ai_backgrounds, "load_frames", _frames)
    lessons = []
    monkeypatch.setattr(ai_backgrounds, "_remember_provider_obstacle",
                        lambda choice, name, reason: lessons.append((name, reason)))
    plate = _plate(tmp_path, "retry.mp4")
    calls = []

    def flaky(*_args, **_kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise TimeoutError("provider timeout")
        return str(plate)

    monkeypatch.setattr(ai_backgrounds, "_providers", lambda: {"kaggle_bank": flaky})
    frames, source = ai_backgrounds.fetch_background(_choice(), "lab", (8, 8), 5)
    assert source == "kaggle_bank" and frames
    assert len(calls) == 2
    assert ("kaggle_bank", "timeout") in lessons


def test_video_provider_quota_failure_is_logged_and_skipped_without_retry(tmp_path, monkeypatch):
    ai_backgrounds.reset_session()
    monkeypatch.setenv("VIDEO_PROVIDER_RETRIES", "3")
    monkeypatch.setenv("VIDEO_PROVIDER_BACKOFF_S", "0")
    monkeypatch.setattr(ai_backgrounds, "_sibling_source", lambda choice: None)
    monkeypatch.setattr(ai_backgrounds, "_order", lambda avoid: ["kaggle_bank", "hf_ltx"])
    monkeypatch.setattr(ai_backgrounds, "_configured", lambda name: True)
    monkeypatch.setattr(ai_backgrounds, "load_frames", _frames)
    lessons = []
    monkeypatch.setattr(ai_backgrounds, "_remember_provider_obstacle",
                        lambda choice, name, reason: lessons.append((name, reason)))
    plate = _plate(tmp_path, "after-quota.mp4")
    calls = {"quota": 0, "next": 0}

    class QuotaError(Exception):
        code = 402

    def quota(*_args, **_kwargs):
        calls["quota"] += 1
        raise QuotaError("credits exhausted")

    def next_provider(*_args, **_kwargs):
        calls["next"] += 1
        return str(plate)

    monkeypatch.setattr(ai_backgrounds, "_providers",
                        lambda: {"kaggle_bank": quota, "hf_ltx": next_provider})
    frames, source = ai_backgrounds.fetch_background(_choice(), "lab", (8, 8), 5)
    assert source == "hf_ltx" and frames
    assert calls == {"quota": 1, "next": 1}
    assert ("kaggle_bank", "http_402") in lessons


def test_chain_stops_at_first_free_plate_and_splits_same_day(tmp_path, monkeypatch):
    ai_backgrounds.reset_session()
    for name in SECRET_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PEXELS_API_KEY", "pexels-test")
    monkeypatch.setenv("PIXABAY_API_KEY", "pixabay-test")
    monkeypatch.setattr(ai_backgrounds, "load_frames", _frames)
    calls = []
    pexels_plate = _plate(tmp_path, "pexels-first.mp4")
    pixabay_plate = _plate(tmp_path, "pixabay-second.mp4")

    def pexels(*_a, **_k):
        calls.append("pexels")
        return {"path": str(pexels_plate), "id": "pexels:steam_backlight"}

    def pixabay(*_a, **_k):
        calls.append("pixabay")
        return {"path": str(pixabay_plate), "id": "pixabay:steam_backlight"}

    monkeypatch.setattr(stock_video, "pexels", pexels)
    monkeypatch.setattr(stock_video, "pixabay", pixabay)
    frames, source = ai_backgrounds.fetch_background(_choice(), "lab", (8, 8), 5)
    assert source == "pexels" and frames
    reel, reel_source = ai_backgrounds.fetch_background(_choice(format="reel"), "lab2", (8, 8), 5)
    assert reel_source == "pixabay" and reel
    assert calls == ["pexels", "pixabay"]


def test_same_free_source_reused_when_it_is_the_only_one(tmp_path, monkeypatch):
    ai_backgrounds.reset_session()
    for name in SECRET_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PEXELS_API_KEY", "pexels-test")
    monkeypatch.setattr(ai_backgrounds, "load_frames", _frames)
    plate = _plate(tmp_path, "only-pexels.mp4")
    calls = []

    def pexels(*_a, **_k):
        calls.append("pexels")
        return {"path": str(plate), "id": "pexels:steam_backlight"}

    monkeypatch.setattr(stock_video, "pexels", pexels)
    assert ai_backgrounds.fetch_background(_choice(), "a", (8, 8), 5)[1] == "pexels"
    assert ai_backgrounds.fetch_background(_choice(format="reel"), "b", (8, 8), 5)[1] == "pexels"
    assert calls == ["pexels", "pexels"]


def test_commit_records_stock_attribution(tmp_path, monkeypatch):
    ai_backgrounds.reset_session()
    hist = tmp_path / "stock.json"
    attr = tmp_path / "attr.json"
    monkeypatch.setenv("STOCK_CLIP_HISTORY", str(hist))
    monkeypatch.setenv("BACKGROUND_ATTRIBUTION", str(attr))
    monkeypatch.setenv("PEXELS_API_KEY", "pexels-secret")
    for name in ("HF_TOKEN", "PIXAZO_API_KEY", "RUNWAY_API_KEY", "PIXABAY_API_KEY", "KAGGLE_USERNAME", "KAGGLE_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(kaggle_bank, "available", lambda: False)
    monkeypatch.setattr(ai_backgrounds, "load_frames", _frames)
    plate = _plate(tmp_path, "pexels.mp4")

    def pexels(choice, label, seconds):
        return {
            "path": str(plate), "id": "pexels:42", "source": "pexels",
            "date": choice.get("date"), "format": choice.get("format"), "concept": choice.get("concept"),
            "attribution": {"provider": "pexels", "author": "Asha", "license": "Pexels License", "page_url": "https://www.pexels.com/video/42"},
        }

    monkeypatch.setattr(stock_video, "pexels", pexels)
    frames, source = ai_backgrounds.fetch_background(_choice(), "lab", (8, 8), 5)
    assert source == "pexels" and frames
    ai_backgrounds.commit_usage()
    saved = json.loads(hist.read_text())
    assert saved[0]["id"] == "pexels:42" and saved[0]["attribution"]["author"] == "Asha"
    assert json.loads(attr.read_text())[0]["clip_id"] == "pexels:42"
    assert "pexels-secret" not in hist.read_text()


def test_hf_video_busy_response_retries_but_quota_does_not(monkeypatch):
    monkeypatch.setenv("HF_VIDEO_PROVIDER_RETRIES", "2")
    monkeypatch.setenv("HF_VIDEO_PROVIDER_BACKOFF_S", "0")
    lessons = []
    monkeypatch.setattr(hf_video, "_remember_provider_failure",
                        lambda source, label, reason: lessons.append((source, reason)))
    calls = []

    def transient_then_video():
        calls.append(1)
        if len(calls) == 1:
            return 503, b'{"error":"currently loading","estimated_time":2}', "application/json"
        return 200, b"\x00\x00\x00\x18ftyp" + b"x" * 40, "video/mp4"

    result = hf_video._retry_request(transient_then_video, "hf_ltx", "growth_reel", "space")
    assert len(calls) == 2
    assert hf_video.interpret(*result)[0] == "video"
    assert ("hf_ltx", "space_busy") in lessons

    calls.clear()

    def quota():
        calls.append(1)
        return 402, b'{"error":"credits exhausted"}', "application/json"

    result = hf_video._retry_request(quota, "hf_ltx", "growth_reel", "router")
    assert len(calls) == 1
    assert hf_video.interpret(*result)[0] == "quota"


def test_hf_wan_i2v_receives_only_procedural_steam_still(monkeypatch):
    import base64
    import io
    from PIL import Image
    from content_generator.creative import video_fallbacks, hf_video

    monkeypatch.setenv("HF_TOKEN", "test-hf-token")
    monkeypatch.setattr(hf_video, "_AUTH_DEAD", False)
    monkeypatch.setattr(video_fallbacks, "_lesson", lambda *a, **k: None)
    seen = {}

    def request(url, payload, headers, timeout):
        seen["payload"] = payload
        return 402, b'{"error":"credits exhausted"}', "application/json"

    monkeypatch.setattr(hf_video, "_request", request)
    monkeypatch.setattr(hf_video, "_router_url", lambda provider, model: "https://router.invalid/test")
    assert video_fallbacks.wan_i2v({"ai_prompt": "steam rising", "format": "reel"}, "growth_reel") is None
    image_data = seen["payload"]["parameters"]["image"].split(",", 1)[1]
    image = Image.open(io.BytesIO(base64.b64decode(image_data)))
    assert image.format == "JPEG"
    assert image.size == (256, 384)
    assert "no jar" in seen["payload"]["inputs"].lower()
def test_hf_quota_busy_and_timeout_skip_cleanly(tmp_path, monkeypatch):
    hf_video.reset_session()
    monkeypatch.setattr(hf_video, "_OUT", str(tmp_path))
    monkeypatch.setenv("HF_TOKEN", "hf-secret-token")
    calls = []

    def inference(target, prompt, token, timeout):
        calls.append(target[1])
        assert token == "hf-secret-token"
        if "ltx" in target[1]:
            return 429, b'{"error":"quota exceeded"}', "application/json"
        return 200, b"\x00\x00\x00\x18ftyp" + b"\x00" * 40, "video/mp4"

    def space(*_a, **_k):
        calls.append("space")
        return 503, b'{"error":"currently loading","estimated_time":30}', "application/json"

    monkeypatch.setattr(hf_video, "_inference", inference)
    monkeypatch.setattr(hf_video, "_space", space)
    assert hf_video.ltx(_choice(), "lab", 5) is None
    saved = hf_video.wan(_choice(), "lab", 5)
    assert saved and saved.endswith("hf_wan_bg.mp4")
    assert calls[0] == "space"
    assert "fal-ai/ltx-video-13b-distilled" in calls
    assert hf_video.interpret("timeout", b"", "")[0] == "timeout"
    assert hf_video.interpret(503, b'{"estimated_time": 4}', "application/json")[0] == "busy"
    assert hf_video.interpret(401, b"unauthorized", "application/json")[0] == "auth"


def test_hf_auth_failure_does_not_call_wan(monkeypatch):
    hf_video.reset_session()
    monkeypatch.setenv("HF_TOKEN", "hf-secret-token")
    monkeypatch.setattr(hf_video, "_space", lambda *a, **k: (401, b'{"error":"Invalid token"}', "application/json"))
    monkeypatch.setattr(hf_video, "_inference", lambda *a, **k: (_ for _ in ()).throw(AssertionError("router called")))
    assert hf_video.ltx(_choice(), "lab", 5) is None
    assert hf_video.wan(_choice(), "lab", 5) is None


def test_space_payloads_match_the_live_gradio_apis():
    api, data = hf_video.space_call("Lightricks/ltx-video-distilled", "steam rising")
    assert api == "text_to_video"
    assert data[0] == "steam rising"
    assert data[6] == "text-to-video"
    assert data[2] is None and data[3] is None
    api, data = hf_video.space_call("Wan-AI/Wan2.1", "steam rising")
    assert api == "t2v_generation_async"
    assert data == ["steam rising", "720*1280", False, -1]
    assert hf_video._router_url("fal-ai", "fal-ai/wan/v2.1/1.3b/text-to-video").startswith(
        "https://router.huggingface.co/fal-ai/fal-ai/wan/v2.1/1.3b/text-to-video"
    )


def test_gradio_sse_complete_event_is_a_video_url():
    body = (
        b'event: complete\n'
        b'data: [{"video":{"url":"https://lightricks-ltx-video-distilled.hf.space/gradio_api/file=/tmp/out.mp4"}}, 7]\n\n'
    )
    kind, extra = hf_video.interpret(200, body, "text/event-stream")
    assert kind == "url"
    assert extra.endswith("out.mp4")


def test_pixazo_uses_documented_text_to_video_and_allowed_duration():
    from content_generator.creative.ai_backgrounds import PIXAZO_TEXT_TO_VIDEO, _pixazo_duration
    assert PIXAZO_TEXT_TO_VIDEO == "https://gateway.pixazo.ai/ltx-2-5-lite/v1/text-to-video"
    assert _pixazo_duration(5) == 6
    assert _pixazo_duration(8) == 8
    assert "ltx-video/v1/generate" not in PIXAZO_TEXT_TO_VIDEO


def test_colour_grade_moves_toward_label_palette():
    pal = pc.PALETTES["bold"][0]
    frame = np.zeros((16, 12, 3), np.uint8)
    frame[..., 2] = 200
    graded = grade_toward_palette(frame, pal)
    assert graded[..., 0].mean() > frame[..., 0].mean()
    assert graded[..., 2].mean() < frame[..., 2].mean()


def test_notebook_prompts_forbid_jars_and_cover_the_library():
    jobs = kn.prompts()
    assert len(jobs) == len(scn.CONCEPTS)
    assert 12 <= len(jobs) <= 20
    for job in jobs:
        low = job["prompt"].lower()
        assert "jar" not in low and "logo" not in low and "packaging" not in low
    source = kn.notebook_source()
    compile(source, "<kaggle_backgrounds>", "exec")
    assert "Lightricks/LTX-Video" in source
    assert "THUDM/CogVideoX-2b" in source
    assert "float16" in source and "bfloat16" not in source
    assert "enable_model_cpu_offload" in source and 'to("cuda")' not in source
    assert "/kaggle/working/clips" in source and "/kaggle/working/manifest.json" in source
    assert 'Path.home() / ".cache" / "huggingface"' in source
    assert "sentencepiece" in source and "imageio-ffmpeg" in source
    assert "time_budget_reached" in source and "disk_usage" in source
    assert base64.b64encode(json.dumps(kn.prompts()).encode()).decode() in source
    assert "jar" in kn.NEGATIVE and "logo" in kn.NEGATIVE and "text" in kn.NEGATIVE
    meta = kn.kernel_metadata("purity")
    assert meta["enable_gpu"] == "true"
    assert meta["enable_internet"] == "true"
    assert meta["machine_shape"] == "NvidiaTeslaT4"
    assert meta["keywords"] == []
    assert meta["id"] == "purity/purity-beans-bg-bank"
    document = kn.notebook_document()
    blob = json.dumps(document["cells"][1])
    assert "negative_prompt" in blob


def test_bank_keeps_small_clips_and_releases_large_ones(tmp_path, monkeypatch):
    monkeypatch.setenv("BG_BANK_DIR", str(tmp_path / "clips"))
    monkeypatch.setenv("BG_BANK_MANIFEST", str(tmp_path / "manifest.json"))
    monkeypatch.setenv("CLIP_BANK_USAGE", str(tmp_path / "usage.json"))
    monkeypatch.setenv("BG_BANK_MAX_CLIP_BYTES", "100")
    monkeypatch.setenv("BG_BANK_MAX_TOTAL_BYTES", "1000")
    kaggle_bank.reset_session()
    big = tmp_path / "steam_backlight.mp4"
    big.write_bytes(b"x" * 250)
    uploaded = []
    monkeypatch.setattr(kaggle_bank, "upload_release", lambda files: uploaded.extend(files) or True)
    record = kaggle_bank.stage_clip(str(big), "steam_backlight", model="Lightricks/LTX-Video", query="steam")
    assert record["storage"] == "release"
    assert not (tmp_path / "clips" / "steam_backlight.mp4").exists()
    monkeypatch.setenv("BG_BANK_MAX_CLIP_BYTES", "10000")
    small = tmp_path / "crema_swirl.mp4"
    small.write_bytes(b"y" * 40)
    kept = kaggle_bank.stage_clip(str(small), "crema_swirl", query="crema")
    assert kept["storage"] == "repo"
    assert Path(kept["path"]).is_file()
    monkeypatch.setenv("BG_BANK_MAX_CLIP_BYTES", "100")
    folder = tmp_path / "out"
    folder.mkdir()
    (folder / "steam_backlight.mp4").write_bytes(b"x" * 250)
    (folder / "manifest.json").write_text(json.dumps({"clips": [{"id": "steam_backlight", "model": "Lightricks/LTX-Video"}]}))
    data = kaggle_bank.ingest_dir(str(folder))
    assert uploaded
    assert any(clip["concept"] == "steam_backlight" for clip in data["clips"])


def test_daily_run_prefers_unused_matching_bank_clip(tmp_path, monkeypatch):
    monkeypatch.setenv("BG_BANK_MANIFEST", str(tmp_path / "manifest.json"))
    monkeypatch.setenv("CLIP_BANK_USAGE", str(tmp_path / "usage.json"))
    kaggle_bank.reset_session()
    clip = tmp_path / "steam.mp4"
    clip.write_bytes(b"z" * 1200)
    kaggle_bank.save_manifest({"clips": [
        {"id": "kaggle:steam_backlight", "concept": "steam_backlight", "query": "steam", "path": str(clip), "model": "ltx"},
        {"id": "kaggle:rain_window_cafe", "concept": "rain_window_cafe", "query": "rain_window", "path": str(clip), "model": "ltx"},
    ]})
    taken = kaggle_bank.take(_choice(), "lab", 5)
    assert taken["id"] == "kaggle:steam_backlight"
    kaggle_bank.remember(taken)
    again = kaggle_bank.take(_choice(format="reel"), "lab", 5)
    assert again is None


def test_kaggle_push_masks_derived_token_and_skips_without_secrets(tmp_path, monkeypatch, capsys, caplog):
    caplog.set_level(logging.INFO)
    for name in _KAGGLE_ALIASES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(kaggle_bank, "_run", lambda *a, **k: (_ for _ in ()).throw(AssertionError("called")))
    assert kaggle_bank.main() == 0
    assert "kaggle auth: missing" in capsys.readouterr().out
    monkeypatch.setenv("KAGGLE_USERNAME", "purity-user")
    monkeypatch.setenv("KAGGLE_KEY", "kaggle-secret-key")
    monkeypatch.setenv("KAGGLE_CONFIG_DIR", str(tmp_path / "kaggle"))

    class _Proc:
        def __init__(self):
            self.returncode = 0
            self.stdout = "pushed kaggle-secret-key"
            self.stderr = ""

    monkeypatch.setattr(kaggle_bank, "_run", lambda *a, **k: _Proc())
    assert kaggle_bank.push() == 0
    out = capsys.readouterr().out
    derived = base64.b64encode(b"purity-user:kaggle-secret-key").decode()
    assert f"::add-mask::{derived}" in out
    assert f"::add-mask::Basic {derived}" in out
    visible = out.replace(f"::add-mask::{derived}", "").replace(f"::add-mask::Basic {derived}", "")
    assert "kaggle-secret-key" not in visible
    assert "kaggle-secret-key" not in caplog.text
    stored = json.loads((tmp_path / "kaggle" / "kaggle.json").read_text())
    assert stored["key"] == "kaggle-secret-key"
    if os.name != "nt": assert oct(os.stat(tmp_path / "kaggle" / "kaggle.json").st_mode & 0o777) == "0o600"


def test_kaggle_api_token_is_passed_to_the_cli_and_not_logged(tmp_path, monkeypatch, capsys, caplog):
    caplog.set_level(logging.INFO)
    for name in _KAGGLE_ALIASES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("KAGGLE_TOKEN", "KGAT_test_token_value")
    monkeypatch.setenv("KAGGLE_USERNAME", "purity-user")
    monkeypatch.setenv("KAGGLE_CONFIG_DIR", str(tmp_path / "kaggle"))
    monkeypatch.setattr(kaggle_auth.urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(OSError("offline")))
    seen = {}

    class _Proc:
        returncode = 0
        stdout = "pushed KGAT_test_token_value"
        stderr = ""

    def _run(args, secrets, owner=""):
        seen["args"] = args
        seen["secrets"] = list(secrets)
        seen["token"] = os.environ.get("KAGGLE_API_TOKEN")
        seen["owner"] = owner
        return _Proc()

    monkeypatch.setattr(kaggle_bank, "_run", _run)
    assert kaggle_bank.push() == 0
    assert seen["args"][:3] == ["kaggle", "kernels", "push"]
    assert seen["token"] == "KGAT_test_token_value"
    assert "KGAT_test_token_value" in seen["secrets"]
    assert not (tmp_path / "kaggle" / "kaggle.json").exists()
    out = capsys.readouterr().out
    visible = out.replace("::add-mask::KGAT_test_token_value", "").replace("::add-mask::Bearer KGAT_test_token_value", "")
    assert "KGAT_test_token_value" not in visible
    assert "KGAT_test_token_value" not in caplog.text


def test_username_falls_back_when_the_token_names_nobody(monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    for name in _KAGGLE_ALIASES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("KAGGLE_API_TOKEN", "KGAT_test_token_value")
    monkeypatch.setenv("KAGGLE_USERNAME", "purity-user")
    monkeypatch.setenv("KAGGLE_KEY", "")
    monkeypatch.setattr(kaggle_auth.shutil, "which", lambda _name: None)
    monkeypatch.setattr(kaggle_auth.urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(OSError("offline")))
    env = kaggle_bank._kaggle_env()
    assert env["KAGGLE_USERNAME"] == "purity-user"
    assert "KAGGLE_KEY" not in env
    assert kaggle_bank._owner_from_token("KGAT_test_token_value") == "purity-user"
    assert "using KAGGLE_USERNAME" in caplog.text
    assert "KGAT_test_token_value" not in caplog.text
    assert kaggle_bank._username_in_text("- username: None") == ""
    assert kaggle_bank._username_in_text("- username: purity-user") == "purity-user"


def test_token_account_wins_and_a_token_is_not_a_username(monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    for name in _KAGGLE_ALIASES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("KAGGLE_USERNAME", "KGAT_pasted_token")
    monkeypatch.setattr(kaggle_auth.shutil, "which", lambda _name: None)
    state = {"mode": "fail"}

    class _Resp:
        def read(self, _n=4096):
            return b'{"active":true,"username":"token-user"}'

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    def _open(*_a, **_k):
        if state["mode"] == "fail":
            raise OSError("offline")
        return _Resp()

    monkeypatch.setattr(kaggle_auth.urllib.request, "urlopen", _open)
    assert kaggle_bank._owner_from_token("KGAT_test_token_value") == ""
    assert "not a slug" in caplog.text
    assert "KGAT_pasted_token" not in caplog.text
    state["mode"] = "ok"
    monkeypatch.setenv("KAGGLE_USERNAME", "secret-user")
    assert kaggle_bank._owner_from_token("KGAT_test_token_value") == "token-user"
    assert "token account" in caplog.text
    assert "KGAT_test_token_value" not in caplog.text


def _kaggle_pull_env(monkeypatch, tmp_path):
    for name in _KAGGLE_ALIASES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("KAGGLE_USERNAME", "purity-user")
    monkeypatch.setenv("KAGGLE_KEY", "kaggle-secret-key")
    monkeypatch.setenv("KAGGLE_CONFIG_DIR", str(tmp_path / "kaggle"))


def test_error_status_prints_masked_kernel_log(tmp_path, monkeypatch, capsys, caplog):
    caplog.set_level(logging.INFO)
    _kaggle_pull_env(monkeypatch, tmp_path)
    calls = []

    def _run(args, secrets, owner=""):
        calls.append(list(args))
        if args[1:3] == ["kernels", "status"]:
            stdout = 'purity-user/purity-beans-bg-bank has status "KernelWorkerStatus.ERROR"\n'
            return subprocess.CompletedProcess(args, 0, stdout, "")
        if args[1:3] == ["kernels", "output"]:
            folder = args[args.index("-p") + 1]
            os.makedirs(folder, exist_ok=True)
            log_path = os.path.join(folder, "purity-beans-bg-bank.log")
            with open(log_path, "w", encoding="utf-8") as handle:
                handle.write("boot\n" * 3)
                handle.write("crash kaggle-secret-key KGAT_test_token_value at cuda\n")
            return subprocess.CompletedProcess(args, 0, "saved kaggle-secret-key", "")
        raise AssertionError(args)

    monkeypatch.setattr(kaggle_bank, "_run", _run)
    monkeypatch.setattr(kaggle_bank, "ingest_dir", lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("ingest")))
    assert kaggle_bank.pull() == 0
    output_calls = [cmd for cmd in calls if cmd[1:3] == ["kernels", "output"]]
    assert output_calls == [["kaggle", "kernels", "output", "purity-user/purity-beans-bg-bank", "-p", output_calls[0][5]]]
    assert output_calls[0][5]
    visible = capsys.readouterr().out
    derived = base64.b64encode(b"purity-user:kaggle-secret-key").decode()
    for secret in ("kaggle-secret-key", derived, "KGAT_test_token_value"):
        visible = visible.replace(f"::add-mask::{secret}", "").replace(f"::add-mask::Basic {secret}", "")
    assert "kernel error log tail" in visible
    assert "crash *** *** at cuda" in visible
    assert "kaggle-secret-key" not in visible
    assert "KGAT_test_token_value" not in visible
    assert "kaggle-secret-key" not in caplog.text
    assert "KGAT_test_token_value" not in caplog.text
    assert "kernel not complete" in caplog.text


def test_running_kernel_does_not_download_output(tmp_path, monkeypatch, capsys):
    _kaggle_pull_env(monkeypatch, tmp_path)
    calls = []

    def _run(args, secrets, owner=""):
        calls.append(list(args))
        stdout = 'purity-user/purity-beans-bg-bank has status "KernelWorkerStatus.RUNNING"\n'
        return subprocess.CompletedProcess(args, 0, stdout, "")

    monkeypatch.setattr(kaggle_bank, "_run", _run)
    assert kaggle_bank.pull() == 0
    assert [cmd[1:3] for cmd in calls] == [["kernels", "status"]]
    assert "kernel error log tail" not in capsys.readouterr().out


def test_complete_kernel_still_ingests_output(tmp_path, monkeypatch):
    _kaggle_pull_env(monkeypatch, tmp_path)
    ingested = []

    def _run(args, secrets, owner=""):
        if args[1:3] == ["kernels", "status"]:
            stdout = 'purity-user/purity-beans-bg-bank has status "KernelWorkerStatus.COMPLETE"\n'
            return subprocess.CompletedProcess(args, 0, stdout, "")
        if args[1:3] == ["kernels", "output"]:
            folder = args[args.index("-p") + 1]
            os.makedirs(folder, exist_ok=True)
            return subprocess.CompletedProcess(args, 0, "", "")
        raise AssertionError(args)

    monkeypatch.setattr(kaggle_bank, "_run", _run)
    monkeypatch.setattr(kaggle_bank, "ingest_dir", lambda folder: ingested.append(folder) or {"clips": []})
    assert kaggle_bank.pull() == 0
    assert len(ingested) == 1


def test_cli_stderr_is_logged_and_masked(monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    for name in _KAGGLE_ALIASES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("KAGGLE_API_TOKEN", "KGAT_test_token_value")
    monkeypatch.setenv("KAGGLE_KEY", " ")
    seen = {}

    def _run(args, capture_output, text, env, check, timeout):
        seen["env"] = env
        seen["timeout"] = timeout
        return type("P", (), {"returncode": 7, "stdout": "ok", "stderr": "fail KGAT_test_token_value"})()

    monkeypatch.setattr(kaggle_bank.subprocess, "run", _run)
    proc = kaggle_bank._run(["kaggle", "kernels", "status", "purity-user/purity-beans-bg-bank"], ["KGAT_test_token_value"], "purity-user")
    assert proc.returncode == 7
    assert seen["env"]["KAGGLE_API_TOKEN"] == "KGAT_test_token_value"
    assert seen["env"]["KAGGLE_USERNAME"] == "purity-user"
    assert "KAGGLE_KEY" not in seen["env"]
    assert "rc=7" in caplog.text and "stderr=" in caplog.text
    assert "KGAT_test_token_value" not in caplog.text


def test_main_logs_when_the_username_stays_unresolved(monkeypatch, caplog, capsys):
    caplog.set_level(logging.INFO)
    for name in _KAGGLE_ALIASES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("KAGGLE_API_TOKEN", "KGAT_test_token_value")
    monkeypatch.setattr(kaggle_auth.shutil, "which", lambda _name: None)
    monkeypatch.setattr(kaggle_auth.urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(OSError("offline")))
    assert kaggle_bank.main() == 1
    out = capsys.readouterr().out
    assert "kaggle auth: present" in out
    assert "kaggle username: missing" in out
    assert "unresolved" in caplog.text
    assert "KGAT_test_token_value" not in caplog.text
    assert "KGAT_test_token_value" not in out.replace("::add-mask::KGAT_test_token_value", "").replace("::add-mask::Bearer KGAT_test_token_value", "")


def test_probe_uses_bearer_token_and_hides_it(monkeypatch, capsys):
    for name in SECRET_NAMES:
        monkeypatch.delenv(name, raising=False)
    for name in _KAGGLE_ALIASES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("KAGGLE_API_TOKEN", "KGAT_test_token_value")
    seen = {}

    def transport(method, url, headers, timeout, data=None):
        seen["method"] = method
        seen["url"] = url
        seen["auth"] = headers.get("Authorization")
        seen["body"] = data
        return 200, b'{"active":true,"username":"purity-user"}'

    monkeypatch.setattr(background_probe, "_default_transport", transport)
    rows = {row["name"]: row for row in background_probe.probe_results()}
    assert rows["kaggle_gpu"]["status"] == "live"
    assert seen["method"] == "POST"
    assert seen["url"].endswith("/IntrospectToken")
    assert seen["auth"] == "Bearer KGAT_test_token_value"
    assert b"KGAT_test_token_value" in seen["body"]
    out = capsys.readouterr().out
    visible = out.replace("::add-mask::KGAT_test_token_value", "").replace("::add-mask::Bearer KGAT_test_token_value", "")
    assert "KGAT_test_token_value" not in visible
    assert background_probe._token_state(200, b'{"active":false}') == "down"


def test_http_404_and_cloudflare_block_are_not_live():
    assert background_probe._http_state(200) == "live"
    assert background_probe._http_state(400) == "reachable"
    assert background_probe._http_state(422) == "reachable"
    assert background_probe._http_state(418) == "down"
    assert background_probe._http_state(404) == "down"
    assert background_probe._http_state(401) == "down"
    assert background_probe._http_state(429) == "quota"


def test_pexels_search_sends_named_user_agent(monkeypatch):
    monkeypatch.setenv("PEXELS_API_KEY", "pexels-test-key")
    captured = {}

    class _Resp:
        def read(self):
            return b'{"videos":[]}'

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def opener(req, timeout):
        captured["ua"] = req.get_header("User-agent")
        return _Resp()

    monkeypatch.setattr(stock_video, "_open", opener)
    stock_video.pexels({"concept": "steam_backlight", "scene": "steam"}, "lab", 5)
    assert captured["ua"] == stock_video.USER_AGENT
    assert "Python-urllib" not in captured["ua"]


def test_pixazo_lite_route_400_is_live_and_does_not_send_a_prompt(monkeypatch, capsys):
    for name in SECRET_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PIXAZO_API_KEY", "pixazo-test-key")
    seen = []

    def transport(method, url, headers, timeout, data=None):
        seen.append((url, data))
        if "ltx-2-5-lite" in url:
            return 400, b'{"message":"duration rejected"}'
        return 500, b""

    monkeypatch.setattr(background_probe, "_default_transport", transport)
    rows = {row["name"]: row for row in background_probe.probe_results()}
    assert rows["pixazo"]["status"] == "reachable"
    assert rows["pixazo"]["detail"] == "http 400"
    assert seen and b"duration" in seen[0][1]
    assert b"prompt" not in seen[0][1]
    assert "pixazo-test-key" not in capsys.readouterr().out


def test_hf_probe_checks_space_hosts(monkeypatch):
    for name in SECRET_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HF_TOKEN", "hf-test-token")
    seen = []

    def transport(method, url, headers, timeout, data=None):
        seen.append(url)
        if "whoami" in url:
            return 200, b"{}"
        if "lightricks-ltx-video-distilled" in url:
            return 200, b"ok"
        if "wan-ai-wan2-1" in url:
            return 404, b"missing"
        return 500, b""

    monkeypatch.setattr(background_probe, "_default_transport", transport)
    rows = {row["name"]: row for row in background_probe.probe_results()}
    assert rows["hf_ltx"]["status"] == "live"
    assert rows["hf_wan"]["status"] == "down"
    assert any("lightricks-ltx-video-distilled.hf.space" in url for url in seen)


def test_probe_reports_skips_and_hides_secrets(monkeypatch, capsys):
    for name in SECRET_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PIXABAY_API_KEY", "supersecretpixabay")
    for name in _KAGGLE_ALIASES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("KAGGLE_USERNAME", "purity-user")
    monkeypatch.setenv("KAGGLE_KEY", "kaggle-secret-key")
    seen = []

    def transport(method, url, headers, timeout, data=None):
        seen.append(url)
        return 200, b"{}"

    monkeypatch.setattr(background_probe, "_default_transport", transport)
    assert background_probe.main() == 0
    out = capsys.readouterr().out
    assert "supersecretpixabay" not in out
    assert "kaggle-secret-key" not in out
    assert "pixabay=live" in out
    assert "coded=live" in out
    assert "hf_ltx=skipped" in out
    assert "pexels=skipped" in out
    derived = base64.b64encode(b"purity-user:kaggle-secret-key").decode()
    assert f"::add-mask::{derived}" in out
    assert any("key=supersecretpixabay" in url for url in seen)


def test_workflows_wire_probe_and_do_not_dispatch_publish():
    daily = (ROOT / ".github/workflows/daily.yml").read_text(encoding="utf-8")
    weekly = (ROOT / ".github/workflows/kaggle-backgrounds.yml").read_text(encoding="utf-8")
    assert "python -m content_generator.creative.background_probe" in daily
    assert "python -m content_generator.creative.background_probe" in weekly
    for name in SECRET_NAMES:
        assert f"{name}: ${{{{ secrets.{name} }}}}" in daily
    assert "GH_TOKEN: ${{ github.token }}" in daily
    assert "python -m content_generator.creative.kaggle_bank" in weekly
    assert "workflow_dispatch:" in weekly
    assert "schedule:" not in weekly
    assert "kaggle>=2.2.4" in weekly
    assert "'kaggle>=2.2.4' 'six'" in weekly
    assert 'print("kaggle auth: "' in weekly
    assert "KAGGLE_API_TOKEN: ${{ secrets.KAGGLE_API_TOKEN }}" in weekly
    for label, text in (("daily", daily), ("weekly", weekly)):
        start = 0
        while True:
            at = text.find("KAGGLE_API_TOKEN: ${{ secrets.KAGGLE_API_TOKEN }}", start)
            if at < 0:
                break
            window = text[at:at + 400]
            assert "KAGGLE_USERNAME: ${{ secrets.KAGGLE_USERNAME }}" in window, label
            start = at + 1
    assert "kaggle username: " in weekly
    assert "gh workflow run" not in weekly
    assert "daily.yml" not in weekly
    assert "retry-unposted" not in weekly


def test_official_cutout_ignores_stock_and_untrusted_jars(tmp_path, monkeypatch):
    from content_generator.creative import jar_provenance as jp
    outside = tmp_path / "stock_jar.png"
    outside.write_bytes(b"not-a-real-jar")
    canonical = os.path.join(pc._DIR, pc.CUTOUTS["bold"])
    registry = {
        "bad": {"asset_real_jar_verified": True, "jar_asset_id": str(outside), "render_source": "approved_photo"},
        "ok": {"asset_real_jar_verified": True, "jar_asset_id": canonical, "render_source": "cinematic_real_jar"},
    }
    monkeypatch.setattr(jp, "_load_registry", lambda: registry)
    chosen = pc.official_jar_asset("bold")
    assert os.path.basename(chosen) == os.path.basename(canonical)
    assert "stock_jar" not in chosen


def test_cinematic_composites_official_cutout(monkeypatch, tmp_path):
    from content_generator.creative import cinematic_motion as cm
    seen = {}
    real_load = pc.load_jar
    canonical = os.path.join(pc._DIR, pc.CUTOUTS["bold"])

    def spy(sku, height, source=None):
        seen["source"] = source
        return real_load(sku, height, source=source)

    monkeypatch.setattr(pc, "load_jar", spy)
    monkeypatch.setattr(pc, "official_jar_asset", lambda sku: canonical)
    meta = cm.render_cinematic_video("bold", [{"on": "Morning steam", "sub": "Brew it slow"}], str(tmp_path / "c.mp4"),
                                     seconds=1.0, seed=0, audio=None)
    assert seen["source"] == canonical
    assert meta["jar_asset_id"] == canonical



def test_kaggle_credentials_parse_api_token(monkeypatch):
    monkeypatch.delenv("KAGGLE_USERNAME", raising=False)
    monkeypatch.delenv("KAGGLE_KEY", raising=False)
    monkeypatch.delenv("KAGGLE_API_TOKEN", raising=False)

    # Empty case
    assert kaggle_bank._credentials() == ("", "")
    assert background_probe._kaggle_basic() == ""

    # JSON token case
    token_json = json.dumps({"username": "purity_json_user", "key": "secret_key_123"})
    monkeypatch.setenv("KAGGLE_API_TOKEN", token_json)
    assert kaggle_bank._credentials() == ("purity_json_user", "secret_key_123")
    basic = background_probe._kaggle_basic()
    assert basic == base64.b64encode(b"purity_json_user:secret_key_123").decode()

    # Colon-separated token case
    monkeypatch.setenv("KAGGLE_API_TOKEN", "purity_colon_user:secret_key_456")
    assert kaggle_bank._credentials() == ("purity_colon_user", "secret_key_456")
    basic_colon = background_probe._kaggle_basic()
    assert basic_colon == base64.b64encode(b"purity_colon_user:secret_key_456").decode()

    # Direct username and key precedence
    monkeypatch.setenv("KAGGLE_USERNAME", "direct_user")
    monkeypatch.setenv("KAGGLE_KEY", "direct_key")
    assert kaggle_bank._credentials() == ("direct_user", "direct_key")
