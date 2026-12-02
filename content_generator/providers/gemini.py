"""Gemini API provider."""
import os
import logging
import requests as _http
from content_generator.providers.provider_budget import rate_headers

logger = logging.getLogger(__name__)

_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
# gemini-2.5-flash / gemini-2.5-pro shut down for Studio selection on
# 2026-12-01 and now auto-route (with breaking sampling params) to
# gemini-3.5-flash-lite and gemini-3.8-flash respectively. Call the
# replacements directly. Do not send temperature, top_p, top_k, or
# thinking_budget — those were removed in the Gemini 3.x migration.
# Flash-Lite keeps the largest free-tier allowance; 3.8-flash is the
# fallback if Lite is quota-exhausted or errors.
MODELS: list[str] = list(dict.fromkeys(
    m.strip() for m in os.getenv(
        "GEMINI_MODELS",
        os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite") + ",gemini-3.8-flash",
    ).split(",") if m.strip()
))
# First configured model; tests and the LLM probe read this name.
_MODEL = MODELS[0] if MODELS else "gemini-3.5-flash-lite"


def get_key() -> str:
    return os.environ.get("GEMINI_API_KEY", "").strip()


def call(prompt: str, max_tokens: int) -> tuple[str | None, dict]:
    """Return (text | None, usage_dict). Tries each configured model in order."""
    key = get_key()
    if not key:
        return None, {}

    last: dict = {}
    for model in MODELS:
        url = f"{_BASE}/{model}:generateContent?key={key}"
        try:
            resp = _http.post(
                url,
                headers={"Content-Type": "application/json"},
                json={
                    "contents": [{"parts": [{"text": prompt}]}],
                    # Gemini 3.x migration: temperature / thinking_budget omitted.
                    "generationConfig": {"maxOutputTokens": max_tokens},
                },
                timeout=120,
            )
        except Exception as e:
            logger.error("Gemini request exception: %s", type(e).__name__)
            last = {"status_code": 0, "model": model, "error": type(e).__name__}
            continue

        if resp.status_code != 200:
            logger.warning("Gemini %s model=%s: %s", resp.status_code, model, resp.text[:200])
            last = {"status_code": resp.status_code, "model": model,
                    "error": resp.text, "ratelimit": rate_headers(resp)}
            if resp.status_code in (401, 403):
                return None, last
            continue

        try:
            data = resp.json()
        except ValueError as e:
            logger.warning("Gemini model=%s returned invalid JSON: %s", model, e)
            last = {"status_code": 200, "model": model, "error": "invalid JSON response"}
            continue

        candidates = data.get("candidates", [])
        if not candidates:
            logger.warning("Gemini model=%s returned no candidates", model)
            last = {"status_code": 200, "model": model, "error": "no candidates"}
            continue

        parts = candidates[0].get("content", {}).get("parts", [])
        text = "".join(part.get("text", "") for part in parts if isinstance(part, dict)).strip()

        meta = data.get("usageMetadata", {})
        usage = {
            "prompt_tokens": meta.get("promptTokenCount"),
            "completion_tokens": meta.get("candidatesTokenCount"),
            "model": model,
            "ratelimit": rate_headers(resp),
        }

        if not text:
            logger.warning("Gemini model=%s candidate had no text", model)
            usage.update({"status_code": 200, "error": "empty content"})
            last = usage
            continue

        return text, usage

    return None, last
