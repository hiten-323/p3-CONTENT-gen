"""Threads copy contract: short confident hook, 0-1 hashtags, one dated UTM link."""
from __future__ import annotations

import re

from content_generator.core.utm import default_campaign, site_link, tag_store_links

HASHTAG = re.compile(r"#\w+")
HEDGED = (
    "might be", "maybe", "i think", "not sure", "unpopular opinion:",
    "most brands", "other brands", "big coffee", "what if i told you",
    "did you know", "am i the only one",
)
KNOCKING = re.compile(
    r"\b(?:other brands?|big coffee|competitors?|cheap (?:brands?|jars?)|they hide|secretly cut)\b",
    re.I,
)
BEAN_WORD = re.compile(r"(?<![Pp]urity )\bbeans?\b", re.I)
IG_HANDLE = re.compile(r"@purepantryprovisions", re.I)
CHAR_LIMIT = 480


def shop_url(date: str | None = None) -> str:
    return site_link("threads", medium="post", campaign=default_campaign("threads", date=date))


def hook_from_text(text: str) -> str:
    first = str(text or "").strip().split("\n", 1)[0].strip()
    first = HASHTAG.sub("", first).strip(" -–—")
    # One line, one sentence: a run-on first line keeps only its first sentence.
    parts = re.split(r"(?<=[.!?])\s+", first, maxsplit=1)
    return parts[0].strip()[:120]


def hook_is_weak(hook: str) -> bool:
    text = " ".join(str(hook or "").split())
    if len(text) < 8:
        return True
    low = text.lower()
    if any(p in low for p in HEDGED) or KNOCKING.search(text):
        return True
    return False


def _one_hashtag(text: str) -> tuple[str, str]:
    tags = HASHTAG.findall(text)
    body = HASHTAG.sub("", text)
    body = re.sub(r"[^\S\n]{2,}", " ", body)
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    keep = ""
    for tag in tags:
        if tag.lower() == "#puritybeans":
            keep = "#PurityBeans"
            break
    if not keep and tags:
        keep = tags[0]
    return body, keep


def sanitize_text(text: str, *, date: str | None = None, hook: str = "") -> str:
    raw = str(text or "").strip()
    raw = IG_HANDLE.sub("Purity Beans", raw)
    raw = BEAN_WORD.sub("coffee", raw)
    raw = KNOCKING.sub("some jars", raw)
    raw = tag_store_links(
        raw, "threads", medium="post",
        campaign=default_campaign("threads", date=date),
    )
    body, tag = _one_hashtag(raw)
    # Confident hook on the first line.
    first, _, rest = body.partition("\n")
    first = first.strip()
    if hook_is_weak(first):
        alt = hook_from_text(hook) if hook else ""
        if alt and not hook_is_weak(alt):
            first = alt
        elif hook_is_weak(first):
            first = first or "Read the ingredient line on your jar."
            # drop a leading hedge if present
            low = first.lower()
            for p in HEDGED:
                if low.startswith(p):
                    first = first[len(p):].lstrip(" :,.-")
                    break
            if hook_is_weak(first):
                first = "Read the ingredient line on your jar."
    body = f"{first}\n\n{rest.strip()}".strip() if rest.strip() else first
    url = shop_url(date=date)
    if "p3online.in" not in body.lower():
        body = f"{body}\n\n{url}"
    if "purity beans" not in body.lower():
        body = body + "\n\nPurity Beans."
    if tag:
        body = f"{body} {tag}"
    return body.strip()[:CHAR_LIMIT]


def sanitize_threads(piece: dict, date: str | None = None) -> dict:
    out = dict(piece or {})
    text = str(out.get("text") or out.get("body") or out.get("content") or "")
    hook = str(out.get("hook") or "")
    out["text"] = sanitize_text(text, date=date, hook=hook)
    # Keep a non-weak hook already on the piece; only fill from text when the hook is empty or weak.
    if hook_is_weak(hook):
        out["hook"] = hook_from_text(out["text"]) or hook or ""
    else:
        out["hook"] = hook
    if "body" in out:
        out["body"] = out["text"]
    return out
