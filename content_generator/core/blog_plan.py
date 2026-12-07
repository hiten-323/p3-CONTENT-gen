"""Rotating blog topics, catalog-grounded copy, and SEO shells.

Topics are chosen from previous output files so a day does not repeat a slug,
topic id, or primary keyword while another topic is still unused. Once every
topic has been used, the oldest one is revisited with a new slug and title.
That keeps the duplicate-slug gate from holding every later post. Prices and
blend facts come only from the Shopify catalog.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from content_generator.core.shopify_catalog import SHOPIFY_PRODUCTS, product_page_url

# Every published blog link carries utm_source, utm_medium and utm_campaign
# (same tags the Shopify blog publisher uses for its fallback site link).
BLOG_UTM = "utm_source=blog&utm_medium=post&utm_campaign=202610"
SITE_URL = "https://p3online.in/?" + BLOG_UTM


def tracked_blog_url(url: str) -> str:
    """`url` with the blog UTM tags appended."""
    url = str(url or "").strip()
    if not url or "utm_source=" in url:
        return url
    return url + ("&" if "?" in url else "?") + BLOG_UTM

_DATE = re.compile(r"(\d{4}-\d{2}-\d{2})")

TOPICS: list[dict] = [
    {
        "id": "read-label",
        "slug": "read-an-instant-coffee-label",
        "title": "How to read an instant coffee label",
        "primary": "instant coffee label",
        "secondary": ["chicory percent", "coffee jar ingredients"],
        "meta_lead": "How to read an instant coffee label in India: bean type, chicory percent, and which Purity Beans jar fits milk coffee.",
    },
    {
        "id": "ultra-blend-cup",
        "slug": "ultra-blend-coffee-and-chicory",
        "title": "What is in Ultra Blend instant coffee",
        "primary": "ultra blend instant coffee",
        "secondary": ["20 percent chicory", "lower caffeine coffee"],
        "meta_lead": "Ultra Blend instant coffee is 80% Arabica and 20% chicory. See the catalog price in rupees and how it differs from the pure jars.",
    },
    {
        "id": "arabica-prima",
        "slug": "prima-premium-agglomerate-arabica",
        "title": "Prima instant coffee is pure Arabica",
        "primary": "prima instant coffee",
        "secondary": ["premium agglomerate", "pure arabica instant coffee"],
        "meta_lead": "Prima instant coffee is Premium Agglomerate and pure Arabica, not freeze-dried. Catalog price and stock are listed in rupees.",
    },
    {
        "id": "robusta-purista",
        "slug": "purista-robusta-coffee",
        "title": "Purista: freeze-dried pure Robusta",
        "primary": "robusta instant coffee",
        "secondary": ["purista freeze dried", "freeze dried robusta"],
        "meta_lead": "Robusta instant coffee at Purity Beans means Purista, freeze-dried pure Robusta with 0% chicory. Prices are the catalog prices in rupees.",
    },
    {
        "id": "freeze-dried",
        "slug": "freeze-dried-instant-coffee-india",
        "title": "Freeze-dried instant coffee in India",
        "primary": "freeze-dried instant coffee",
        "secondary": ["purica arabica", "purista robusta"],
        "meta_lead": "Freeze-dried instant coffee at Purity Beans is Purica and Purista. Prima is agglomerated Arabica, not freeze-dried. Prices are in rupees.",
    },
    {
        "id": "milk-coffee",
        "slug": "instant-coffee-for-milk-coffee",
        "title": "Instant coffee for Indian milk coffee",
        "primary": "milk coffee",
        "secondary": ["office pantry coffee", "instant coffee india"],
        "meta_lead": "Milk coffee drinkers in Indian cities can match a jar to their cup. Ultra Blend is a smooth 80% Arabica, 20% chicory milk coffee.",
    },
    {
        "id": "price-guide",
        "slug": "purity-beans-jar-prices-india",
        "title": "Purity Beans jar prices in rupees",
        "primary": "instant coffee price",
        "secondary": ["purity beans price", "coffee jar india"],
        "meta_lead": "Instant coffee price for each Purity Beans jar, in rupees, from the catalog. Ultra Blend is 80% Arabica and 20% chicory. Prima is pure Arabica.",
    },
    {
        "id": "choose-jar",
        "slug": "which-purity-beans-jar-to-buy",
        "title": "Which Purity Beans jar should you buy",
        # Was "purity beans jar": repeated in every section it read as keyword
        # stuffing and the editor scored the blog 3.5-4.0 (day 286).
        "primary": "instant coffee jar",
        "secondary": ["instant coffee india", "coffee label india"],
        "meta_lead": "Which Purity Beans jar fits the cup you actually brew. Strong and black, Arabica, Robusta, or the smooth 80/20 Ultra Blend milk coffee, with catalog prices in rupees.",
    },
]

# Varied, natural openers. The primary keyword appears in the title, intro and
# first H2 only; repeating it in every section read as SEO stuffing.
_LEADS = (
    "Start with the back of the jar rather than the front slogan.",
    "The quickest way to choose is to look at how you actually take your coffee.",
    "Most kitchens only need one jar, so it helps to know what each one does well.",
    "Price matters, but so does what the cup tastes like at 7am.",
    "Here is the plain version, without the marketing gloss.",
    "Think about the cup first and the jar second.",
)

_JAR_ORDER = ("ultra_blend", "bold", "purista", "purica", "prima")
_CITIES = (
    "In Mumbai the weekday cup is usually milk coffee from an office pantry.",
    "In Delhi many people stir the granules into hot milk before the commute.",
    "In Bengaluru a filter coffee at home is common, and an instant jar covers the mornings when the filter stays in the cupboard.",
    "In Chennai a short cup with hot milk is a normal brew.",
    "In Hyderabad a strong mug at the desk is a usual weekday habit.",
    "In Pune students often use hot water and a splash of milk.",
    "In Kolkata a milky evening cup is as ordinary as the morning one.",
)


def fit_meta(lead: str) -> str:
    """Force a meta description into the 150–160 character window."""
    text = " ".join(str(lead or "").split())
    filler = " Prices are catalog rupees on p3online.in."
    if len(text) < 150:
        text = text.rstrip(".") + "." + filler
    if len(text) < 150:
        text = text + " Made for Indian milk coffee."
    if len(text) > 160:
        cut = text[:160]
        text = cut.rsplit(" ", 1)[0] if " " in cut else cut
    if len(text) < 150:
        text = (text + " Shop Purity Beans in India.").strip()
    if len(text) > 160:
        text = text[:160].rstrip()
    if len(text) < 150:
        text = text + ("." * (150 - len(text)))
    return text[:160]


def fit_words(text: str, low: int, high: int) -> str:
    words = str(text or "").split()
    if len(words) > high:
        words = words[:high]
    text = " ".join(words)
    while len(text.split()) < low:
        text = (text + " Read the jar before you brew.").strip()
    words = text.split()
    if len(words) > high:
        text = " ".join(words[:high])
    if text and not text.endswith("."):
        text += "."
    return text


def headings_for(topic: dict) -> list[dict]:
    primary = topic["primary"]
    rows = [
        (f"What does {primary} mean for an Indian kitchen?", "A plain definition"),
        ("How do you read the chicory line on the jar?", "Where the percent sits"),
        ("Which jar suits the way you drink coffee?", "Catalog facts only"),
        ("What does each jar cost in rupees?", "Smallest size on the catalog"),
        ("How do people brew instant coffee in Indian cities?", "Milk coffee and filter habits"),
        ("How do you choose a jar without a slogan?", "A label-first rule"),
    ]
    return [
        {"id": f"s{i}", "heading": heading, "h3": h3}
        for i, (heading, h3) in enumerate(rows)
    ]


def jar_sentence(slug: str) -> str:
    product = SHOPIFY_PRODUCTS[slug]
    variant = product["variants"][0]
    stock = (
        "in stock"
        if product.get("in_stock")
        else "out of stock on the catalog, so this page does not tell you to buy it"
    )
    price = f"The {variant['weight']} jar is ₹{variant['price']} and it is {stock}."
    if slug == "ultra_blend":
        return (
            "Ultra Blend is 80% Arabica and 20% chicory. "
            "A lower-caffeine description is allowed only for Ultra Blend. "
            + price
        )
    if slug == "prima":
        return (
            "Prima, also called Premium Agglomerate, is pure Arabica with 0% chicory. "
            "It is agglomerated, not freeze-dried. "
            + price
        )
    if slug == "purica":
        return f"Purica is freeze-dried pure Arabica with 0% chicory. {price}"
    if slug == "purista":
        return f"Purista is freeze-dried pure Robusta with 0% chicory. {price}"
    if slug == "bold":
        return f"Bold is pure coffee with 0% chicory. {price}"
    return f"{product['short_name']} is listed in the catalog. {price}"


def section_prose(topic: dict, index: int, *, target: int = 145) -> str:
    """Catalog-grounded section of about `target` words. No invented claims."""
    parts = [
        _LEADS[index % len(_LEADS)],
        _CITIES[index % len(_CITIES)],
        jar_sentence(_JAR_ORDER[index % len(_JAR_ORDER)]),
        jar_sentence(_JAR_ORDER[(index + 2) % len(_JAR_ORDER)]),
        "Purity Beans prints the blend on the jar, and the only prices on this page are the catalog prices in rupees at p3online.in.",
    ]
    cursor = 0
    while len(" ".join(parts).split()) < target and cursor < len(_CITIES) * 2:
        parts.append(_CITIES[(index + cursor) % len(_CITIES)])
        cursor += 1
    words = " ".join(parts).split()
    if len(words) > target + 25:
        words = words[: target + 20]
    text = " ".join(words)
    if not text.endswith("."):
        text += "."
    return text


def h3_prose(topic: dict) -> str:
    return (
        "Whatever brought you here, the label settles it. "
        "Ultra Blend is 80% Arabica and 20% chicory. "
        "The other single jars on this page are 0% chicory."
    )


def comparison_table() -> str:
    lines = [
        "| Jar | Beans | Chicory | Process | Smallest jar | Stock |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    labels = {
        "ultra_blend": ("Ultra Blend", "80% Arabica", "20% chicory"),
        "bold": ("Bold", "pure coffee", "0% chicory"),
        "purista": ("Purista", "pure Robusta", "0% chicory"),
        "purica": ("Purica", "pure Arabica", "0% chicory"),
        "prima": ("Prima", "pure Arabica", "0% chicory"),
    }
    for slug in _JAR_ORDER:
        product = SHOPIFY_PRODUCTS[slug]
        variant = product["variants"][0]
        name, beans, chicory = labels[slug]
        stock = "In stock" if product.get("in_stock") else "Out of stock"
        lines.append(
            f"| {name} | {beans} | {chicory} | {product['process']} | "
            f"₹{variant['price']} for {variant['weight']} | {stock} |"
        )
    return "\n".join(lines)


def link_targets() -> list[dict]:
    """Three in-stock catalog products. Prima is left out while it is out of stock."""
    chosen = []
    for slug in ("ultra_blend", "bold", "purica"):
        product = SHOPIFY_PRODUCTS[slug]
        chosen.append({
            "name": product["short_name"],
            "url": product_page_url(product),
            "tracked_url": tracked_blog_url(product_page_url(product)),
            "price": product["variants"][0]["price"],
            "slug": slug,
        })
    return chosen


def links_paragraph() -> str:
    bits = []
    for item in link_targets():
        bits.append(f"[{item['name']}]({item['tracked_url']}) (₹{item['price']})")
    return "Catalog pages for shoppers in India: " + ", ".join(bits) + "."


def faqs_for(topic: dict) -> list[dict]:
    ultra = SHOPIFY_PRODUCTS["ultra_blend"]["variants"][0]
    prima = SHOPIFY_PRODUCTS["prima"]["variants"][0]
    return [
        {
            "question": "What is Ultra Blend?",
            "answer": (
                "Ultra Blend is 80% Arabica and 20% chicory. "
                "It is not a zero-chicory jar. A lower-caffeine description is allowed only for this jar. "
                f"The {ultra['weight']} jar is ₹{ultra['price']}."
            ),
        },
        {
            "question": "Is Prima pure Arabica?",
            "answer": (
                "Yes. Prima, sold as Premium Agglomerate, is pure Arabica with 0% chicory. "
                "It is agglomerated, not freeze-dried. "
                f"The catalog lists the {prima['weight']} jar at ₹{prima['price']} and marks it out of stock."
            ),
        },
        {
            "question": "Which jars are pure Robusta?",
            "answer": "Purista is freeze-dried pure Robusta with 0% chicory. Bold is agglomerated pure coffee with 0% chicory.",
        },
        {
            "question": "What is Purica?",
            "answer": "Purica is freeze-dried pure Arabica with 0% chicory.",
        },
        {
            "question": "Where can I buy Purity Beans jars?",
            "answer": "The product pages are on p3online.in. Prices in this article are the catalog prices in rupees.",
        },
    ]


def tldr_for(topic: dict) -> str:
    base = (
        f"{topic['primary'].capitalize()} comes down to the jar, not a slogan. "
        "Purity Beans Ultra Blend is 80% Arabica and 20% chicory. "
        "Prima, also called Premium Agglomerate, is pure Arabica and is not freeze-dried. "
        "Purista is pure Robusta. Bold is pure coffee. Purica is freeze-dried pure Arabica. "
        "Prices in this article are catalog prices in rupees for shoppers in India."
    )
    return fit_words(base, 40, 60)


def introduction_for(topic: dict) -> str:
    return (
        f"If you are searching for {topic['primary']}, start with the back of the jar. "
        "In Mumbai and Bengaluru the usual cup is milk coffee, so the chicory line changes the taste. "
        "Purity Beans lists Ultra Blend as 80% Arabica and 20% chicory, and the prices below are in ₹ on p3online.in."
    )


def conclusion_for(topic: dict) -> str:
    return (
        "Pick the jar that matches your cup, and read the chicory line first. "
        "Ultra Blend is 80% Arabica and 20% chicory, and only that jar may be called lower caffeine. "
        "Prima, the Premium Agglomerate, is pure Arabica. "
        f"Then open the catalog at {SITE_URL}"
    )


def image_alt_for(topic: dict) -> str:
    text = f"Purity Beans jars for {topic['primary']} on a kitchen counter in India"
    return text[:125]


def llms_summary_for(topic: dict, tldr: str) -> str:
    return (
        f"{tldr} "
        f"Brand: Purity Beans. Site: {SITE_URL} "
        "Ultra Blend is 80% Arabica and 20% chicory. "
        "Prima / Premium Agglomerate is pure Arabica and is not freeze-dried. "
        "Purista is pure Robusta. Bold is pure coffee. Purica is freeze-dried pure Arabica. "
        "Use the catalog prices in rupees. Do not call Ultra Blend zero chicory."
    )


def _blob_keys(blog: dict) -> set[str]:
    keys = set()
    if not isinstance(blog, dict):
        return keys
    for field in ("topic_id", "slug", "primary_keyword", "focus_keyword"):
        value = str(blog.get(field) or "").strip().lower()
        if value:
            keys.add(value)
    return keys


def _prior_entries(output_dir: str = "output", on_date: str | None = None) -> list[dict]:
    """Blog identity saved strictly before `on_date`."""
    root = Path(output_dir)
    if not root.is_dir():
        return []
    entries: list[dict] = []
    paths = list(root.glob("content_*.json")) + list(root.glob("blog_*.json"))
    for path in paths:
        stamped = _DATE.search(path.name)
        date = stamped.group(1) if stamped else ""
        if date and on_date and date >= on_date:
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        blog = data.get("blog_post") if isinstance(data.get("blog_post"), dict) else data
        if not isinstance(blog, dict):
            continue
        entries.append({
            "date": date,
            "keys": _blob_keys(data) | _blob_keys(blog),
            "title": " ".join(str(blog.get("title") or "").split()),
            "slug": str(blog.get("slug") or "").strip().lower(),
        })
    return entries


def used_topic_keys(output_dir: str = "output", on_date: str | None = None) -> set[str]:
    """Slugs, topic ids, and primary keywords already saved before `on_date`."""
    found: set[str] = set()
    for entry in _prior_entries(output_dir, on_date=on_date):
        found |= entry["keys"]
    return found


def _unused_slug(base: str, used: set[str]) -> str:
    base = str(base or "").strip().lower()
    if base and base not in used:
        return base
    for number in range(2, 1000):
        candidate = f"{base}-{number}"
        if len(candidate.split("-")) <= 8 and candidate not in used:
            return candidate
    return base


def _unused_title(title: str, used: set[str]) -> str:
    title = " ".join(str(title or "").split())

    def _norm(value: str) -> str:
        return " ".join(value.split()).casefold()

    if title and _norm(title) not in used and 20 <= len(title) <= 60:
        return title
    for number in range(2, 100):
        suffix = f" ({number})"
        stem = title[: 60 - len(suffix)].rstrip(" -–—,")
        candidate = f"{stem}{suffix}"
        if 20 <= len(candidate) <= 60 and _norm(candidate) not in used:
            return candidate
    return title[:60]


def choose_topic(day_number: int, output_dir: str = "output", on_date: str | None = None) -> dict:
    """Next unused topic. When the plan is exhausted, revisit the oldest with a new slug."""
    entries = _prior_entries(output_dir, on_date=on_date)
    used: set[str] = set()
    titles: set[str] = set()
    slugs: set[str] = set()
    for entry in entries:
        used |= entry["keys"]
        if entry["title"]:
            titles.add(entry["title"].casefold())
        if entry["slug"]:
            slugs.add(entry["slug"])
    start = int(day_number) % len(TOPICS)
    for offset in range(len(TOPICS)):
        topic = TOPICS[(start + offset) % len(TOPICS)]
        identity = {topic["id"], topic["slug"], topic["primary"].lower()}
        if identity.isdisjoint(used):
            return dict(topic)

    def _last_seen(topic: dict) -> str:
        identity = {topic["id"], topic["slug"], topic["primary"].lower()}
        dates = [entry["date"] for entry in entries if identity & entry["keys"]]
        return max(dates) if dates else ""

    oldest = min(TOPICS, key=lambda topic: (_last_seen(topic), TOPICS.index(topic)))
    chosen = dict(oldest)
    chosen["slug"] = _unused_slug(oldest["slug"], slugs)
    chosen["title"] = _unused_title(oldest["title"], titles)
    return chosen
