"""Product facts the content gates are allowed to state.

Owner guardrails for Purity Beans copy:
- Prima / Premium Agglomerate is pure Arabica and agglomerated, not freeze-dried.
- Bold is agglomerated pure coffee, not freeze-dried. Ultra Blend has no process claim.
- Ultra Blend is 80% Arabica and 20% chicory. A lower-caffeine description is allowed for that jar.
- Never call Ultra Blend no-chicory, zero-chicory, or 0% chicory.
- When Ultra Blend or any other chicory blend is featured or named as the solution,
  do not attack chicory or roasted root (filler, muddy, poison, "never drink roasted root",
  "hidden chicory fillers", "chicory fillers").
  Honest 80/20 disclosure, smooth milk coffee, and lower caffeine are allowed.
- Gourmet Duo and Gourmet Duo Mini are pure coffee and zero chicory. Do not apply Ultra Blend's chicory rules to either duo, and do not call either duo only Arabica or only Robusta.
- Purista is freeze-dried pure Robusta. Bold is agglomerated pure coffee. Purica is freeze-dried pure Arabica.
- FSSAI: never write '100%' / '100 percent' in marketing copy (hard fail). Use 'pure'.
- Do not invent other product claims, and do not apply a pure-jar claim to Ultra Blend.
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit, parse_qs

_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")
_CLAUSE = re.compile(r"\b(?:while|whereas|but|unlike|except)\b|;", re.I)
_NEGATION = re.compile(
    r"\b(?:not|never|isn't|aren't|is not|are not|do not|don't|dont)\b",
    re.I,
)
_ULTRA = re.compile(r"ultra[\s-]?blend", re.I)
_PRIMA = re.compile(r"\b(?:prima|premium agglomerate)\b", re.I)
_ARABICA_JARS = re.compile(r"\b(?:purica|prima|premium agglomerate)\b", re.I)
_ROBUSTA_JARS = re.compile(r"\bpurista\b", re.I)
_RS18 = re.compile(r"(?:\brs\.?|₹|\binr)\s*18(?![\d,.]?\d)|\beighteen\s+rupees", re.I)  # wrong per-cup price, hard fail
_PER_CUP_FIGURE = re.compile(r"(?:\brs\.?|₹|\binr)\s*\d+(?:[–-]\d+)?\s*(?:/|a|per)\s*cup|\b\d+\s+cups\s+(?:per|from|in)\b", re.I)
_FACTORY_PUNJAB = re.compile(r"\bfactor(?:y|ies)\b[^.!?\n]{0,40}\bpunjab\b|\bpunjab\b[^.!?\n]{0,20}\bfactor(?:y|ies)\b", re.I)
_B2B_CONTEXT = re.compile(r"\b(?:b2b|1\s*kg|1kg|catalog(?:ue)?|wholesale|bulk|corporate|office\s+pantry\s+pack)\b", re.I)
_HUNDRED_PERCENT = re.compile(r"\b100\s*(?:%|percent|per\s*cent)", re.I)  # FSSAI hard fail
_OTHER_SKU = re.compile(r"\b(?:purica|purista|prima|premium agglomerate|ultra[\s-]?blend|gourmet duo|variety)\b", re.I)
_BEAN_VARIETY = re.compile(r"\b(?:robusta|arabica)\b", re.I)
_OTHER_THAN_ULTRA = re.compile(
    r"\b(?:bold|purista|purica|prima|premium agglomerate|gourmet duo(?: mini)?)\b",
    re.I,
)
_DUO_SINGLE_BEAN = re.compile(
    r"\bgourmet\s+duo(?:\s+mini)?\s+is\s+(?:a\s+)?(?:100\s*(?:%|percent)\s*(?:pure\s+)?|pure\s+)(arabica|robusta)\b",
    re.I,
)
_PURE_CLAIM = re.compile(
    r"100\s*%\s*(?:pure\s+)?coffee|100\s*percent\s+(?:pure\s+)?coffee|\bpure\s+coffee\b|"
    r"zero[\s-]+chicory|(?<!\d)0\s*%\s*chicory|\bno[\s-]+chicory\b|\bwithout chicory\b|"
    r"\bchicory[-\s]?free\b|"
    r"\b(?:does not|doesn't|doesnt)\s+contain\s+chicory\b|"
    r"\bcontains?\s+no\s+chicory\b",
    re.I,
)
_SEGMENT = re.compile(r"[,:;]|\s[-–—]\s")
_HTML_BLOCK_END = re.compile(r"</(?:tr|p|li|h[1-6]|div|blockquote)\s*>|<br\s*/?>", re.I)
_HTML_TAG = re.compile(r"<[^>]+>")
_LOW_CAFFEINE = re.compile(r"\b(?:low(?:er)?|less)[\s-]+caffeine\b", re.I)
_FREEZE = re.compile(r"freeze[\s-]?dried", re.I)
_BRAND_IS_FREEZE_ARABICA = re.compile(
    r"purity beans is freeze[\s-]?dried arabica",
    re.I,
)
# DCG-28 blanket-distrust detector. A distrust verb aimed at a *group* of jars/brands
# (Indian, local, other, most, every, supermarket...) or a group labelled untrustworthy.
_DISTRUST_GROUP_NOUN = (
    r"(?:(?:indian|local|domestic|desi|homegrown|other|most|many|all|every|supermarket|mass|"
    r"cheap|big|imported|foreign)[\s-]+)+(?:instant[\s-]+)?(?:coffee[\s-]+)?"
    r"(?:jars?|brands?|coffees?|labels?|tins?|companies|company|makers?|packs?|packets?)"
)
DISTRUST_GROUP = re.compile(
    r"\b(?:can(?:no|')?t|cannot|never|don'?t|do\s+not|shouldn'?t|should\s+not|won'?t|wouldn'?t)\s+"
    r"(?:really\s+|always\s+)?(?:trust|believe|rely\s+on)\s+(?:on\s+)?(?:what\s+)?"
    r"(?:an?\s+|the\s+|any\s+|your\s+)?" + _DISTRUST_GROUP_NOUN + r"\b"
    r"|\b" + _DISTRUST_GROUP_NOUN + r"\s+(?:can(?:no|')?t|cannot|should\s+not|shouldn'?t)\s+be\s+trusted\b"
    r"|\b" + _DISTRUST_GROUP_NOUN + r"\s+(?:are|is)\s+(?:all\s+)?"
    r"(?:untrustworthy|not\s+trustworthy|dishonest|fake|liars?|a\s+(?:scam|lie|con)|dodgy|shady)\b",
    re.I,
)
DISTRUST_REWRITE = "Read the label, then trust the jar"
_DISTRUST_SENTENCE = re.compile(r"[^.!?\n]*[.!?]?")


def is_blanket_distrust(text: str) -> bool:
    """True when the text tells readers not to trust a whole group of brands or jars."""
    return bool(text) and bool(DISTRUST_GROUP.search(str(text)))


def rewrite_blanket_distrust(text: str) -> str:
    """Replace each sentence that disparages a group of brands with the positive line.

    A short "MYTH 5:" label in front of the sentence becomes "FACT:" (DCG-28b); other
    short labels ("FACT:", "TIP:") are kept. Sentences without
    the pattern are returned unchanged, so the detector still flags anything left.
    """
    if not isinstance(text, str) or not DISTRUST_GROUP.search(text):
        return text
    out = []
    for m in re.finditer(r"[^\n.!?]+[.!?]*|\n+", text):
        sent = m.group(0)
        if not DISTRUST_GROUP.search(sent):
            out.append(sent)
            continue
        lead = re.match(r"^(\s*)", sent).group(1)
        label = re.match(r"^\s*((?:myth|fact|tip|truth)\s*\d*\s*[:\-]\s*)", sent, re.I)
        tail = " " if sent.endswith(" ") else ""
        end = "." if re.search(r"[.!?]\s*$", sent) and not DISTRUST_REWRITE.endswith(".") else ""
        lab = label.group(1) if label else ""
        if re.match(r"^\s*myth\b", lab, re.I):
            # A positive statement never sits under "MYTH": "MYTH 5:" becomes "FACT:".
            lab = re.sub(r"myth(?:\s*\d+)?", lambda mm: "fact" if mm.group(0).islower() else "FACT",
                         lab, count=1, flags=re.I)
        rep = lab + DISTRUST_REWRITE + end
        out.append(lead + rep + tail)
    return "".join(out)


_NEVER_CLAIMS = (
    (re.compile(r"\bfresh(?:ly|ness)?\b", re.I), "never describe the instant coffee as fresh/freshly made"),
    (re.compile(r"\blab[\s-]?tested\b", re.I), "no lab-tested claim is authorized"),
    (re.compile(r"\b(?:lead[\s-]?free|glass\s+(?:jar|bottle|packaging)|(?:jar|bottle)\s+made\s+of\s+glass)\b", re.I),
     "unsupported packaging claim; Purity Beans jars are plastic, not glass"),
    (re.compile(r"\bzero[\s-]+acidity\b", re.I), "zero-acidity claim is prohibited"),
    (re.compile(r"\bsingle[\s-]+origin\b", re.I), "single-origin claim is prohibited"),
    (re.compile(r"\b(?:coffee[\s-]+beans?|bean[\s-]?based|bean[\s-]+to[\s-]+(?:cup|jar)|whole[\s-]+beans?|ground[\s-]+beans?|roasted[\s-]+beans?|(?<!purity )(?<!purity-)beans?[\s-]+(?:from|are|is|based|sourced|roasted|ground))\b", re.I),
     "bean-based wording is prohibited; describe the product as instant coffee"),
    (re.compile(r"\bfree[\s-]+(?:samples?|sample[\s-]+packs?|trial[\s-]+sachets?)\b|\b(?:samples?|sample[\s-]+packs?|trial[\s-]+sachets?)\s+(?:are|is)\s+free\b", re.I),
     "free consumer samples and trial sachets are not authorized"),
    (re.compile(r"\b(?:competitors?|other brands?)\s+(?:are|is)\s+(?:bad|inferior|fake|dishonest|cheap|misleading)\b|\b(?:competitors?|other brands?)\s+(?:use|sell)\s+(?:fake|inferior|bad)\b", re.I),
     "competitor attacks are prohibited; communicate verified product facts only"),
    # Competitor knocks seen in Dec 2026 drafts (reel_1 / yt_short, 4 Dec).
    (re.compile(r"\bbig[\s-]+brand(?:'s|s)?\s+(?:jar|jars|tin|tins|coffee|label)\b|\bcolou?red\s+water\b"
                r"|\b(?:air|foam|froth)\s+(?:that\s+)?you\s+(?:paid|pay|are\s+paying)\s+for\b|\bpaying\s+for\s+air\b", re.I),
     "competitor knock (big-brand jar / coloured water / air you paid for); state our own verified facts only"),
    # DCG-28: blanket distrust of a group of brands ("You cannot trust an Indian jar",
    # carousel 6 Dec). Negative framing / competitor knock; rewrite positively with
    # rewrite_blanket_distrust ("Read the label, then trust the jar").
    (DISTRUST_GROUP, "blanket distrust / disparagement of Indian or other brands as a group; "
                     "rewrite positively, e.g. 'Read the label, then trust the jar'"),
    # Unverifiable family / customer / co-packer anecdotes (LinkedIn, 4 Dec).
    (re.compile(r"\b(?:my|our|her|his)\s+(?:husband|wife|sister|brother|mother|father|mom|dad)[\s-]+in[\s-]+law\b"
                r"|\bsister[\s-]+in[\s-]+law\b|\bmy\s+(?:husband|wife)\b"
                r"|\b(?:a|our|one|the)\s+[A-Z]?[a-z]+\s+(?:buyer|customer|distributor|retailer)(?:'s|s')\s+(?:mother|mom|father|dad|wife|husband)\b"
                r"|\b(?:a|our|one|the|my)\s+co[\s-]?packers?\s+(?:told|said|asked|admitted|showed|called|warned)\b"
                # Nightly 9 Dec (LinkedIn): "We walked away from a co-packer who refused to print ..."
                r"|\bco[\s-]?packers?\s+(?:who|that)\s+(?:refused|declined|wanted|insisted|asked|told|said|wouldn'?t|would\s+not)\b"
                r"|\bwalked\s+away\s+from\s+(?:a|an|our|one|the|that)\s+(?:co[\s-]?packer|supplier|factory|distributor|retailer|buyer|deal|contract)\b"
                # "A veteran retail buyer in Mumbai turned our pilot jar around and told us ..."
                r"|\b(?:a|an|one|our|the|this|that)\s+(?:(?:veteran|senior|seasoned|experienced|big|large|major|local|retail|"
                r"modern[\s-]trade|kirana|wholesale|category|chain|supermarket|store|cafe|hotel|corporate|procurement)\s+){1,3}"
                r"buyers?\s+(?:in|from|at)\s+(?-i:[A-Z][a-z]+)"
                r"|\b(?:a|an|one|our|the)\s+(?:\w+\s+){0,2}buyers?\s+(?:told|said|asked|admitted|warned|laughed|showed|turned)\b", re.I),
     "unverifiable personal, buyer or co-packer anecdote; use only facts the founder has confirmed"),
)

_INVENTED = re.compile(
    r"100\s*x\s+purer|lab-tested purity certificate|lab[\s-]?certified|"
    r"\bsingle[\s-]origin(?:\s+style)?\b|"
    r"\bsludge\b|"
    r"70\s*[-–]\s*80\s*%\s*chicory|hand-selected chicory|"
    r"\bsmall[\s-]batch(?:es)?\b|"
    r"\borganic\b|india'?s\s+(?:first|only)\b",
    re.I,
)
_RANGE_WIDE_PURE = re.compile(
    r"\b(?:shop|buy|order|browse|our|all|entire|every)\s+(?:(?:range|collection|lineup)\s+of\s+)?pure\s+instant\s+coffee\b"
    r"|\bpure\s+instant\s+coffee\s+(?:brand|range|collection|lineup)\b"
    r"|\b(?:our|all|entire|every)\s+(?:(?:entire|all|our)\s+)?(?:collection|range|lineup|jars?|coffees?|products?)\s+(?:are|is)\s+pure\s+instant\s+coffee\b"
    r"|\bpurity\s+beans\s+is\s+pure\s+instant\s+coffee\b",
    re.I,
)
_PERCENT = re.compile(
    r"\b(\d+)\s*(?:%|percent)\s*(coffee|arabica|robusta|chicory)\b",
    re.I,
)
_ROBUSTA_100 = re.compile(r"\b(?:100\s*(?:%|percent)\s*(?:pure\s+)?|pure\s+)robusta\b", re.I)
_ARABICA_100 = re.compile(r"\b(?:100\s*(?:%|percent)\s*(?:pure\s+)?|pure\s+)arabica\b", re.I)
# Filler / concealment attacks. Honest ratio copy ("20% chicory") does not match:
# the filler form requires the word filler, and the hidden form requires "hidden chicory".
_HIDDEN_CHICORY = r"\bhidden[\s-]+chicory(?:[\s-]+roots?)?(?:[\s-]+fillers?)?\b"
_CHICORY_FILLER = r"\b(?:roasted[\s-]+)?chicory(?:[\s-]+root)?[\s-]+fillers?\b"
_CHICORY_BULK = r"\bbulk(?:ed|ing)?\s+up\s+with\s+(?:roasted[\s-]+)?chicory(?:[\s-]+roots?)?\b"
_HONEST_BLEND = "80% Arabica and 20% chicory"
# Attacks on chicory itself. Honest ratio copy ("20% chicory", "smooth milk coffee")
# does not match. These fail only when a chicory blend is in scope.
_ANTI_CHICORY = re.compile(
    r"roasted[\s-]+root[\s-]+filler"
    r"|never\s+drink\s+roasted\s+root"
    r"|(?:do not|don't|dont)\s+drink\s+roasted\s+root"
    r"|stop\s+drinking\s+roasted\s+root"
    r"|\bit\s+is\s+roasted\s+root\b"
    r"|\broot\s+filler\b"
    r"|paying\s+.{0,48}?roasted\s+chicory"
    r"|cafe\s+prices\s+for\s+roasted\s+chicory"
    r"|chicory\s+is\s+(?:bad|muddy|a\s+filler|filler|poison)"
    r"|muddy\s+taste\b.{0,80}?roasted\s+root"
    r"|\b(?:chicory|roasted\s+root)\b.{0,32}?\b(?:poison|adulterant)\b"
    r"|\b(?:poison|adulterant)\b.{0,32}?\b(?:chicory|roasted\s+root)\b"
    rf"|{_HIDDEN_CHICORY}"
    rf"|{_CHICORY_FILLER}"
    rf"|{_CHICORY_BULK}"
    r"|hides?\s+chicory"
    r"|chicory\s+(?:disguised|behind)"
    r"|hiding\s+\d+\s*%\s*filler"
    r"|\b\d+\s*%\s*filler\b",
    re.I,
)
_FALSE_PURITY_TOKEN = (
    r"zero[\s-]+chicory|(?<!\d)0\s*%\s*chicory|\bno[\s-]+chicory\b|"
    r"\bchicory[-\s]?free\b|100\s*%\s*(?:pure\s+)?coffee|100\s*percent\s+(?:pure\s+)?coffee"
)
_ULTRA_FALSE_PURITY = re.compile(
    rf"ultra[\s-]?blend[^,.!?\n]{{0,140}}?(?:{_FALSE_PURITY_TOKEN})",
    re.I,
)
HONEST_FOLLOW_CTA = "Follow @purepantryprovisions for Ultra Blend: 80% Arabica and 20% chicory."
PURE_JAR_FOLLOW_CTA = "Follow @purepantryprovisions for one buying check you can save"
_ANTI_CHICORY_REASON = (
    "anti-chicory attack is not allowed when Ultra Blend or another chicory blend "
    "is featured or named as the solution; disclose 80% Arabica and 20% chicory"
)
_SLUG_TOKENS = (
    ("gourmet_duo_mini", ("gourmet duo mini", "gourmet_duo_mini", "gourmet-duo-mini")),
    ("gourmet_duo", ("gourmet duo", "gourmet_duo", "gourmet-duo")),
    ("ultra_blend", ("ultra blend", "ultra_blend", "ultrablend", "ultra-blend")),
    ("variety_box", ("variety box", "variety_box", "variety-box")),
    ("prima", ("premium agglomerate", "prima")),
    ("purista", ("purista",)),
    ("purica", ("purica",)),
    ("bold", ("bold",)),
)
_COPY_KEYS = (
    "hook", "hook_text", "hook_spoken", "headline", "title", "caption", "body",
    "body_html", "intro", "introduction", "conclusion", "meta_description",
    "cta", "primary_cta", "on_screen", "spoken", "text", "content",
    "description", "tagline", "product", "product_slug", "subtext",
    "chosen_hook", "image_hook", "hook_line", "community_question", "overlay_text",
    "comment_trigger", "save_trigger", "share_trigger", "hashtags",
    "brand_bridge", "closing_question", "script",
)
_REPAIR_SUBS = (
    (re.compile(r"You might be drinking hidden chicory fillers\.?", re.I),
     f"Ultra Blend is {_HONEST_BLEND}."),
    (re.compile(
        r"While legacy brands bulk up commercial jars with hidden chicory fillers to cut costs, smart",
        re.I,
    ), f"Ultra Blend is {_HONEST_BLEND}, printed on the jar. Smart"),
    (re.compile(
        r"yet most commercial jars rely on heavy processing and hidden chicory roots to stretch profits",
        re.I,
    ), f"and Ultra Blend is {_HONEST_BLEND}, printed on the label"),
    (re.compile(
        r"many home drinkers unknowingly compromise because commercial jars are bulked up with roasted chicory root, muting the natural aroma and leaving a muddy aftertaste\.?",
        re.I,
    ), f"the label states the ratio. Ultra Blend is {_HONEST_BLEND}, a smooth milk coffee."),
    (re.compile(r"Some brands bulk up with chicory root\.?", re.I),
     f"Ultra Blend is {_HONEST_BLEND}."),
    (re.compile(_HIDDEN_CHICORY, re.I),
     f"a labeled {_HONEST_BLEND} blend"),
    (re.compile(_CHICORY_FILLER, re.I),
     f"a labeled {_HONEST_BLEND} blend"),
    (re.compile(_CHICORY_BULK, re.I),
     f"state {_HONEST_BLEND}"),
    # Prior repair inverted denials ("do not call it zero chicory" -> "do not call it 20%").
    (re.compile(r"never called (?:20|30)%\s*chicory or no[\s-]+chicory", re.I),
     _HONEST_BLEND),
    (re.compile(r"Do not call Ultra Blend (?:20|30)%\s*chicory", re.I),
     f"Call Ultra Blend {_HONEST_BLEND}"),
    (re.compile(r"without any false (?:20|30)%\s*chicory claims", re.I),
     f"with an honest {_HONEST_BLEND} disclosure"),
    (re.compile(r"Follow @(?:puritybeans|purepantryprovisions) so you never drink roasted root again\.?", re.I),
     HONEST_FOLLOW_CTA),
    (re.compile(r"so you never drink roasted root again", re.I),
     "for the honest 80% Arabica, 20% chicory cup"),
    (re.compile(r"never drink roasted root", re.I),
     "read the 80% Arabica, 20% chicory label"),
    (re.compile(
        r"That muddy taste[^.!?\n]{0,160}?roasted root filler\.?",
        re.I,
    ), "Ultra Blend is 80% Arabica and 20% chicory, a smooth milk coffee."),
    (re.compile(r"\bit is roasted root filler\.?", re.I),
     "Ultra Blend is 80% Arabica and 20% chicory."),
    (re.compile(r"roasted[\s-]+root[\s-]+filler", re.I),
     "the blend printed on the label"),
    (re.compile(r"You are paying cafe prices for roasted chicory root\.?", re.I),
     "You are paying cafe prices. Ultra Blend is 80% Arabica and 20% chicory."),
    (re.compile(r"paying\s+.{0,48}?roasted\s+chicory(?:\s+root)?", re.I),
     "paying cafe prices for a home cup"),
    (re.compile(r"chicory is (?:bad|muddy|a filler|filler|poison)", re.I),
     "chicory is 20% of Ultra Blend and is printed on the label"),
)


def _claim_text(text: str) -> str:
    """Split HTML blocks so a comparison table is not one mixed claim."""
    if "<" not in text or ">" not in text:
        return text
    plain = _HTML_BLOCK_END.sub("\n", text)
    return _HTML_TAG.sub(" ", plain)


def _locally_negated(text: str, start: int) -> bool:
    """True when a negation governs this match, not an earlier clause.

    "is not pure coffee" is negated. "is not a compromise and it is 100%
    coffee" is a new claim after "and", so the earlier "not" does not cover it.
    """
    prefix = text[max(0, start - 80):start]
    tail = _SEGMENT.split(prefix)[-1]
    tail = re.split(r"\b(?:and|but)\b", tail, flags=re.I)[-1]
    return bool(_NEGATION.search(tail))


def _segments(clause: str) -> list[str]:
    parts = [part.strip() for part in _SEGMENT.split(clause) if part and part.strip()]
    return parts or [clause]


def _finding(sentence: str, reason: str) -> dict:
    return {
        "claim": sentence.strip()[:140],
        "type": "product_truth",
        "reason": reason,
    }


def named_slugs(text: str) -> list[str]:
    """Catalog slugs named in `text`, longest token first."""
    raw = str(text or "").lower()
    found: list[str] = []
    for slug, tokens in _SLUG_TOKENS:
        for token in tokens:
            if re.search(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])", raw):
                found.append(slug)
                break
    return found


def _catalog_has_chicory(product: dict) -> bool:
    if not product:
        return False
    percent = product.get("chicory_percent")
    if isinstance(percent, (int, float)) and percent > 0:
        return True
    label = str(product.get("chicory") or "")
    return bool(re.search(r"[1-9]\d?\s*(?:%|percent)\s*chicory", label, re.I))


def name_contains_chicory(name: str) -> bool:
    """True when `name` is Ultra Blend, the Variety Box, or another chicory SKU."""
    if not str(name or "").strip():
        return False
    from content_generator.core.shopify_catalog import SHOPIFY_PRODUCTS, get_product

    slugs = named_slugs(name)
    if not slugs:
        key = str(name).strip().lower().replace("-", "_").replace(" ", "_")
        product = get_product(key)
        if product:
            slugs = [str(product.get("slug") or key)]
    return any(_catalog_has_chicory(SHOPIFY_PRODUCTS.get(slug) or {}) for slug in slugs)




def ultra_blend_feature_prompt(featured: str | None = None) -> str:
    """Prompt clause used on Ultra Blend / chicory-SKU feature days.

    Generators, the fallback ladder, and prompt builders must include this
    so anti-chicory / no-chicory attacks are not injected. Never call the
    featured chicory jar "pure" and never write a percent-purity claim.
    """
    if not name_contains_chicory(featured or ""):
        return ""
    return (
        "ULTRA BLEND FEATURE DAY (mandatory): the featured jar contains chicory. "
        "Ultra Blend is 80% Arabica and 20% chicory (retail and the B2B 1kg pack alike). "
        "Tell that ratio honestly and positively "
        "as a traditional milk-coffee cup. Do NOT attack chicory, roasted root, "
        "root filler, hidden chicory, '20% filler', or 'chicory disguised as coffee'. "
        "Do not frame the featured jar as the fix for an anti-chicory problem. "
        "Never call Ultra Blend pure, and never write a percent-purity claim. "
        "If a suggested hook, villain, or angle attacks chicory, discard it and "
        "write a brew, label-ratio, or milk-coffee ritual hook instead."
    )


def featured_product_name(content: dict | None) -> str:
    """Day's featured jar. Explicit field wins; otherwise the day rotation."""
    if not isinstance(content, dict):
        return ""
    explicit = str(content.get("featured_product") or "").strip()
    if explicit:
        return explicit
    day = content.get("day_number")
    if day in (None, ""):
        return ""
    try:
        day_number = int(day)
    except (TypeError, ValueError):
        return ""
    from content_generator.rotation import PRODUCTS, pick
    return str(pick(PRODUCTS, day_number))


