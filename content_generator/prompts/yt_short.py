"""YouTube Shorts prompt — full publish-ready asset."""

import json



from content_generator.prompts.brand import brand_block

from content_generator.rotation import COMMERCIAL_EMOTIONS, WEBSITE_URL, get_todays_viral_idea



# Every scenes[] object. A missing key fails YoutubeShortSchema and burns a ladder attempt.

SCENE_FIELDS = ("scene", "type", "duration_s", "on_screen", "spoken", "visual_direction")



_SCENE_EXAMPLE = {

    "scene": 1,

    "type": "problem",

    "duration_s": 2,

    "on_screen": "READ THE JAR",

    "spoken": "The label says what the cup actually is.",

    "visual_direction": "Close-up of the jar label in warm light",

}





def scene_contract() -> str:

    """Hard scene schema for the generator and for ladder rewrites."""

    fields = ", ".join(SCENE_FIELDS)

    return (

        "REQUIRED SCENE FIELDS: every object in scenes MUST include all of these keys: "

        f"{fields}. Do not omit any of them. Do not leave any of them as an empty string. "

        "scene is an integer, duration_s is a number of seconds, and on_screen, spoken, "

        "and visual_direction are non-empty strings. "

        "TOP-LEVEL SHAPE: the Short is valid only with (hook, script, cta) or "

        "(product, tagline, and at least 5 scenes). The product field is named product, "

        "not featured_product. When you return scenes, tagline is required. "

        "Example of one complete scene object:\n"

        + json.dumps(_SCENE_EXAMPLE, indent=2)

    )





def build(product: str, day: int) -> str:

    emotion   = COMMERCIAL_EMOTIONS[day % len(COMMERCIAL_EMOTIONS)]

    companion = get_todays_viral_idea(day + 15)



    prompt = f"""{brand_block()}



Generate ONE complete publish-ready YouTube Shorts script for Purity Beans. Return a single JSON object.



PRODUCT: {product}

EMOTION ARC: {emotion[0]} — {emotion[1]}

TARGET DURATION: 20-40 seconds

COMPANION CONCEPT (shared with today's Instagram Story — the same vertical

video is posted to both): {companion}

IMPORTANT: This concept is deliberately DIFFERENT from today's Instagram Reels.

Do not reuse the reels' hooks or angles.



ABSOLUTE RULES:

- NEVER invent statistics

- NEVER make medical claims

- NEVER invent prices, stock, reviews, urgency, or metrics

- NEVER write a hundred-percent claim (no "100" followed by a percent sign), fresh, lab tested, single-origin, or any bean/beans wording except the brand name Purity Beans

- Hook must land in the first 1-2 seconds: scene 1 duration_s is 1 or 2; on_screen and spoken both carry the hook. Name a concrete jar, clock time, or label contradiction. Never open with Most people / Did you know / What if I told you / In this video

- 'Purity Beans' MUST appear in spoken script (payoff or CTA scene) AND in the description

- '{WEBSITE_URL}' MUST appear in the description only. Do not put any URL in the cta field or spoken lines. The publisher adds the tracked shop link to the description. The cta field is the spoken Subscribe cue only. Never write Follow @purepantryprovisions or any Instagram handle

- CTA spoken line is a Subscribe cue (Subscribe for the next coffee truth). The shop link lives only in the description and is tagged by the publisher

- Title: max 60 characters, searchable, include #Shorts. Description: Purity Beans, the shop URL, at most 3 hashtags plus #Shorts / #PurityBeans

- Never paste instruction text, schema labels, or placeholders into hook, title, or description

- scenes.on_screen = text displayed on screen only (max 4 words per scene). Every scene has on_screen text

- scenes.spoken = voiceover only, no production notes

- visual_direction is cinematic: a real camera move on a real jar, pour, steam, or label in hand — not a typography card, poster, or talking-head stock clip

- Bold is agglomerated pure coffee. You must not call Bold freeze-dried. Purica and Purista are freeze-dried. Prima is agglomerated. Do not name a process for Ultra Blend. Ultra Blend is an 80/20 coffee and chicory milk coffee — never call it pure. Never write the word fully.



{scene_contract()}



{{

  "product": "{product}",

  "tagline": "A new ad tagline — max 6 words — NOT the brand tagline",

  "emotion_arc": "{emotion[0]}",

  "hook": "Specific surprising awe hook — max 10 words. Name a concrete jar, clock time, or contradiction. Never open with Most people never / Most people don't / Did you know.",

  "scenes": [

    {{"scene": 1, "type": "problem",   "duration_s": 2, "on_screen": "4 WORDS MAX — one specific moment", "spoken": "8-12 words — the problem, with stakes, no product mention", "visual_direction": "Specific shot the viewer recognises"}},

    {{"scene": 2, "type": "tension",   "duration_s": 5, "on_screen": "4 WORDS MAX — the stakes rise", "spoken": "8-12 words — what goes wrong if they keep doing it", "visual_direction": "The tension, closer, not a product dump"}},

    {{"scene": 3, "type": "turn",      "duration_s": 6, "on_screen": "4 WORDS MAX — the unexpected turn", "spoken": "8-12 words — the fact they did not expect", "visual_direction": "The turn: label, spoon, or cup, still tense"}},

    {{"scene": 4, "type": "payoff",    "duration_s": 7, "on_screen": "4 WORDS MAX — the hook settles", "spoken": "Pay off the hook before any CTA. Bold, Purista, Purica, and Prima are pure coffee. Ultra Blend is a smooth 80% Arabica, 20% chicory milk coffee.", "visual_direction": "The payoff, then the jar only after the answer is clear"}},

    {{"scene": 5, "type": "cta",       "duration_s": 5, "on_screen": "SUBSCRIBE FOR THE NEXT", "spoken": "Subscribe for the next coffee truth.", "visual_direction": "Hold the payoff image, subscribe cue last"}}

  ],

  "cta": "Subscribe for the next coffee truth.",

  "title": "YouTube Shorts title — max 60 chars, includes SEO keyword and #Shorts",

  "cover_text": "Cover/thumbnail text — max 4 words, complements (never repeats) the title",

  "description": "Purity Beans. Bold, Purista, Purica, and Prima are pure coffee. Ultra Blend is a smooth 80% Arabica, 20% chicory milk coffee. Purica is freeze-dried. Prima is Premium Agglomerate. Shop now: {WEBSITE_URL} #PurityBeans #InstantCoffee #PureCoffee #CoffeeIndia",

  "tags": ["purity beans", "premium instant coffee", "freeze dried coffee", "agglomerated coffee", "coffee without preservatives", "instant coffee india", "Purity Beans instant coffee", "gourmet instant coffee", "indian coffee brand"],

  "audio_direction": "Music bed genre + tempo + voiceover tone (Indian accent, gender, age). Sound design cues.",

  "edit_pacing": "Cut timing per scene — tension scenes cut faster, hold the payoff before the CTA"

}}"""

    from content_generator.core.youtube_agent import prompt_block as _yt_agent_block
    from content_generator.prompts.piece_craft import craft_block
    return prompt + "\n\n" + _yt_agent_block(product) + "\n\n" + craft_block("yt_short")
