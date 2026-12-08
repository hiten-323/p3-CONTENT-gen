"""DeepSeek API provider (OpenAI-compatible, api.deepseek.com): main text writer.

Key from DEEPSEEK_API_KEY (never logged). No key -> (None, {}) and the router
skips it. Timeouts and transient errors are reported with a retryable status
(504 timeout, 503 connection) so the router's backoff retries them before the
fallback chain takes over.
"""
import os
import logging
import requests as _http
from requests import exceptions as _rx

logger = logging.getLogger(__name__)

_URL = "https://api.deepseek.com/chat/completions"

MODELS: list[str] = os.getenv(
    "DEEPSEEK_MODELS",
    "deepseek-flash,deepseek-chat",
).split(",")

# (connect, read) seconds. Env override: DEEPSEEK_TIMEOUT_S = read timeout.
def _timeout() -> tuple[float, float]:
    try:
        read = float(os.getenv("DEEPSEEK_TIMEOUT_S", "90"))
    except ValueError:
        read = 90.0
    return (10.0, max(5.0, read))


def _thinking_off() -> bool:
    """Writer calls want fast JSON, not chain-of-thought (DEEPSEEK_THINKING=on re-enables)."""
    return os.getenv("DEEPSEEK_THINKING", "off").strip().lower() not in ("1", "true", "on", "yes")


def get_key() -> str:
    return os.environ.get("DEEPSEEK_API_KEY", "").strip()


def call(prompt: str, max_tokens: int) -> tuple[str | None, dict]:
    key = get_key()
    if not key:
        return None, {}

    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    last_failure: dict = {}

    for model in (m.strip() for m in MODELS if m.strip()):
        try:
            payload = {
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.92,
                "max_tokens": max_tokens,
            }
            if _thinking_off():
                payload["thinking"] = {"type": "disabled"}
            resp = _http.post(_URL, headers=headers, json=payload, timeout=_timeout())
        except Exception as e:
            if isinstance(e, _rx.Timeout):
                status = 504
            elif isinstance(e, _rx.ConnectionError):
                status = 503
            else:
                status = 0
            logger.warning("DeepSeek %s request failed (%s): %s", model, type(e).__name__, str(e)[:200])
            last_failure = {"status_code": status, "model": model, "error": f"{type(e).__name__}: {str(e)[:200]}"}
            continue

        if resp.status_code == 200:
            try:
                body = resp.json()
                text = body["choices"][0]["message"]["content"]
            except (KeyError, IndexError, TypeError, ValueError) as e:
                logger.warning("DeepSeek %s returned malformed success payload: %s", model, e)
                last_failure = {"status_code": 200, "model": model,
                                "error": f"malformed success payload: {e}"}
                continue
            u = body.get("usage", {})
            return text, {
                "prompt_tokens": u.get("prompt_tokens"),
                "completion_tokens": u.get("completion_tokens"),
                "model": model,
            }

        last_failure = {"status_code": resp.status_code, "model": model,
                        "error": resp.text}
        if resp.status_code == 402:
            # Insufficient balance — treat same as quota exhaustion, skip provider.
            logger.warning("DeepSeek %s: 402 Insufficient Balance — skipping provider", model)
            last_failure["status_code"] = 429
            continue
        logger.warning("DeepSeek %s %s: %s", model, resp.status_code, resp.text[:200])
        if resp.status_code in (401, 403):
            return None, last_failure
        # Model/client/server errors may affect only this model; continue.
        continue

    return None, last_failure