def chicory_in_scope(text: str, featured: str | None = None) -> bool:
    """Featured chicory SKU, or a chicory SKU named in this copy as the solution."""
    if name_contains_chicory(str(featured or "")):
        return True
    return any(name_contains_chicory(slug) for slug in named_slugs(text))


def follow_cta_for(featured: str | None = None, text: str = "") -> str:
    """Follower CTA. Chicory blends get the honest 80/20 line."""
    if chicory_in_scope(text, featured):
        return HONEST_FOLLOW_CTA
    return PURE_JAR_FOLLOW_CTA


def piece_copy_text(piece: dict) -> str:
    """Every spoken, on-screen, and CTA field the gates are allowed to read."""
    if not isinstance(piece, dict):
        return ""
    parts: list[str] = []

    def add(value) -> None:
        if isinstance(value, str) and value.strip():
            parts.append(value.strip())

    for key in _COPY_KEYS:
        add(piece.get(key))
    for list_key in ("slides", "frames", "script", "scenes", "hook_options"):
        value = piece.get(list_key)
        # A YouTube script is one string. Iterating it checked each letter
        # and never the sentence, so a false claim in the script was invisible.
        if isinstance(value, str):
            add(value)
            continue
        for item in value or []:
            if isinstance(item, str):
                add(item)
            elif isinstance(item, dict):
                for key in _COPY_KEYS:
                    add(item.get(key))
    return "\n".join(parts)


