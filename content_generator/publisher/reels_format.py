"""Instagram Reels copy contract: short hook, one CTA, 3-5 hashtags, no banned wording."""
from __future__ import annotations

import re

from content_generator.core.utm import default_campaign, site_link, tag_store_links

IG_HANDLE = re.compile(
    r"(?:follow\s+)?@purepantryprovisions|https?://(?:www\.)?instagram\.com/\S*",
    re.I,
)
HASHTAG = re.compile(r"#\w+")
# "Purity Beans" is the brand name and is allowed; any other bean/beans wording is not.
BEAN_WORD = re.compile(r"(?<![Pp]urity )\bbeans?\b", re.I)
REPEATED_HOOK = re.compile(r"i read the label so you don['’]?t have to", re.I)
# Unverified rupee ranges or per-cup figures. The only verified per-cup fact
# (Ultra Blend 100g, ₹309, ≥66 cups, ~₹5/cup) is left in place when named.
PRICE_RANGE = re.compile(r"₹\s*\d+\s*[–-]\s*₹?\s*\d+")
UNVERIFIED_PER_CUP = re.compile(
    r"(?:₹\s*)?(?:8\s*[–-]\s*12|\d+\s*[–-]\s*\d+)\s*(?:per|/)\s*cup",
    re.I,
)
HEDGED_HOOK = (
    "did you know",
    "what if i told you",
    "most people don't know",
    "in this reel",
    "watch till the end",
)
DEFAULT_CTA = "Save this for your next brew."
DEFAULT_TAGS = ("#PurityBeans", "#InstantCoffee", "#CoffeeLabel")


def shop_url(date: str | None = None) -> str:
    campaign = default_campaign("instagram", date=date)
    return site_link("instagram", medium="reel", campaign=campaign)


def hook_is_repeated(hook: str) -> bool:
    return bool(REPEATED_HOOK.search(str(hook or "")))


def hook_is_weak(hook: str) -> bool:
    text = " ".join(str(hook or "").split())
    if not text or hook_is_repeated(text):
        return True
    words = text.split()
    if len(words) > 12 or len(text) < 8:
        return True
    lowered = text.lower().strip()
    return any(lowered.startswith(h) for h in HEDGED_HOOK)


def _strip_bean_wording(text: str) -> str:
    return BEAN_WORD.sub("coffee", text)


def _strip_prices(text: str) -> str:
    # Keep the one verified Ultra Blend per-cup sentence; drop ranges and other per-cup claims.
    kept = []
    for raw in re.split(r"(?<=[.!?])\s+", text):
        low = raw.lower()
        if PRICE_RANGE.search(raw) or (UNVERIFIED_PER_CUP.search(raw) and "ultra blend" not in low):
            continue
        if re.search(r"₹\s*\d+", raw) and "ultra blend" not in low and "₹309" not in raw.replace(" ", ""):
            continue
        kept.append(raw)
    return " ".join(kept).strip()


def sanitize_hook(hook: str, fallback: str = "") -> str:
    text = " ".join(str(hook or "").split())
    text = IG_HANDLE.sub("", text)
    text = _strip_bean_wording(text)
    text = re.sub(r"\s+", " ", text).strip(" .,-")
    if hook_is_weak(text):
        alt = " ".join(str(fallback or "").split())
        alt = _strip_bean_wording(IG_HANDLE.sub("", alt))
        if alt and not hook_is_weak(alt):
            text = alt
        else:
            text = "Read the ingredient line on your jar."
    words = text.split()
    if len(words) > 12:
        text = " ".join(words[:12])
    return text.strip(" .,-")


def sanitize_cta(cta: str) -> str:
    raw = str(cta or "")
    had_ig = bool(IG_HANDLE.search(raw))
    text = IG_HANDLE.sub("", raw)
    text = _strip_bean_wording(text)
    text = re.sub(r"\s+", " ", text).strip(" .,-")
    if had_ig or not text or hook_is_repeated(text):
        return DEFAULT_CTA
    return text


def _cap_hashtags(tags: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for tag in tags:
        low = tag.lower()
        if low in seen:
            continue
        seen.add(low)
        out.append(tag)
        if len(out) >= 5:
            break
    if not any(t.lower() == "#puritybeans" for t in out):
        if len(out) >= 5:
            out[-1] = "#PurityBeans"
        else:
            out.insert(0, "#PurityBeans")
    # at least 3 tags when we have room
    for extra in DEFAULT_TAGS:
        if len(out) >= 3:
            break
        if extra.lower() not in {t.lower() for t in out}:
            out.append(extra)
    return out[:5]


def sanitize_caption(caption: str, *, hook: str = "", cta: str = "", date: str | None = None) -> str:
    text = str(caption or "").strip()
    text = IG_HANDLE.sub("", text)
    text = _strip_bean_wording(text)
    text = _strip_prices(text)
    text = tag_store_links(
        text,
        "instagram",
        medium="reel",
        campaign=default_campaign("instagram", date=date),
    )
    tags = HASHTAG.findall(text)
    body = HASHTAG.sub("", text).strip()
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    if hook_is_repeated(body.split("\n", 1)[0] if body else ""):
        clean_hook = sanitize_hook(hook, fallback="")
        rest = body.split("\n", 1)[1] if "\n" in body else ""
        body = f"{clean_hook}\n\n{rest}".strip()
    if "purity beans" not in body.lower():
        body = (body + "\n\nPurity Beans.").strip()
    spoken = sanitize_cta(cta)
    if spoken and spoken.lower() not in body.lower():
        body = f"{body}\n\n{spoken}".strip()
    url = shop_url(date=date)
    if "p3online.in" not in body.lower():
        body = f"{body}\n{url}".strip()
    kept = _cap_hashtags(tags)
    return (body + "\n\n" + " ".join(kept)).strip()


def sanitize_reel(piece: dict, date: str | None = None) -> dict:
    """Return a copy of the reel piece with format rules enforced. Gates are untouched."""
    out = dict(piece or {})
    hook = str(out.get("hook") or out.get("hook_text") or out.get("chosen_hook") or "")
    overlay = str(out.get("hook_text_overlay") or "")
    out["hook"] = sanitize_hook(hook, fallback=overlay)
    if "hook_text" in out:
        out["hook_text"] = out["hook"]
    if "chosen_hook" in out:
        out["chosen_hook"] = out["hook"]
    out["cta"] = sanitize_cta(str(out.get("cta") or ""))
    caption = str(out.get("caption") or hook)
    out["caption"] = sanitize_caption(caption, hook=out["hook"], cta=out["cta"], date=date)
    tags = out.get("hashtags")
    if isinstance(tags, list):
        out["hashtags"] = _cap_hashtags([str(t) if str(t).startswith("#") else f"#{t}" for t in tags])
    elif isinstance(tags, str) and tags.strip():
        out["hashtags"] = _cap_hashtags(HASHTAG.findall(tags) or [f"#{t}" for t in tags.split() if t])
    return out
