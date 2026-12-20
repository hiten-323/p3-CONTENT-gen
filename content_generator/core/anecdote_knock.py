"""Unverifiable anecdotes and competitor knocks (nightly review 13 Dec 2026).

Why the 9 Dec guards (#225) missed the 13 Dec posts: the anecdote patterns in
product_truth._NEVER_CLAIMS only knew the exact 4 Dec / 9 Dec phrasings
("co-packer told/said...", "co-packer who refused", "walked away from a
co-packer", "veteran retail buyer in Mumbai ... told"). The 13 Dec copy used
new phrasings the regexes never covered:
  * Facebook: "My dadi turned the Purity Beans Purista jar around ..." and
    "why every other jar hides what is actually inside".
  * LinkedIn: "We scrapped five thousand jars forty-eight hours before dispatch"
    and "our co-packer suggested ...".
  * growth_reel_fb: "Most instant coffee powders ... are bulked up with fillers".
  * IG feed hook: "It's the roasted chicory root listed first on your jar".
The publish-time gate did call product_truth_findings, but those findings were
empty, so the posts went live. This module adds the missing phrasings and is
called from product_truth.product_truth_findings (every generation / editorial
check) and again, directly, from publish_truth_gate.check on the exact posted
text and the saved posted_snapshot piece.

Honest product facts stay allowed: Ultra Blend's own "80% Arabica, 20% chicory"
and "Coffee + chicory blend", and "zero fillers" on a pure jar.
"""
from __future__ import annotations

import re

_NUM_WORDS = (r"one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|"
              r"forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|hundreds|thousands|dozen|"
              r"several|dozens")
_FAMILY = (r"dadi|daadi|nani|naani|nana|dada|grandmother|grandma|granny|grandfather|grandpa|mother|mom|mum|"
           r"mummy|father|dad|papa|amma|appa|aunt|aunty|uncle|parents|in-laws|"
           # 14 Dec 2026: "When my cousin picked up our Purity Beans Purica jar ..." went live.
           r"cousins?|sisters?|brothers?|siblings?|wife|husband|friends?|neighbou?rs?|colleagues?|"
           r"roommates?|flatmates?|boss|didi|bhaiya|bhai|guests?")

ANECDOTE_PATTERNS: tuple[tuple[re.Pattern, str], ...] = (
    (re.compile(r"\b(?:my|our)\s+(?:own\s+|dear\s+|late\s+)?(?:" + _FAMILY + r")\b", re.I),
     "unverifiable family anecdote (my dadi / nani / mother / grandmother ...); use only facts the founder has confirmed"),
    (re.compile(r"\b(?:we|i)\s+(?:had\s+to\s+)?(?:scrapped|scrap|recalled|recall|destroyed|destroy|dumped|dump|"
                r"discarded|discard|pulled|threw\s+away|rejected)\s+(?:(?:about|around|over|nearly|almost|some)\s+)?"
                r"(?:\d[\d,]*|(?:" + _NUM_WORDS + r")(?:[\s-]+(?:" + _NUM_WORDS + r"))*)\s+"
                r"(?:printed\s+|finished\s+|labelled\s+|labeled\s+)?(?:jars?|labels?|units?|packs?|tins?)\b", re.I),
     "unverifiable production anecdote (we scrapped / recalled N jars); use only facts the founder has confirmed"),
    (re.compile(r"\b(?:co[\s-]?packers?|distributors?|suppliers?|printers?|retailers?)\s+"
                r"(?:suggested|recommended|proposed|advised|pushed|wanted|insisted|told|said|asked)\b", re.I),
     "unverifiable co-packer / distributor anecdote; use only facts the founder has confirmed"),
    (re.compile(r"\b(?:veteran|senior|seasoned|experienced)?\s*(?:[A-Z]?[a-z]+\s+){0,2}"
                r"(?:retail\s+|wholesale\s+)?distributors?\s+(?:picked\s+up|turned|told|said|asked|looked)\b"),
     "unverifiable distributor anecdote; use only facts the founder has confirmed"),
)

# 14 Dec 2026: "industry veterans told us customers don't care about details." (LinkedIn)
# and "When my cousin picked up our Purity Beans Purica jar ..." (Facebook) passed the gate.
# A third-party quote about us needs a subject in front of the verb, so imperative
# CTAs ("Tell us in the comments", "Ask us anything", "Comment below and tell us")
# never match: they use "tell"/"ask", and nothing but a clause start precedes them.
_QUOTE_VERB = r"(?:told|said\s+to|asked|warned|assured)"
_SCENE_VERB = r"(?:picked\s+up|asked|tried|read|opened|tasted)"
_CONJ = r"(?:and|but|so|or|then|please|also|now|just)"
# 18 Dec 2026: a generated reel invented a first-person shopping story
# ("I paid ₹559 for a 'Pure Arabica' jar"). Brand copy must not impersonate
# a customer or claim an undocumented purchase / inspection experience.
ANECDOTE_PATTERNS_1218: tuple[tuple[re.Pattern, str], ...] = (
    (re.compile(r"\bI\s+(?:paid|spent)\s+(?:₹|Rs\.?|INR)?\s*[\d,]+(?:\.\d+)?\s+for\s+(?:a|an|the|this|that)\s+[^.!?\n]{0,80}\b(?:jar|tin|pack|coffee)\b"
                r"|\bI\s+(?:bought|purchased|picked up)\s+(?:a|an|the|this|that|another)\s+[^.!?\n]{0,80}\b(?:jar|tin|pack|coffee)\b"
                r"|\bI\s+(?:turned|flipped)\s+(?:the|this|that|my|our)\s+(?:jar|label|tin|pack)\s+over\b", re.I),
     "unverifiable first-person purchase anecdote; use only documented customer/founder experiences"),
)