def asset_product_truth_findings(piece: dict, featured: str | None = None) -> list[dict]:
    """Product-truth findings for one asset, including fields outside the caption."""
    if not isinstance(piece, dict):
        return []
    scope = str(featured or piece.get("featured_product") or piece.get("product") or "")
    return product_truth_findings(piece_copy_text(piece), featured=scope)


def fssai_rewrite(text: str) -> str:
    """FSSAI: '100%' is not allowed in marketing copy. '100% coffee' -> 'pure coffee'."""
    if not isinstance(text, str) or not text:
        return text
    t = re.sub(r"\b100\s*(?:%|percent|per\s*cent)\s+pure\b", "pure", text, flags=re.I)
    t = re.sub(r"\b100\s*(?:%|percent|per\s*cent)\s*(?=[A-Za-z])", "pure ", t, flags=re.I)
    t = re.sub(r"\b100\s*(?:%|percent|per\s*cent)", "fully", t, flags=re.I)
    t = re.sub(r"\bpure\s+pure\b", "pure", t, flags=re.I)
    t = re.sub(r"\bpure\s+(PURE|Pure)\b", r"\1", t)
    return t



def fssai_scrub(node):
    """Rewrite every '100%' claim in a draft (dict/list/str tree) in place, before any gate.

    The ban itself is unchanged: the gates still hard-fail any literal 100% that
    survives. This only turns the common slip ("100% Arabica", "100% pure") into the
    compliant "pure ..." wording, so a draft is not lost to a phrase the writer
    (or the judge's suggested hook) re-introduced on a later rewrite. The result is
    still checked by product truth, so "pure" on the wrong jar is still caught.
    """
    if isinstance(node, dict):
        for key, value in node.items():
            if isinstance(value, str):
                node[key] = fssai_rewrite(value)
            else:
                fssai_scrub(value)
    elif isinstance(node, list):
        for index, value in enumerate(node):
            if isinstance(value, str):
                node[index] = fssai_rewrite(value)
            else:
                fssai_scrub(value)
    return node


