"""Platform-native adapters as pure, deterministic transforms.

No network, no credentials, no publishing. Each adapter takes the day's one
core idea and returns platform-shaped text within that platform's limits.
Packaging wording is mixed-format safe (2026-12-27): tins for Ultra Blend,
Prima and Purica; glass jars for Bold and Purista; generic copy says pack.
"""
from __future__ import annotations

PLATFORMS = ("instagram", "facebook", "threads", "youtube_shorts", "linkedin")

_LIMITS = {"threads": 500, "youtube_shorts_title": 100}

SHOP_URL = "https://www.p3online.in/"
PLATFORM_CTAS: dict[str, str] = {
    "instagram": "Cafes and retailers: comment LINK for Purity Beans pack details.",
    "facebook": ("Shop Purity Beans coffee: " + SHOP_URL +
                 "?utm_source=facebook&utm_medium=organic_social&utm_campaign=daily_content"),
    "threads": ("Shop Purity Beans coffee: " + SHOP_URL +
                "?utm_source=threads&utm_medium=organic_social&utm_campaign=daily_content"),
    "linkedin": "Cafes, retailers and distributors: comment LINK for Purity Beans pack details.",
    "youtube_shorts": ("Shop Purity Beans coffee: " + SHOP_URL +
                       "?utm_source=youtube&utm_medium=organic_social&utm_campaign=daily_content"),
}
_CTA_VARIANTS = {"save_ratio", "b2b_dm"}

NATIVE_CLOSERS: dict[str, dict[str, str]] = {
    "instagram": {
        "save_ratio": "Save this label check before ordering on p3online.in.",
        "choice_debate": "Bold (agglomerated coffee, ingredient Robusta) or Purica (freeze-dried Arabica) first?",
        "question": "What do you read first on a coffee pack label?",
        "b2b_dm": "Retailers and distributors: DM for Purity Beans pack details.",
    },
    "facebook": {
        "save_ratio": "Save this label check before your next pack on p3online.in.",
        "choice_debate": "Which fits your shelf better: Ultra Blend 80/20 or Bold agglomerated coffee?",
        "question": "Do you prefer pure Robusta body or freeze-dried Arabica smoothness?",
        "b2b_dm": "Retailers and distributors: DM to discuss Purity Beans packs.",
    },
    "threads": {
        "save_ratio": "Check the label on p3online.in before you buy.",
        "choice_debate": "Bold agglomerated coffee or Purica freeze-dried Arabica?",
        "question": "Do you read the coffee type before the brand name?",
        "b2b_dm": "Retailers and distributors: DM for Purity Beans pack details.",
    },
    "linkedin": {
        "save_ratio": "Clear front-of-pack facts on p3online.in reduce buyer guesswork.",
        "choice_debate": "Which earns more repeat orders: clear ratios or vague blend claims?",
        "question": "Which label detail matters most for your pantry or store buyers?",
        "b2b_dm": "Distributor and retailer enquiries for Purity Beans packs are open by DM.",
    },
    "youtube_shorts": {
        "save_ratio": "Save this label check and compare all five packs on p3online.in.",
        "choice_debate": "Comment whether you pick Bold agglomerated coffee or Purica Arabica.",
        "question": "Comment what you check first on an instant coffee pack.",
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
    if platform not in PLATFORM_CTAS:
        raise ValueError(f"unknown platform: {platform}")
    closer = (NATIVE_CLOSERS.get(platform) or {}).get(variant, "") if variant else ""
    if variant in _CTA_VARIANTS:
        closer = ""
    cta = PLATFORM_CTAS[platform]
    parts = [body]
    if closer and closer not in body:
        parts.append(closer)
    if cta not in body and "comment LINK" not in body and "utm_campaign=daily_content" not in body:
        parts.append(cta)
    body_full = "\n\n".join(parts)
    if platform in ("instagram", "facebook", "linkedin"):
        return f"{hook}\n\n{body_full}"
    if platform == "threads":
        joined = " ".join(body_full.replace(cta, "").split())
        head = _clip(f"{hook} {joined}".strip(),
                     _LIMITS["threads"] - len(cta) - 1)
        return f"{head} {cta}"
    if platform == "youtube_shorts":
        title = _clip(hook, _LIMITS["youtube_shorts_title"])
        return f"{title}\n\n{body_full}"
    raise ValueError(f"unknown platform: {platform}")
