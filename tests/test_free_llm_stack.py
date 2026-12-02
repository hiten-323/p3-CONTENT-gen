"""Groq per-model rotation, SambaNova wiring, and free-stack first-pass critique.

No live keys: HTTP is stubbed. Run 46693713275 showed openai/gpt-oss-120b
TPD Limit 200000 / Used 195989, then openai/gpt-oss-20b TPM Limit 8000 /
Used 4774, after which the router tripped the whole Groq provider for 2 min.
"""
from __future__ import annotations

import pytest

from content_generator.core import first_pass
from content_generator.providers import groq, sambanova


class _Response:
    def __init__(self, status_code: int, body: dict | None = None, text: str = "", headers=None):
        self.status_code = status_code
        self._body = body or {}
        self.text = text
        self.headers = headers or {}

    def json(self):
        return self._body


@pytest.fixture(autouse=True)
def _reset_groq():
    groq.reset_model_cooldowns()
    yield
    groq.reset_model_cooldowns()


def test_groq_rotates_off_a_tpd_model_onto_the_next_one(monkeypatch):
    monkeypatch.setattr(groq, "MODELS", ["openai/gpt-oss-120b", "qwen/qwen3.8-27b"])
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    good = {
        "choices": [{"message": {"content": '{"ok": true}'}}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5},
    }
    tpd = (
        'Rate limit reached for model `openai/gpt-oss-120b` in organization '
        '`org_test` service tier `on_demand` on tokens per day (TPD): '
        'Limit 200000, Used 195989, Requested 8000.'
    )
    calls = []

    def post(*_args, **kwargs):
        model = kwargs["json"]["model"]
        calls.append(model)
        if model.endswith("120b"):
            return _Response(429, text=f'{{"error":{{"message":"{tpd}"}}}}')
        return _Response(200, good)

    monkeypatch.setattr(groq._http, "post", post)
    text, usage = groq.call("short prompt", 100)
    assert text == '{"ok": true}'
    assert usage["model"] == "qwen/qwen3.8-27b"
    assert calls == ["openai/gpt-oss-120b", "qwen/qwen3.8-27b"]

    # A later call must not hit the TPD-exhausted model again.
    calls.clear()
    text, usage = groq.call("short prompt", 100)
    assert usage["model"] == "qwen/qwen3.8-27b"
    assert calls == ["qwen/qwen3.8-27b"]


def test_groq_tpm_429_skips_that_model_and_does_not_fail_the_provider(monkeypatch):
    monkeypatch.setattr(groq, "MODELS", ["openai/gpt-oss-20b", "qwen/qwen3.8-27b"])
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    good = {
        "choices": [{"message": {"content": '{"ok": true}'}}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5},
    }
    tpm = (
        "Rate limit reached for model `openai/gpt-oss-20b` in organization "
        "`org_test` service tier `on_demand` on tokens per minute (TPM): "
        "Limit 8000, Used 4774, Requested 5120. Please try again in 2s."
    )
    calls = []

    def post(*_args, **kwargs):
        model = kwargs["json"]["model"]
        calls.append(model)
        if "gpt-oss-20b" in model:
            return _Response(429, text=f'{{"error":{{"message":"{tpm}"}}}}', headers={"retry-after": "2"})
        return _Response(200, good)

    monkeypatch.setattr(groq._http, "post", post)
    text, usage = groq.call("short prompt", 100)
    assert text == '{"ok": true}'
    assert usage["model"] == "qwen/qwen3.8-27b"
    assert calls == ["openai/gpt-oss-20b", "qwen/qwen3.8-27b"]
    kind, cooldown = groq.classify_rate_limit(429, tpm, _Response(429, text=tpm, headers={"retry-after": "2"}))
    assert kind == "tpm"
    assert cooldown == 2


def test_sambanova_is_wired_and_rotates_models(monkeypatch):
    monkeypatch.setenv("SAMBANOVA_API_KEY", "sn_test")
    monkeypatch.setattr(sambanova, "MODELS", ["DeepSeek-V3.1", "gpt-oss-120b"])
    good = {
        "choices": [{"message": {"content": "hello from samba"}}],
        "usage": {"prompt_tokens": 3, "completion_tokens": 2},
    }
    calls = []

    def post(url, headers=None, timeout=None, json=None):
        assert url == "https://api.sambanova.ai/v1/chat/completions"
        assert headers["Authorization"] == "Bearer sn_test"
        calls.append(json["model"])
        if json["model"] == "DeepSeek-V3.1":
            return _Response(429, text="rate limited")
        return _Response(200, good)

    monkeypatch.setattr(sambanova._http, "post", post)
    text, usage = sambanova.call("prompt", 50)
    assert text == "hello from samba"
    assert usage["model"] == "gpt-oss-120b"
    assert calls == ["DeepSeek-V3.1", "gpt-oss-120b"]
    assert sambanova.get_key() == "sn_test"


def test_sambanova_without_a_key_is_a_no_op(monkeypatch):
    monkeypatch.delenv("SAMBANOVA_API_KEY", raising=False)
    posted = []
    monkeypatch.setattr(sambanova._http, "post", lambda *a, **k: posted.append(True))
    text, usage = sambanova.call("prompt", 50)
    assert text is None and usage == {} and posted == []


def test_free_stack_self_critique_activates_on_groq_and_caps_rounds(monkeypatch):
    for k in ("XAI_API_KEY", "DEEPSEEK_API_KEY", "OPENROUTER_API_KEY",
              "OPENROUTER_MODELS", "FIRST_PASS_CLOUD_FALLBACKS", "GEMINI_API_KEY",
              "SAMBANOVA_API_KEY", "GROQ_API_KEY", "NVIDIA_API_KEY",
              "FIRST_PASS_SELF_CRITIQUE", "FIRST_PASS_ROUNDS"):
        monkeypatch.delenv(k, raising=False)
    assert first_pass.free_stack_provider() is None
    assert not first_pass.self_critique_enabled()

    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    assert first_pass.paid_primary_provider() is None
    assert first_pass.free_stack_provider() == "groq"
    assert first_pass.self_critique_enabled()
    assert first_pass.rounds() == first_pass.FREE_MAX_ROUNDS
    monkeypatch.setenv("FIRST_PASS_ROUNDS", "6")
    assert first_pass.rounds() == first_pass.FREE_MAX_ROUNDS

    monkeypatch.setenv("XAI_API_KEY", "xk")
    assert first_pass.paid_primary_provider() == "xai"
    assert first_pass.rounds() == first_pass.MAX_ROUNDS


def test_default_groq_models_are_live_free_tier_ids():
    ids = [m.strip() for m in groq.MODELS if m.strip()]
    assert "openai/gpt-oss-20b" in ids
    assert "qwen/qwen3.8-27b" in ids
    assert "openai/gpt-oss-120b" in ids
    assert "llama-3.1-8b-instant" not in ids
    assert "llama-3.3-70b-versatile" not in ids
    assert "gemini-2.5-flash" not in ids
