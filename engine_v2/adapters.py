"""Platform-native adapters as pure, deterministic transforms.

No network, no credentials, no publishing. Each adapter takes the day's one
core idea and returns platform-shaped text within that platform's limits.
"""
from __future__ import annotations

PLATFORMS = ("instagram", "facebook", "threads", "youtube_shorts", "linkedin")

_LIMITS = {"threads": 500, "youtube_shorts_title": 100}

# Exactly one owner-approved CTA per caption (restored 2026-12-25). It is
# appended regardless of the learning variant, which stays empty until a
# platform clears 30 eligible samples -- that empty variant is why the
# 24-25 Dec captions carried no CTA. Wording is truthful only: it invites a
# link comment from cafes/retailers or links the real shop; it promises
# no income, discount, or automated reply.
SHOP_URL = "https://www.p3online.in/"
PLATFORM_CTAS: dict[str, str] = {
    "instagram": "Cafes and retailers: comment LINK for Purity Beans jar details.",
    "facebook": ("Shop Purity Beans jars: " + SHOP_URL +
                 "?utm_source=facebook&utm_medium=organic_social&utm_campaign=daily_content"),
    "threads": ("Shop Purity Beans jars: " + SHOP_URL +
                "?utm_source=threads&utm_medium=organic_social&utm_campaign=daily_content"),
    "linkedin": "Cafes, retailers and distributors: comment LINK for Purity Beans jar details.",
    "youtube_shorts": ("Shop Purity Beans jars: " + SHOP_URL +
                       "?utm_source=youtube&utm_medium=organic_social&utm_campaign=daily_content"),
}
# These learned closers are themselves calls to action; the single CTA above
# supersedes them so a caption never carries two CTAs. Question/choice
# closers are engagement prompts, not CTAs, and are kept.
_CTA_VARIANTS = {"save_ratio", "b2b_dm"}

NATIVE_CLOSERS: dict[str, dict[str, str]] = {
    "instagram": {
        "save_ratio": "Save this label check before ordering on p3online.in.",
        "choice_debate": "Bold (agglomerated coffee, ingredient Robusta) or Purica (freeze-dried Arabica) first?",
        "question": "What do you read first on a coffee jar label?",
        "b2b_dm": "Retailers and distributors: DM for Purity Beans jar details.",
    },
    "facebook": {
        "save_ratio": "Save this label check before your next jar on p3online.in.",
        "choice_debate": "Which fits your shelf better: Ultra Blend 80/20 or Bold agglomerated coffee?",
        "question": "Do you prefer pure Robusta body or freeze-dried Arabica smoothness?",
        "b2b_dm": "Retailers and distributors: DM to discuss Purity Beans jars.",
    },
    "threads": {
        "save_ratio": "Check the label on p3online.in before you buy.",
        "choice_debate": "Bold agglomerated coffee or Purica freeze-dried Arabica?",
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
        "choice_debate": "Comment whether you pick Bold agglomerated coffee or Purica Arabica.",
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
    if platform not in PLATFORM_CTAS:
        raise ValueError(f"unknown platform: {platform}")  # pragma: no cover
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
    if platform == "instagram":
        return f"{hook}\n\n{body_full}"
    if platform == "facebook":
        return f"{hook}\n\n{body_full}"
    if platform == "threads":
        # Reserve room so clipping can never cut the CTA off the caption.
        joined = " ".join(body_full.replace(cta, "").split())
        head = _clip(f"{hook} {joined}".strip(),
                     _LIMITS["threads"] - len(cta) - 1)
        return f"{head} {cta}"
    if platform == "linkedin":
        return f"{hook}\n\n{body_full}"
    if platform == "youtube_shorts":
        title = _clip(hook, _LIMITS["youtube_shorts_title"])
        return f"{title}\n\n{body_full}"
    raise ValueError(f"unknown platform: {platform}")  # pragma: no cover