def separate_ultra_from_pure(text: str) -> str:
    """Keep the word pure off the same clause as Ultra Blend.

    "pure coffee variants or our balanced Ultra Blend" is one clause, so the
    blend is called pure. A comma leaves the pure jars in their own clause.
    A clause that calls Ultra Blend itself pure becomes the 80/20 line.
    "Never call Ultra Blend pure" stays, because the pure word is negated.
    """
    if not isinstance(text, str) or not text or not _ULTRA.search(text):
        return text

    def mixes(segment: str) -> bool:
        if not segment or not _ULTRA.search(segment):
            return False
        pure = re.search(r"\bpure\b", segment, re.I)
        return bool(pure) and not _locally_negated(segment, pure.start())

    def fix_segment(segment: str) -> str:
        updated = segment
        for _ in range(4):
            if not mixes(updated):
                return updated
            parts = re.split(r"\s+\b(or|and)\b\s+", updated, maxsplit=1, flags=re.I)
            if len(parts) != 3:
                break
            left, conj, right = parts
            if mixes(left):
                left = fix_segment(left)
            if mixes(right):
                right = fix_segment(right)
            updated = f"{left}, {conj} {right}"
            if not mixes(left) and not mixes(right):
                return updated
        return "Ultra Blend is 80% Arabica and 20% chicory" if mixes(updated) else updated

    chunks = re.split(r"((?<=[.!?])\s+|\n+)", text)
    out = []
    for index, chunk in enumerate(chunks):
        if index % 2 == 1 or not mixes(chunk):
            out.append(chunk)
            continue
        bits = re.split(r"([,;:]|\s[-–—]\s)", chunk)
        for bit_index in range(0, len(bits), 2):
            if mixes(bits[bit_index]):
                bits[bit_index] = fix_segment(bits[bit_index])
        out.append("".join(bits))
    return "".join(out)


