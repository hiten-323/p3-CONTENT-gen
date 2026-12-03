"""SambaNova Cloud — OpenAI-compatible free-tier provider.

https://api.sambanova.ai/v1  (chat/completions). Enabled only when
SAMBANOVA_API_KEY is set. Model IDs from the SambaNova catalog as of
this change: DeepSeek-V3.1, Meta-Llama-3.3-70B-Instruct, gpt-oss-120b.
"""
import os
import requests as _http

from content_generator.providers.openai_compat import chat, models_from_env

_URL = "https://api.sambanova.ai/v1/chat/completions"
MODELS: list[str] = models_from_env(
    "SAMBANOVA_MODELS",
    "DeepSeek-V3.1,Meta-Llama-3.3-70B-Instruct,gpt-oss-120b",
)


def get_key() -> str:
    return os.environ.get("SAMBANOVA_API_KEY", "").strip()


def call(prompt: str, max_tokens: int) -> tuple[str | None, dict]:
    return chat("sambanova", _URL, get_key(), MODELS, prompt, max_tokens)
