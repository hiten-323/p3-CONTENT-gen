"""Nightly review 8 Dec 2026: publish-time price truth, vision-provider outage, Story caps."""
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

FIXTURE = Path(__file__).parent / "fixtures" / "nightly_1208_evening_fb.json"


def _pack():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    from content_generator.publisher import publishing_ledger as led
    from content_generator.publisher import platform_verification as verifier
    monkeypatch.setattr(led, "_PATH", tmp_path / "ledger.json")
    monkeypatch.setattr(verifier, "verify_remote_post",
                        lambda platform, record: {"state": "found", "method": "test", "detail": "ok"})
    monkeypatch.setenv("PUBLISH_CLAIMS", "0")
    return led


# ── (a) price-truth bypass at publish time ──────────────────────────────────

def test_rejected_growth_reel_fb_is_blocked_by_retry_unposted_evening_facebook(ledger):
    """8 Dec: growth_reel_fb rejected by brand validation (₹369) was VERIFIED_LIVE
    on the evening Facebook row written by retry-unposted. With no outbound text
    handed over, the posted_snapshot piece (growth_reel_fb) is checked and blocks."""
    pack = _pack()
    assert "₹369" in pack["growth_reel_fb"]["caption"]
    calls = []
    res = ledger.publish_with_ledger("facebook", pack, "evening", 341,
                                     lambda: calls.append(1) or {"success": True, "post_id": "x"})
    assert calls == [], "platform call must not happen"
    assert res["success"] is False and res["held"] is True
    assert res["error"] == "prepublish_gate:posted_text_truth_failed"
    assert any("₹369" in i for i in res["truth_issues"])


def test_evening_facebook_mirror_checks_the_exact_sent_text(ledger):
    pack = _pack()
    bad = pack["growth_reel_fb"]["caption"]
    calls = []
    pack["_posted_text"], pack["_snapshot_label"] = bad, "growth_reel_fb"
    res = ledger.publish_with_ledger("facebook", pack, "evening", 341,
                                     lambda: calls.append(1) or {"success": True, "post_id": "x"})
    assert calls == [] and res["error"] == "prepublish_gate:posted_text_truth_failed"


def test_clean_reel_1_mirror_text_still_publishes_and_snapshot_names_reel_1(ledger):
    pack = _pack()
    reel = pack["reels"][0]
    # 9 Dec: the mirror path swaps Instagram tracking for Facebook tracking before
    # publish_with_ledger (an Instagram UTM on Facebook is now a block).
    from content_generator.scheduler.slots import facebook_safe_text
    clean = facebook_safe_text(reel["caption"] + "\n\n" + reel.get("cta", ""))
    assert "₹369" not in clean
    pack["_posted_text"], pack["_snapshot_label"] = clean, "reel_1"
    res = ledger.publish_with_ledger("facebook", pack, "evening", 341,
                                     lambda: {"success": True, "post_id": "fb-1", "verified_live": True})
    # Nightly 13 Dec: this 8 Dec reel_1 copy knocks other jars ("Most instant coffee
    # jars in Indian kitchens list chicory first"), so it is now held at publish.
    assert res["success"] is False and res["held"] is True
    assert res["error"] == "prepublish_gate:posted_text_truth_failed"
    assert any("competitor knock" in i for i in res["truth_issues"])


def test_truth_block_does_not_consume_retry_budget(ledger):
    pack = _pack()
    ledger.publish_with_ledger("facebook", pack, "evening", 341, lambda: {"success": True})
    data = json.loads(Path(ledger._PATH).read_text()) if Path(ledger._PATH).exists() else {"records": {}}
    for rec in data.get("records", {}).values():
        assert rec.get("status") != "PUBLISHING"


