"""Groq API provider."""
import os
import re
import time
import logging
import requests as _http
from content_generator.providers.openai_compat import message_text
from content_generator.providers.provider_budget import rate_headers

logger = logging.getLogger(__name__)

_URL = "https://api.groq.com/openai/v1/chat/completions"

# Official models with a self-serve free tier (checked 2026-12-02 against
# https://console.groq.com/docs/models and https://console.groq.com/docs/rate-limits):
# openai/gpt-oss-20b, openai/gpt-oss-120b, qwen/qwen3.8-27b each have
# 30 RPM / 1K RPD / 8K TPM / 200K TPD. Limits are PER MODEL, so a TPD miss
# on 120b must rotate to 20b or qwen instead of failing the whole provider.
# llama-3.1-8b-instant and llama-3.3-70b-versatile shut down for free/developer
# on 2026-08-16 (enterprise only). Never add openai/gpt-oss-safeguard-20b or
# llama-prompt-guard-*: they are classifiers and answer with a verdict, not content.
# 20b first (fast, same caps), then qwen (independent daily bucket), then 120b.
MODELS: list[str] = os.getenv(
    "GROQ_MODELS",
    "openai/gpt-oss-20b,qwen/qwen3.8-27b,openai/gpt-oss-120b",
).split(",")


def get_key() -> str:
    return os.environ.get("GROQ_API_KEY", "").strip()


# Free-tier TPM is 8k. Leave headroom for completion tokens and whatever the
# organisation already used this minute; a single 8k prompt is a 429 if anything
# else ran in the same window (daily run 46693713275: TPM Limit 8000, Used 4774).
_TOKEN_LIMIT = int(os.getenv("GROQ_MAX_PROMPT_TOKENS", "8000"))
_PROMPT_BUDGET = int(os.getenv("GROQ_PROMPT_BUDGET_TOKENS", "5000"))
_TPM_COOLDOWN_S = 60
_DAILY_COOLDOWN_S = 6 * 3600
# Compaction can trim a prompt somewhat; it cannot faithfully squeeze a ~21k
# token rewrite prompt into 5k. Anything larger than this goes to providers with
# a big context (NVIDIA/Gemini) and is never sent to Groq.
_MAX_COMPACT_FROM = int(os.getenv("GROQ_MAX_COMPACT_FROM_TOKENS", "12000"))

# model id -> monotonic deadline; TPD/RPD and TPM/RPM are tracked separately
# so a daily miss on one model does not skip a model that only needs a minute.
_model_skip_until: dict[str, float] = {}