def repair_text(text: str, *, chicory_scope: bool) -> str:
    """Replace anti-chicory attacks with honest 80/20 wording, then apply the
    FSSAI '100%' rewrite."""
    return rewrite_blanket_distrust(
        separate_ultra_from_pure(fssai_rewrite(_repair_chicory(text, chicory_scope=chicory_scope))))


def _repair_chicory(text: str, *, chicory_scope: bool) -> str:
    if not chicory_scope or not isinstance(text, str) or not text:
        return text
    updated = text
    for pattern, replacement in _REPAIR_SUBS:
        updated = pattern.sub(replacement, updated)

    def _strip_false_purity(match: re.Match) -> str:
        span = match.group(0)
        if _OTHER_THAN_ULTRA.search(span):
            return span
        purity = re.search(_FALSE_PURITY_TOKEN, span, flags=re.I)
        # "Do not call Ultra Blend zero chicory" is a denial, not a false claim.
        if purity and (
            _locally_negated(match.string, match.start() + purity.start())
            or re.search(r"\bfalse\b", span[:purity.start()], re.I)
        ):
            return span
        span = re.sub(
            r"zero[\s-]+chicory|(?<!\d)0\s*%\s*chicory|\bno[\s-]+chicory\b|"
            r"\bchicory[-\s]?free\b",
            "20% chicory",
            span,
            flags=re.I,
        )
        span = re.sub(
            r"100\s*%\s*(?:pure\s+)?coffee|100\s*percent\s+(?:pure\s+)?coffee|\bpure\s+coffee\b",
            "80% Arabica",
            span,
            flags=re.I,
        )
        return span

    return _ULTRA_FALSE_PURITY.sub(_strip_false_purity, updated)