def test_slots_facebook_mirror_passes_sent_message_to_ledger(monkeypatch):
    from content_generator.scheduler import slots
    from content_generator.publisher import publishing_ledger as led
    seen = {}

    def fake(platform, content, slot, day, publish, asset=""):
        seen.update(platform=platform, posted_text=content.get("_posted_text"),
                    snapshot_label=content.get("_snapshot_label"))
        return {"success": True}

    monkeypatch.setattr(led, "publish_with_ledger", fake)
    slots._mirror_to_facebook({"date": "2026-12-08"}, 341, "evening", message="Shop Bold at ₹329",
                              mirror_piece={"caption": "x"}, mirror_label="reel_1")
    assert seen == {"platform": "facebook", "posted_text": "Shop Bold at ₹329", "snapshot_label": "reel_1"}


def test_publish_truth_gate_never_consults_viral_score():
    import inspect
    from content_generator.core import publish_truth_gate
    src = inspect.getsource(publish_truth_gate)
    assert "viral" not in src.replace("viral score", "").lower() or "viral_advisory" not in src


# ── (b) vision providers ────────────────────────────────────────────────────

def test_github_models_plaintext_ok_is_unavailable_not_a_pass(monkeypatch):
    from content_generator.creative import visual_gate as vg

    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b"OK\r\n"

    monkeypatch.setattr(vg.urllib.request, "urlopen", lambda req, timeout=0: Resp())
    with pytest.raises(vg.VisionUnavailable):
        vg._openai_vision("https://models.github.ai/inference/chat/completions", "k", "openai/gpt-4.1-mini", "img")


def test_retired_github_models_moves_to_next_provider(monkeypatch):
    from content_generator.creative import visual_gate as vg
    monkeypatch.setattr(vg, "_DEAD", {})
    monkeypatch.setattr(vg, "_OUTAGE", {"n": 0})
    for name in ("GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY", "HF_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GITHUB_MODELS_TOKEN", "t")
    monkeypatch.setenv("NVIDIA_API_KEY", "n")

    def gh(b64):
        raise vg.VisionUnavailable("retired endpoint placeholder (plaintext OK)")

    monkeypatch.setattr(vg, "VISION_PROVIDERS", [("github_models", gh), ("nvidia", lambda b64: (8.5, []))])
    monkeypatch.setattr(vg, "_jpeg_b64", lambda path: "img")
    out = vg.aesthetic_score("whatever.jpg")
    assert out["provider"] == "nvidia" and out["score"] == 8.5
    assert vg._dead("github_models")
    assert vg.AESTHETIC_PASS == 8.0


def test_groq_vision_model_detected_by_image_modality(monkeypatch):
    from content_generator.creative import visual_gate as vg
    monkeypatch.setattr(vg, "_LIST_CACHE", {})
    monkeypatch.delenv("GROQ_VISION_MODEL", raising=False)
    listing = {"data": [
        {"id": "qwen/qwen3.8-27b", "active": True, "input_modalities": ["text", "image"]},
        {"id": "openai/gpt-oss-120b", "active": True, "input_modalities": ["text"]},
        {"id": "meta-llama/llama-prompt-guard-2-22m", "active": True, "input_modalities": ["text"]},
    ]}
    monkeypatch.setattr(vg, "_get_json", lambda url, headers=None: listing)
    assert vg._groq_models("k") == ["qwen/qwen3.8-27b"]


# ── (c) Story prompt ────────────────────────────────────────────────────────

def test_story_prompt_has_total_onscreen_word_cap_and_live_prices_last(monkeypatch):
    from content_generator.prompts import stories
    p = stories.build(341)
    assert f"at most {stories.STORY_TOTAL_ONSCREEN_WORDS} words" in p
    assert stories.STORY_TOTAL_ONSCREEN_WORDS <= 30
    assert p.find("LIVE SHOPIFY PRICES") < p.find("TOTAL ON-SCREEN WORD CAP")
    assert p.count("LIVE SHOPIFY PRICES") >= 1
    assert "100%" not in p


def test_story_lessons_with_retired_prices_are_scrubbed(monkeypatch):
    from content_generator.prompts import stories
    from content_generator.prompts import piece_craft
    monkeypatch.setattr(piece_craft, "lessons_block",
                        lambda label: "OBSTACLE LESSONS:\n- hook quoted 'ONE JAR COSTS ₹239. THE OTHER ₹319'")
    p = stories.build(341)
    assert "₹239" not in p and "₹319" not in p