def _estimated_tokens(prompt: str, max_tokens: int) -> int:
    return max(1, len(prompt) // 4) + max(0, int(max_tokens))


_PRIORITY = re.compile(
    r"never|must|only|do not|don't|banned|forbid|fssai|chicory|₹|rs\b|price|%|pure|"
    r"ultra blend|bold|prima|purica|purista|json|return|follow|p3online",
    re.IGNORECASE,
)


def compact_prompt(prompt: str, budget_tokens: int) -> str | None:
    """Fit a long prompt under Groq's TPM limit by chunking it into paragraphs.

    The USER REQUEST tail is always kept whole. From everything before it,
    rule/claim/price paragraphs are kept first, then the rest, in original
    order, until the budget is used. The downstream claim and editorial gates
    still check the output, so nothing is relaxed.
    """
    budget_chars = max(0, int(budget_tokens)) * 4
    text = str(prompt or "")
    marker = "USER REQUEST:"
    head, tail = (text.rsplit(marker, 1) if marker in text else ("", text))
    tail = (marker + tail) if head else tail
    if len(tail) > budget_chars:
        # The request itself is too long: chunk it the same way, keeping its last paragraph.
        paras = [p for p in tail.split("\n\n") if p.strip()]
        if not paras:
            return None
        last = paras[-1]
        rest = _pick(paras[:-1], budget_chars - len(last) - 2)
        out = "\n\n".join(rest + [last])
        return out if len(out) <= budget_chars else None
    paras = [p for p in head.split("\n\n") if p.strip()]
    keep = _pick(paras, budget_chars - len(tail) - 2)
    return "\n\n".join(keep + [tail])


def _pick(paras: list[str], budget: int) -> list[str]:
    order = sorted(range(len(paras)), key=lambda i: (0 if _PRIORITY.search(paras[i]) else 1, i))
    chosen, used = set(), 0
    for i in order:
        size = len(paras[i]) + 2
        if used + size <= budget:
            chosen.add(i)
            used += size
        elif _PRIORITY.search(paras[i]) and budget - used > 200:
            # Split a long rule paragraph into lines and keep what fits.
            lines, part = paras[i].split("\n"), []
            for line in lines:
                if used + len(line) + 1 <= budget and _PRIORITY.search(line):
                    part.append(line)
                    used += len(line) + 1
            if part:
                paras[i] = "\n".join(part)
                chosen.add(i)
    return [paras[i] for i in sorted(chosen)]


def fits(prompt: str, max_tokens: int) -> bool:
    """True when this request can go to Groq under its 8k TPM limit.

    Mirrors call(): compaction first, then the hard limit. The router asks this
    before sending, so an oversized (~21k token) prompt is never sent to Groq
    and never counts as a Groq failure that opens its circuit breaker.
    """
    prompt_budget = min(_TOKEN_LIMIT, _PROMPT_BUDGET)
    estimate = _estimated_tokens(prompt, max_tokens)
    if estimate <= prompt_budget:
        return True
    if estimate > _MAX_COMPACT_FROM:
        return False
    compact = compact_prompt(prompt, prompt_budget - int(max_tokens))
    if compact and _estimated_tokens(compact, max_tokens) <= prompt_budget:
        return True
    return estimate <= _TOKEN_LIMIT


def _retry_after_s(resp) -> float | None:
    try:
        raw = (resp.headers or {}).get("retry-after") or (resp.headers or {}).get("Retry-After")
        if raw is None:
            return None
        return max(1.0, float(str(raw).strip().split()[0]))
    except (TypeError, ValueError, AttributeError):
        return None


def classify_rate_limit(status: int, body: str, resp=None) -> tuple[str, float]:
    """Return (kind, cooldown_seconds). kind is tpd, rpd, tpm, rpm, or other."""
    text = str(body or "")
    wait = _retry_after_s(resp) if resp is not None else None
    if status != 429:
        return "other", 0.0
    if re.search(r"tokens per day|\bTPD\b", text, re.I):
        return "tpd", wait or _DAILY_COOLDOWN_S
    if re.search(r"requests per day|\bRPD\b", text, re.I):
        return "rpd", wait or _DAILY_COOLDOWN_S
    if re.search(r"tokens per minute|\bTPM\b", text, re.I):
        return "tpm", wait or _TPM_COOLDOWN_S
    if re.search(r"requests per minute|\bRPM\b", text, re.I):
        return "rpm", wait or _TPM_COOLDOWN_S
    return "other", wait or _TPM_COOLDOWN_S


def _cool_model(model: str, seconds: float, reason: str) -> None:
    until = time.monotonic() + max(1.0, float(seconds))
    prev = _model_skip_until.get(model, 0.0)
    if until > prev:
        _model_skip_until[model] = until
    logger.warning("Groq %s cooling down for %.0fs (%s)", model, seconds, reason)


def _model_ready(model: str) -> bool:
    return time.monotonic() >= _model_skip_until.get(model, 0.0)


def reset_model_cooldowns() -> None:
    _model_skip_until.clear()


def call(prompt: str, max_tokens: int) -> tuple[str | None, dict]:
    """
    Tries each model in MODELS in order, skipping models in a TPM/TPD cooldown.
    Returns (text | None, usage_dict) for the first successful response.
    A model-specific failure falls through to the next configured model;
    authentication failures stop immediately because the same key is shared.
    """
    key = get_key()
    if not key:
        return None, {}

    prompt_budget = min(_TOKEN_LIMIT, _PROMPT_BUDGET)
    estimate = _estimated_tokens(prompt, max_tokens)
    if estimate > _MAX_COMPACT_FROM:
        logger.warning("Groq skipped — request is about %d tokens, too large to compact under %d",
                       estimate, _TOKEN_LIMIT)
        return None, {"status_code": 413, "model": "",
                      "error": f"skipped: ~{estimate} tokens exceeds {_TOKEN_LIMIT}"}
    if estimate > prompt_budget:
        compact = compact_prompt(prompt, prompt_budget - int(max_tokens))
        if compact and _estimated_tokens(compact, max_tokens) <= prompt_budget:
            logger.info("Groq prompt chunked from ~%d to ~%d tokens", estimate,
                        _estimated_tokens(compact, max_tokens))
            prompt, estimate = compact, _estimated_tokens(compact, max_tokens)
    if estimate > _TOKEN_LIMIT:
        logger.warning(
            "Groq skipped — request is about %d tokens, over the %d token limit",
            estimate, _TOKEN_LIMIT,
        )
        return None, {
            "status_code": 413,
            "model": "",
            "error": f"skipped: ~{estimate} tokens exceeds {_TOKEN_LIMIT}",
        }

    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    last_failure: dict = {}
    soft_failure: dict = {}  # prefer a retryable TPM miss over a daily TPD miss
    tried = 0

    for model in (m.strip() for m in MODELS if m.strip()):
        if not _model_ready(model):
            remain = _model_skip_until[model] - time.monotonic()
            logger.info("Groq %s skipped — cooling down for %.0fs more", model, remain)
            last_failure = {
                "status_code": 429,
                "model": model,
                "error": f"cooling down for {remain:.0f}s",
            }
            continue
        tried += 1
        try:
            payload = {
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.92,
                "max_tokens": max_tokens,
            }
            # gpt-oss spends the completion on a hidden trace and returns
            # HTTP 200 with an empty content field (run 42175027407). Low
            # effort leaves the answer in content; message_text still reads
            # a JSON object that lands in reasoning.
            if "gpt-oss" in model:
                payload["reasoning_effort"] = "low"
            resp = _http.post(
                _URL,
                headers=headers,
                json=payload,
                timeout=120,
            )
        except Exception as e:
            logger.error("Groq %s request exception: %s", model, e)
            last_failure = {"status_code": 0, "model": model, "error": type(e).__name__}
            continue

        if resp.status_code == 200:
            try:
                body = resp.json()
                msg = body["choices"][0].get("message") or {}
                # gpt-oss often leaves content empty and puts the JSON in reasoning.
                # A 200 with nothing in either field is not an answer.
                text = message_text(msg) if isinstance(msg, dict) else str(msg or "")
            except (KeyError, IndexError, TypeError, ValueError) as e:
                logger.warning("Groq %s returned malformed success payload: %s", model, e)
                last_failure = {"status_code": 200, "model": model,
                                "error": f"malformed success payload: {e}"}
                continue
            if not str(text or "").strip():
                logger.warning("Groq %s HTTP 200 with 0 chars — provider failure, trying next model", model)
                last_failure = {"status_code": 200, "model": model, "error": "empty content"}
                continue
            u = body.get("usage", {})
            return text, {
                "prompt_tokens": u.get("prompt_tokens"),
                "completion_tokens": u.get("completion_tokens"),
                "model": model,
                "ratelimit": rate_headers(resp),
            }

        err_text = resp.text
        last_failure = {"status_code": resp.status_code, "model": model,
                        "error": err_text, "ratelimit": rate_headers(resp)}
        logger.warning("Groq %s %s: %s", model, resp.status_code, err_text[:200])
        if resp.status_code in (401, 403):
            return None, last_failure
        if resp.status_code == 429:
            kind, cooldown = classify_rate_limit(429, err_text, resp)
            _cool_model(model, cooldown, f"{kind} 429")
            if kind in ("tpm", "rpm"):
                soft_failure = last_failure
            # Try the next model immediately; do not fail the whole Groq provider.
            continue
        # Other 4xx/5xx can be model-specific; give the next configured model a chance.
        continue

    if tried == 0 and last_failure:
        # Every model is in cooldown; surface 429 so the router can fall through
        # to Gemini/SambaNova/OpenRouter instead of hanging.
        last_failure.setdefault("status_code", 429)
    return None, soft_failure or last_failure
