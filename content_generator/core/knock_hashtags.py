"""Hashtags that knock chicory or the coffee category.

Ultra Blend is 80% Arabica and 20% chicory, so a hashtag that says no / zero /
free of / without chicory, or that calls coffee a scam or "exposes" it, attacks
chicory or the category. Such hashtags were removed from the hashtag bank and are
stripped from the hashtag lines publishers append; the publish-time posted-text
check (core/publish_truth_gate.live_copy_issues) blocks any that still reach the
text being posted.
"""
from __future__ import annotations

import re

_HASHTAG = re.compile(r"#\w+", re.UNICODE)

_NEG = r"(?:no|zero|without|anti|stop|avoid|against|ban|skip|ditch|drop|nomore|nomoreof)"
_CHICORY_KNOCK = re.compile(
    r"(?:" + _NEG + r"(?:to)?chicory|hiddenchicory|chicory(?:is|are)?(?:a)?(?:free|exposed|scam|alert|filler|bad|lies?|cheat))",
    re.I,
)
_CATEGORY_KNOCK = re.compile(r"(?:coffee|coffees)(?:exposed|scam|lies|lie|fraud|fake)", re.I)


def is_knock_hashtag(tag: str) -> bool:
    body = str(tag or "").strip().lstrip("#").lower()
    if not body or "chicory" not in body and "coffee" not in body:
        return False
    return bool(_CHICORY_KNOCK.search(body) or _CATEGORY_KNOCK.search(body))


def knock_hashtags(text: str) -> list[str]:
    out: list[str] = []
    for tag in _HASHTAG.findall(str(text or "")):
        if is_knock_hashtag(tag) and tag not in out:
            out.append(tag)
    return out


def strip_knock_hashtags(text: str) -> str:
    """Drop knock hashtags only. Other text, spacing and line breaks are kept."""
    src = str(text or "")
    out = _HASHTAG.sub(lambda m: "" if is_knock_hashtag(m.group(0)) else m.group(0), src)
    if out == src:
        return src
    out = re.sub(r"[ \t]{2,}", " ", out)
    out = re.sub(r"[ \t]+\n", "\n", out)
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out.strip()
