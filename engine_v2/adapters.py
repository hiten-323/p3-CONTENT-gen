"""Platform-native adapters as pure, deterministic transforms.

No network, no credentials, no publishing. Each adapter takes the day's one
core idea and returns platform-shaped text within that platform's limits.
"""
from __future__ import annotations

PLATFORMS = ("instagram", "facebook", "threads", "youtube_shorts", "linkedin")

_LIMITS = {"threads": 500, "youtube_shorts_title": 100}

NATIVE_CLOSERS: dict[str, dict[str, str]] = {
    "instagram": {
        "save_ratio": "Save this label check before ordering on p3online.in.",
        "choice_debate": "Bold (Robusta) or Purica (freeze-dried Arabica) first?",
        "question": "What do you read first on a coffee jar label?",
        "b2b_dm": "Retailers and distributors: DM for Purity Beans jar details.",
    },
    "facebook": {
        "save_ratio": "Save this label check before your next jar on p3online.in.",
        "choice_debate": "Which fits your shelf better: Ultra Blend 80/20 or Bold Robusta?",
        "question": "Do you prefer pure Robusta body or freeze-dried Arabica smoothness?",
        "b2b_dm": "Retailers and distributors: DM to discuss Purity Beans jars.",
    },
    "threads": {
        "save_ratio": "Check the label on p3online.in before you buy.",
        "choice_debate": "Bold Robusta or Purica freeze-dried Arabica?",
        "question": "Do you read the coffee type before the brand name?",
        "b2b_dm": "Retailers and distributors: DM for Purity Beans jar details.",
    },
    "linkedin": {
        "save_ratio": "Clear front-of-pack facts on p3online.in reduce buyer guesswork.",
        "choice_debate": "Which earns more repeat orders: clear ratios or vague blend claims?",
        "question": "Which label detail matters most for your pantry or store buyers?",
        "b2b_dm": "Distributor and retailer enquiries for Purity Beans jars are open by DM.",
    },
    "youtube_shorts": {
        "save_ratio": "Save this label check and compare all five jars on p3online.in.",
        "choice_debate": "Comment whether you pick Bold Robusta or Purica Arabica.",
        "question": "Comment what you check first on an instant coffee jar.",
        "b2b_dm": "Retailers and distributors can reach Purity Beans directly by DM.",
    },
}


def _clip(text: str, limit: int) -> str:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    return text[: limit - 1].rsplit(" ", 1)[0] + "…"


def adapt(platform: str, hook: str, body: str, *, variant: str = "") -> str:
    hook, body = hook.strip(), body.strip()
    closer = (NATIVE_CLOSERS.get(platform) or {}).get(variant, "") if variant else ""
    body_full = f"{body}\n\n{closer}" if (closer and closer not in body) else body
    if platform == "instagram":
        return f"{hook}\n\n{body_full}"
    if platform == "facebook":
        return f"{hook}\n\n{body_full}"
    if platform == "threads":
        joined = f"{hook} {body} {closer}".strip() if (closer and closer not in body) else f"{hook} {body}"
        return _clip(joined, _LIMITS["threads"])
    if platform == "linkedin":
        return f"{hook}\n\n{body_full}"
    if platform == "youtube_shorts":
        title = _clip(hook, _LIMITS["youtube_shorts_title"])
        return f"{title}\n\n{body_full}"
    raise ValueError(f"unknown platform: {platform}")
