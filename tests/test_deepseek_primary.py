"""DeepSeek is the main text writer; the free chain stays as fallback. All mocked."""
import json
import logging
from pathlib import Path

import pytest
import requests

from content_generator.providers import deepseek, llm_router, provider_budget

ROOT = Path(__file__).resolve().parents[1]
FAKE_KEY = "sk-unit-test-not-a-real-key"


class _Resp:
    def __init__(self, status=200, body=None, text=""):
        self.status_code, self._body, self.text = status, body, text

    def json(self):
        return self._body


def _ok(text="{}"):
    return _Resp(200, {"choices": [{"message": {"content": text}}], "usage": {"prompt_tokens": 1, "completion_tokens": 2}})


def test_no_key_is_skipped_without_http(monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.setattr(deepseek._http, "post", lambda *a, **k: pytest.fail("no key: must not call"))
    assert deepseek.call("p", 100) == (None, {})


def test_request_shape_timeout_and_thinking_off(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", FAKE_KEY)
    monkeypatch.delenv("DEEPSEEK_THINKING", raising=False)
    seen = {}

    def post(url, headers=None, json=None, timeout=None):
        seen.update(url=url, headers=headers, json=json, timeout=timeout)
        return _ok('{"a": 1}')

    monkeypatch.setattr(deepseek._http, "post", post)
    text, usage = deepseek.call("hi", 50)
    assert text == '{"a": 1}' and usage["model"] == deepseek.MODELS[0].strip()
    assert seen["url"] == "https://api.deepseek.com/chat/completions"
    assert seen["headers"]["Authorization"] == f"Bearer {FAKE_KEY}"
    assert seen["json"]["thinking"] == {"type": "disabled"}
    connect, read = seen["timeout"]
    assert 0 < connect <= 15 and 5 <= read <= 180


def test_timeout_env_override_and_thinking_on(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_TIMEOUT_S", "33")
    monkeypatch.setenv("DEEPSEEK_THINKING", "on")
    assert deepseek._timeout()[1] == 33.0
    assert not deepseek._thinking_off()
    monkeypatch.setenv("DEEPSEEK_TIMEOUT_S", "junk")
    assert deepseek._timeout()[1] == 90.0


def test_timeout_and_connection_errors_are_retryable_statuses(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", FAKE_KEY)
    monkeypatch.setattr(deepseek, "MODELS", ["m1"])
    for exc, want in ((requests.exceptions.ReadTimeout("slow"), 504),
                      (requests.exceptions.ConnectionError("down"), 503)):
        def post(*a, _e=exc, **k):
            raise _e
        monkeypatch.setattr(deepseek._http, "post", post)
        text, usage = deepseek.call("p", 10)
        assert text is None and usage["status_code"] == want
        assert FAKE_KEY not in json.dumps(usage)


def test_second_model_used_when_first_rejected(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", FAKE_KEY)
    monkeypatch.setattr(deepseek, "MODELS", ["gone", "deepseek-chat"])
    models = []

    def post(url, headers=None, json=None, timeout=None):
        models.append(json["model"])
        return _Resp(400, text="model not found") if json["model"] == "gone" else _ok("x")

    monkeypatch.setattr(deepseek._http, "post", post)
    text, usage = deepseek.call("p", 10)
    assert text == "x" and models == ["gone", "deepseek-chat"] and usage["model"] == "deepseek-chat"


def test_default_order_and_routes_put_deepseek_first():
    assert llm_router._DEFAULT_ORDER[0] == "deepseek"
    assert llm_router._DEFAULT_ORDER.count("deepseek") == 1
    # free providers stay as fallbacks, same relative order
    order = list(llm_router._DEFAULT_ORDER)
    chain = ["gemini", "groq", "cerebras", "openrouter", "huggingface", "nvidia"]
    assert [n for n in order if n in chain] == chain
    cfg = json.loads((ROOT / "config" / "provider_routing.json").read_text())
    for name, route in cfg["routes"].items():
        assert route[0] == "deepseek", name
    assert cfg["primary_providers"][0] == "deepseek"


def test_budget_order_starts_with_deepseek_even_after_429(monkeypatch):
    base = [n for n, _ in llm_router._provider_order()]
    monkeypatch.setattr(provider_budget, "near_limit", lambda p, cfg=None: p == "xai")
    for label in ("fresh_growth_reel", "editorial_linkedin", "fresh_blog"):
        assert provider_budget.order_for(label, base)[0] == "deepseek"


def test_deepseek_serves_and_is_logged_without_key(monkeypatch, caplog):
    monkeypatch.setenv("DEEPSEEK_API_KEY", FAKE_KEY)
    calls = []

    def ds(prompt, max_tokens):
        calls.append("deepseek")
        return '{"ok": 1}', {"model": "deepseek-flash"}

    def other(prompt, max_tokens):
        calls.append("other")
        return '{"ok": 2}', {"model": "o"}

    monkeypatch.setattr(llm_router, "_PROVIDERS", [("deepseek", ds), ("groq", other)])
    from content_generator.core import brand_guard
    monkeypatch.setattr(brand_guard, "build_system_prompt", lambda: "")
    monkeypatch.setattr(provider_budget, "order_for", lambda label, base: list(base))
    with caplog.at_level(logging.INFO):
        assert llm_router.call("p", label="fresh_reel_1") == {"ok": 1}
    assert calls == ["deepseek"]
    log = caplog.text
    assert "PRODUCED_BY=deepseek" in log and "deepseek" in log and "model=deepseek-flash" in log
    assert FAKE_KEY not in log


def test_falls_back_to_free_provider_on_deepseek_failure_and_when_keyless(monkeypatch):
    from content_generator.core import brand_guard
    monkeypatch.setattr(brand_guard, "build_system_prompt", lambda: "")
    monkeypatch.setattr(provider_budget, "order_for", lambda label, base: list(base))
    monkeypatch.setattr(llm_router.time, "sleep", lambda s: None)
    for ds_result in ((None, {"status_code": 503, "model": "m", "error": "down"}), (None, {})):
        calls = []

        def ds(prompt, max_tokens, _r=ds_result):
            calls.append("deepseek")
            return _r

        def groq(prompt, max_tokens):
            calls.append("groq")
            return '{"ok": 3}', {"model": "g"}

        for st in llm_router._STATES.values():
            st.record_success()
        monkeypatch.setattr(llm_router, "_PROVIDERS", [("deepseek", ds), ("groq", groq)])
        assert llm_router.call("p", label="fresh_blog") == {"ok": 3}
        assert calls[0] == "deepseek" and calls[-1] == "groq"


def test_paid_primary_prefers_deepseek_then_xai(monkeypatch):
    from content_generator.core import first_pass
    monkeypatch.setenv("DEEPSEEK_API_KEY", FAKE_KEY)
    monkeypatch.setenv("XAI_API_KEY", "x-unit-test")
    assert first_pass.paid_primary_provider() == "deepseek"
    monkeypatch.delenv("DEEPSEEK_API_KEY")
    assert first_pass.paid_primary_provider() == "xai"


def test_big_prompt_keeps_deepseek_in_front():
    order = ["deepseek", "xai", "groq", "gemini", "nvidia"]
    out = llm_router.route_for_size(order, "x" * 400000, 3000, "fresh_blog")
    assert out[0] == "deepseek" and "groq" not in out


def test_workflows_pass_deepseek_secret_to_every_llm_step():
    import yaml
    for wf, steps in {
        "daily.yml": ("Probe LLM providers", "Run autonomous pipeline"),
        "retry-unposted.yml": ("Retry unposted platforms/types",),
        "publish-recovery.yml": ("Retry due publishing failures",),
        "owner-override-publish.yml": ("Publish the named stored pieces",),
    }.items():
        doc = yaml.safe_load((ROOT / ".github" / "workflows" / wf).read_text())
        by_name = {s.get("name"): s for job in doc["jobs"].values() for s in job["steps"]}
        for step in steps:
            env = by_name[step].get("env") or {}
            assert env.get("DEEPSEEK_API_KEY") == "${{ secrets.DEEPSEEK_API_KEY }}", (wf, step)