def repair_content(content: dict) -> dict:
    """Rewrite chicory-scope attacks in a content payload. Does not publish."""
    featured = featured_product_name(content)
    day_scope = name_contains_chicory(featured)

    def walk(node, inherited: bool):
        if isinstance(node, dict):
            blob = " ".join(
                str(node.get(key) or "")
                for key in ("product", "product_slug", "featured_product", "caption", "hook", "hook_text", "body", "primary_cta", "cta")
                if isinstance(node.get(key), str)
            )
            local = inherited or chicory_in_scope(blob, str(node.get("featured_product") or node.get("product") or ""))
            out = {}
            for key, value in node.items():
                if isinstance(value, str):
                    out[key] = repair_text(value, chicory_scope=local or day_scope)
                else:
                    out[key] = walk(value, local or day_scope)
            if featured and "featured_product" not in out and node is content:
                out["featured_product"] = featured
            return out
        if isinstance(node, list):
            return [walk(item, inherited) for item in node]
        if isinstance(node, str):
            return repair_text(node, chicory_scope=inherited)
        return node

    repaired = walk(content, day_scope)
    if isinstance(repaired, dict) and featured and not repaired.get("featured_product"):
        repaired["featured_product"] = featured
    return repaired


def scrub_non_ultra_per_cup(text: str) -> str:
    """Drop sentences that state a per-cup yield without naming Ultra Blend.

    The publish gate is unchanged and still rejects any figure that remains.
    This only stops the generator from handing that figure to the gate.
    """
    if not isinstance(text, str) or not text or not _PER_CUP_FIGURE.search(text):
        return text
    kept = []
    for sentence in _SENTENCE.split(text):
        s = sentence.strip()
        if not s:
            continue
        if _PER_CUP_FIGURE.search(s) and not _ULTRA.search(s):
            continue
        kept.append(s)
    return " ".join(kept)