ANECDOTE_PATTERNS_1214: tuple[tuple[re.Pattern, str], ...] = (
    (re.compile(r"\b(?:\w+\s+){0,2}(?!" + _CONJ + r"\s)" + r"\w+\s+" + _QUOTE_VERB + r"\s+(?:us|me)\b", re.I),

     "unverifiable third-party anecdote (someone told / asked us ...); use only facts the founder has confirmed"),
    (re.compile(r"\bwhen\s+(?:my|our)\s+(?:\w+\s+){0,2}?\w+\s+" + _SCENE_VERB + r"\b", re.I),
     "unverifiable first-person scene anecdote (when my cousin picked up ...); use only facts the founder has confirmed"),
)

_OTHERS = (r"other|others|most|many|ordinary|regular|typical|usual|cheap|commercial|legacy|big|leading|popular|"
           r"mass[\s-]market|supermarket|store[\s-]brand")
KNOCK_PATTERNS: tuple[tuple[re.Pattern, str], ...] = (
    (re.compile(r"\b(?:every|all|most)\s+(?:other\s+)?(?:jars?|brands?|coffees?|labels?|tins?)\s+"
                r"(?:hides?|hide|hidden|conceal\w*|bury|buries|mask\w*)\b", re.I),
     "competitor knock (every other jar hides ...); state our own verified facts only"),
    (re.compile(r"\b(?:other|most|ordinary|regular|typical|cheap|commercial|legacy)\s+(?:\w+\s+){0,2}"
                r"(?:jars?|brands?|coffees?|labels?)\s+(?:hides?|hide|conceal\w*|mask\w*)\b", re.I),
     "competitor knock (other jars hide ...); state our own verified facts only"),
    (re.compile(r"\bbulk(?:ed|ing)?\s+(?:up\s+)?with\s+(?:cheap\s+|starch\s+|\w+\s+)?fillers?\b"
                r"|\b(?:padded|stretched|loaded|cut|extended)\s+(?:out\s+)?with\s+(?:cheap\s+)?fillers?\b", re.I),
     "competitor knock (bulked up with fillers); state our own verified facts only"),
    (re.compile(r"\bwhere\s+the\s+fillers?\s+used\s+to\s+be\b|\bthe\s+fillers?\s+(?:used\s+to\s+be|they\s+hide)\b", re.I),
     "competitor knock (the fillers they used); state our own verified facts only"),
    # Other jars / brands having or hiding roasted chicory root.
    (re.compile(r"\b(?:" + _OTHERS + r")\s+(?:instant\s+coffee\s+)?(?:jars?|brands?|coffees?|labels?|powders?|tins?)\b"
                r"[^.!?\n]{0,80}?\b(?:roasted\s+)?chicory(?:\s+root)?\b", re.I),
     "competitor knock (other jars and roasted chicory root); state our own verified facts only"),
    (re.compile(r"\b(?:roasted\s+)?chicory(?:\s+root)?\b[^.!?\n]{0,60}?\b(?:listed\s+first|first\s+on\s+(?:the|your)\s+"
                r"(?:jar|label|tin)|hid(?:den|es|ing)|(?<!to\s)hides)\b", re.I),
     "competitor knock (roasted chicory root listed first / hidden); state our own verified facts only"),
    (re.compile(r"\b(?:roasted\s+chicory\s+root)\b[^.!?\n]{0,40}?\b(?:your|their|other)\s+(?:jar|label|tin|coffee)\b"
                r"|\b(?:your|their)\s+(?:jar|label|tin)\b[^.!?\n]{0,60}?\broasted\s+chicory\s+root\b", re.I),
     "competitor knock (roasted chicory root in other jars); state our own verified facts only"),
)

_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")
# Ultra Blend's own honest statement is never a knock.
_ULTRA_OWN = re.compile(r"ultra[\s-]?blend", re.I)


def findings(text: str) -> list[dict]:
    """Anecdote / competitor-knock findings in `text` (same shape as product_truth)."""
    if not text or not str(text).strip():
        return []
    out: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for sentence in _SENTENCE.split(str(text)):
        s = sentence.strip()
        if not s:
            continue
        for pattern, reason in ANECDOTE_PATTERNS + ANECDOTE_PATTERNS_1214 + ANECDOTE_PATTERNS_1218 + KNOCK_PATTERNS:
            m = pattern.search(s)
            if not m:
                continue
            if pattern in KNOCK_PATTERNS and _ULTRA_OWN.search(s) and "chicory" in m.group(0).lower() \
                    and not re.search(r"\b(?:other|most|ordinary|hide|hides|hidden|listed\s+first|filler)", s, re.I):
                continue  # Ultra Blend stating its own chicory is fine
            key = (s[:140], reason)
            if key in seen:
                continue
            seen.add(key)
            out.append({"claim": s[:140], "type": "product_truth", "reason": reason})
    return out
