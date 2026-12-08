"""Focused contract tests for the DeepSeek-first LLM configuration/provider."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from content_generator.providers import deepseek


ROOT = Path(__file__).resolve().parents[1]


class _Response:
    def __init__(self, status_code: int, body: dict | None = None, text: str = ""):
        self.status_code = status_code
        self._body = body or {}
        self.text = text

    def json(self):
        return self._body


def test_deepseek_is_first_choice_for_every_content_route():
    config = json.loads((ROOT / "config" / "provider_routing.json").read_text(encoding="utf-8"))
    routes = config["routes"]
    assert routes
    assert all(route[0] == "deepseek" for route in routes.values())
    assert config["primary_providers"] == ["deepseek"]
    # Existing providers remain configured behind DeepSeek for recovery.
    assert all("xai" in route[1:] for route in routes.values())


def test_default_model_is_current_supported_flash_not_retired_chat_alias():
    assert deepseek.MODELS == ["deepseek-flash"]


def test_retired_model_aliases_are_normalized_to_supported_flash(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_MODELS", "deepseek-chat,deepseek-v4-flash,deepseek-flash")
    assert deepseek._configured_models() == ["deepseek-flash"]


def test_deepseek_is_not_misrepresented_as_a_free_tier():
    config = json.loads((ROOT / "config" / "provider_routing.json").read_text(encoding="utf-8"))
    quota = config["daily_free_quota"]
    assert quota["deepseek"]["paid"] is True
    assert "requests" not in quota["deepseek"]
    assert "tokens" not in quota["deepseek"]


def test_missing_key_skips_without_network_call(monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)

    def forbidden_post(*_args, **_kwargs):
        raise AssertionError("DeepSeek request must not run without a key")

    monkeypatch.setattr(deepseek._http, "post", forbidden_post)
    assert deepseek.call("prompt", 100) == (None, {})


def test_success_uses_configured_endpoint_and_records_token_usage(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-secret")
    monkeypatch.setattr(deepseek, "MODELS", ["deepseek-flash"])
    calls = []

    def post(url, **kwargs):
        calls.append((url, kwargs))
        return _Response(200, {
            "choices": [{"message": {"content": '{"ok": true}'}}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 8},
        })

    monkeypatch.setattr(deepseek._http, "post", post)
    text, usage = deepseek.call("safe test prompt", 256)

    assert text == '{"ok": true}'
    assert calls[0][0] == "https://api.deepseek.com/chat/completions"
    assert calls[0][1]["headers"]["Authorization"] == "Bearer test-secret"
    assert calls[0][1]["json"]["model"] == "deepseek-flash"
    assert calls[0][1]["json"]["max_tokens"] == 256
    assert usage == {"prompt_tokens": 12, "completion_tokens": 8, "model": "deepseek-flash"}


def test_insufficient_balance_is_reported_as_quota_failure(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-secret")
    monkeypatch.setattr(deepseek, "MODELS", ["deepseek-flash"])
    monkeypatch.setattr(deepseek._http, "post", lambda *_a, **_k: _Response(402, text="insufficient balance"))

    text, usage = deepseek.call("prompt", 100)
    assert text is None
    assert usage["status_code"] == 429
    assert usage["model"] == "deepseek-flash"


def test_auth_failure_stops_model_retries(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-secret")
    monkeypatch.setattr(deepseek, "MODELS", ["bad-model", "second-model"])
    calls = []

    def post(_url, **kwargs):
        calls.append(kwargs["json"]["model"])
        return _Response(401, text="invalid key")

    monkeypatch.setattr(deepseek._http, "post", post)
    text, usage = deepseek.call("prompt", 100)

    assert text is None
    assert usage["status_code"] == 401
    assert calls == ["bad-model"]


def test_malformed_success_payload_falls_through_to_next_model(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-secret")
    monkeypatch.setattr(deepseek, "MODELS", ["bad-model", "good-model"])
    responses = iter([
        _Response(200, {"choices": []}),
        _Response(200, {
            "choices": [{"message": {"content": '{"recovered": true}'}}],
            "usage": {"prompt_tokens": 2, "completion_tokens": 3},
        }),
    ])
    calls = []

    def post(_url, **kwargs):
        calls.append(kwargs["json"]["model"])
        return next(responses)

    monkeypatch.setattr(deepseek._http, "post", post)
    text, usage = deepseek.call("prompt", 100)

    assert text == '{"recovered": true}'
    assert usage["model"] == "good-model"
    assert calls == ["bad-model", "good-model"]