def omit_per_cup_for_non_ultra(piece: dict, featured: str | None = None) -> dict:
    """On a non-Ultra Blend day, remove per-cup yield lines the gate would reject.

    Sentences that name Ultra Blend are left alone: the gate allows those.
    When the featured jar is Ultra Blend, the piece is not rewritten.
    """
    if not isinstance(piece, dict) or _featured_is_ultra_blend(featured):
        return piece
    skip = {"editorial_score", "editorial_error", "viral_potential", "gate_rejection", "fallback_ladder"}

    def walk(node) -> None:
        if isinstance(node, dict):
            for key, value in list(node.items()):
                if key in skip:
                    continue
                if isinstance(value, str):
                    node[key] = scrub_non_ultra_per_cup(value)
                elif isinstance(value, (dict, list)):
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(piece)
    return piece


def _featured_is_ultra_blend(featured: str | None) -> bool:
    name = str(featured or "").lower().replace("_", " ").replace("-", " ")
    return "ultra blend" in name or name.strip() == "ultra"


def _ultra_cup_phrase() -> str:
    from content_generator.core.price_truth import cup_phrase
    return cup_phrase("ultra_blend", 100) or "priced as listed on p3online.in"


def _price_findings(sentence: str) -> list[str]:
    try:
        from content_generator.core.price_truth import price_findings
    except Exception:  # snapshot missing: fail closed on any figure
        return ["price snapshot unavailable"] if _AMOUNT_ANY.search(sentence) else []
    return price_findings(sentence)


_AMOUNT_ANY = re.compile(r"(?:₹|\brs\.?|\binr)\s*\d", re.I)


_JSON_LD_BLOCK = re.compile(r"<script[^>]*application/ld\+json[^>]*>.*?</script>", re.I | re.S)
_LINK_TAG = re.compile(r"<link\b[^>]*>", re.I)
_STORE_URL = re.compile(r"https?://(?:www\.)?p3online\.in(?:[/?#][^\s)\]\"'<>]*)?", re.I)


def _customer_store_links(text: str) -> list[str]:
    """p3online.in links a customer can click.

    The UTM rule covers store links only. schema.org identifiers and the
    page's own canonical URL inside structured data (JSON-LD, <link> tags)
    are not customer-facing links and are not checked.
    """
    text = _LINK_TAG.sub(" ", _JSON_LD_BLOCK.sub(" ", text))
    stripped = text.strip()
    if stripped.startswith("{") and '"@context"' in stripped:
        return []  # a bare JSON-LD document
    out = []
    for raw in _STORE_URL.findall(text):
        url = raw.rstrip(".,;:!?")
        if url not in out:
            out.append(url)
    return out


def product_truth_findings(text: str, featured: str | None = None) -> list[dict]:
    """Unsupported or contradicted product claims in `text`."""
    if not text or not str(text).strip():
        return []
    source = _claim_text(str(text))
    findings: list[dict] = []
    for clean_url in _customer_store_links(str(text)):
        params = parse_qs(urlsplit(clean_url).query)
        missing = [key for key in ("utm_source", "utm_medium", "utm_campaign") if not params.get(key)]
        if missing:
            findings.append(_finding(clean_url, "published links require utm_source, utm_medium and utm_campaign"))
    for sentence in _SENTENCE.split(source):
        s = sentence.strip()
        if not s:
            continue
        for pattern, reason in _NEVER_CLAIMS:
            if pattern.search(s):
                findings.append(_finding(s, reason))
        for bm in re.finditer(r"\bBold\b", s):
            rest = s[bm.end():]
            other = _OTHER_SKU.search(rest)
            scope = rest[:other.start()] if other else rest
            bean = _BEAN_VARIETY.search(scope)
            if bean and not _locally_negated(scope, bean.start()):
                findings.append(_finding(
                    s, "Bold is pure coffee; never name a bean variety (Robusta/Arabica) for Bold"))
                break
        if _RS18.search(s):
            findings.append(_finding(
                s, "Wrong price: never claim Rs 18 / ₹18 a cup. Ultra Blend is " + _ultra_cup_phrase()))
        elif _PER_CUP_FIGURE.search(s):
            has_ultra = bool(re.search(r"ultra\s*blend", s, re.I))
            if not has_ultra:
                idx = source.find(s)
                preceding = source[:idx] if idx > 0 else ""
                last_ultra = list(re.finditer(r"ultra\s*blend", preceding, re.I))
                if last_ultra:
                    after_ultra = preceding[last_ultra[-1].end():]
                    if not _OTHER_SKU.search(after_ultra) and not _OTHER_THAN_ULTRA.search(s):
                        has_ultra = True
            if not has_ultra:
                findings.append(_finding(
                    s, "Per-cup price/yield is verified only for Ultra Blend; name Ultra Blend or omit the figure"))
        if not _RS18.search(s):
            for issue in _price_findings(s):
                findings.append(_finding(s, "Shopify price truth: " + issue))
        if _FACTORY_PUNJAB.search(s):
            findings.append(_finding(
                s, "Never write 'factory in Punjab'; 'factory rates' is allowed"))
        if _HUNDRED_PERCENT.search(s):
            findings.append(_finding(
                s, "FSSAI: never use '100%' in marketing copy; say 'pure coffee', 'pure Arabica', 'pure Robusta'"))
        if _BRAND_IS_FREEZE_ARABICA.search(s):
            findings.append(_finding(
                s,
                "the brand is not one freeze-dried Arabica jar; name Purica, Prima, Bold, or Purista",
            ))
        if _INVENTED.search(s):
            findings.append(_finding(s, "invented product claim"))
        if _RANGE_WIDE_PURE.search(s):
            findings.append(_finding(
                s,
                "Ultra Blend contains 20% chicory; never make range-wide 'pure instant coffee' claims",
            ))
        for clause in _CLAUSE.split(s):
            clause = clause.strip()
            if not clause:
                continue
            for segment in _segments(clause):
                if _ULTRA.search(segment):
                    pure = re.search(r"\bpure\b", segment, re.I)
                    if pure and not _locally_negated(segment, pure.start()):
                        findings.append(_finding(segment, "Never call Ultra Blend 'pure' (80% Arabica, 20% chicory)"))
                    for match in _PURE_CLAIM.finditer(segment):
                        if not _locally_negated(segment, match.start()):
                            findings.append(_finding(
                                segment,
                                "Ultra Blend is 80% Arabica and 20% chicory and is not a zero-chicory jar",
                            ))
                            break
                if (_LOW_CAFFEINE.search(segment) and _OTHER_THAN_ULTRA.search(segment)
                        and not _ULTRA.search(segment)
                        and not _locally_negated(segment, _LOW_CAFFEINE.search(segment).start())):
                    findings.append(_finding(
                        segment,
                        "a lower-caffeine description is allowed only for Ultra Blend",
                    ))
                freeze = _FREEZE.search(segment)
                if _PRIMA.search(segment) and freeze and not _locally_negated(segment, freeze.start()):
                    findings.append(_finding(
                        segment,
                        "Prima / Premium Agglomerate is agglomerated pure Arabica, not freeze-dried",
                    ))
                robusta = _ROBUSTA_100.search(segment)
                if (_ARABICA_JARS.search(segment) and not _ROBUSTA_JARS.search(segment)
                        and robusta and not _locally_negated(segment, robusta.start())):
                    findings.append(_finding(segment, "Purica and Prima are pure Arabica, not Robusta"))
                arabica = _ARABICA_100.search(segment)
                if (_ROBUSTA_JARS.search(segment) and not _ARABICA_JARS.search(segment)
                        and arabica and not _locally_negated(segment, arabica.start())):
                    findings.append(_finding(segment, "Purista is pure Robusta, not Arabica"))
                duo_bean = _DUO_SINGLE_BEAN.search(segment)
                if duo_bean and not _locally_negated(segment, duo_bean.start()):
                    findings.append(_finding(
                        segment,
                        "Gourmet Duo is Purista (pure Robusta) and Purica (pure Arabica); "
                        "do not call the bundle only " + duo_bean.group(1),
                    ))
                for match in _PERCENT.finditer(segment):
                    if _locally_negated(segment, match.start()):
                        continue
                    number = int(match.group(1))
                    kind = match.group(2).lower()
                    # Owner, 7 Dec 2026: Ultra Blend is 80% Arabica and 20% chicory
                    # everywhere (retail p3online.in and the B2B 1kg pack alike).
                    if _ULTRA.search(segment) and kind in {"coffee", "arabica"} and number != 80:
                        findings.append(_finding(
                            segment,
                            "Ultra Blend is 80% Arabica and 20% chicory; do not invent a different coffee percentage",
                        ))
                    if _ULTRA.search(segment) and kind == "robusta":
                        findings.append(_finding(
                            segment,
                            "Ultra Blend is 80% Arabica and 20% chicory, not a Robusta jar",
                        ))
                    if _ULTRA.search(segment) and kind == "chicory" and number != 20:
                        findings.append(_finding(
                            segment,
                            "Ultra Blend is 20% chicory; do not invent a different chicory percentage",
                        ))
                    if (kind == "chicory" and number not in (0, 20)
                            and not _ULTRA.search(segment)):
                        findings.append(_finding(
                            segment,
                            "chicory is 0% on the pure jars and 20% only in Ultra Blend",
                        ))
                    if (kind == "chicory" and number == 20
                            and _OTHER_THAN_ULTRA.search(segment)
                            and not _ULTRA.search(segment)):
                        findings.append(_finding(
                            segment,
                            "only Ultra Blend is 20% chicory",
                        ))
                    if _PRIMA.search(segment) and kind == "arabica" and number != 100:
                        findings.append(_finding(segment, "Prima / Premium Agglomerate is pure Arabica"))
        if chicory_in_scope(s, featured) and _ANTI_CHICORY.search(s):
            findings.append(_finding(s, _ANTI_CHICORY_REASON))
    if chicory_in_scope(source, featured):
        # A hook can attack chicory in one sentence and name Ultra Blend in the next.
        for sentence in _SENTENCE.split(source):
            s = sentence.strip()
            if s and _ANTI_CHICORY.search(s):
                findings.append(_finding(s, _ANTI_CHICORY_REASON))
    from content_generator.core.process_match import process_match_findings
    findings.extend(process_match_findings(source, featured=featured))
    # Nightly 13 Dec: family / scrapped-jars / co-packer anecdotes and
    # competitor knocks the 9 Dec patterns did not cover.
    from content_generator.core.anecdote_knock import findings as _anecdote_knock_findings
    findings.extend(_anecdote_knock_findings(source))
    seen: set[tuple[str, str]] = set()
    unique: list[dict] = []
    for item in findings:
        key = (item["type"], item["claim"], item["reason"])
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return unique
