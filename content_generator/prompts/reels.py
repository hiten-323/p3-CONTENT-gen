"""Reel prompt builder — full publish-ready Instagram Reel asset."""

from content_generator.core import price_truth as _PT

from content_generator.prompts.brand import brand_block

from content_generator.rotation import WEBSITE_URL, get_todays_viral_idea, get_todays_hook



HASHTAG_SET = "#PurityBeans #InstantCoffee #CoffeeLabel"

REEL_FORMAT_RULES = """
REELS FORMAT (STRICT):
- Hook lands in the first 1-2 seconds (max 12 words). Never reuse "I read the label so you don't have to".
- Tight pacing; burned-in captions on every frame; a strong cover/thumbnail.
- Single clear CTA (save or shop). NEVER use an Instagram handle or "Follow @...".
- 3-5 hashtags only, always including #PurityBeans. No hashtag dumps.
- Cinematic, real product footage only. Every reel must be distinct from recent ones.
- Never write bean/beans (except the brand name Purity Beans). No unverified prices or per-cup ranges.
- The only verified per-cup figure is retail Ultra Blend 100g at Rs 309 for at least 66 cups (about Rs 5 a cup), and only when Ultra Blend is named.
- Mention Purity Beans. Use "pure" only for Bold, Purica, Purista, Prima; never call Ultra Blend pure.
"""





def build(reel_id: str, arch: tuple, time_slot: str,

          hashtag_key: str, avoid: str, day: int = 0) -> str:

    viral_idea = get_todays_viral_idea(day)

    suggested_hook = get_todays_hook(day)

    from content_generator.core.product_truth import (

        HONEST_FOLLOW_CTA, PURE_JAR_FOLLOW_CTA, name_contains_chicory,
        ultra_blend_feature_prompt,

    )

    from content_generator.rotation import PRODUCTS, pick

    featured = str(pick(PRODUCTS, day))

    if name_contains_chicory(featured):

        follow_spoken = "Save this for your next brew. Ultra Blend is 80% Arabica and 20% chicory."

        villain_spoken = "Ultra Blend is 80% Arabica and 20% chicory, a smooth milk coffee."

        featured_rule = (

            f"FEATURED JAR TODAY: {featured}. It contains chicory. "

            "Do not attack chicory, roasted root, or filler. "

            "Do not say zero chicory, no chicory, or never drink roasted root. "

            "Ultra Blend is 80% Arabica and 20% chicory. Smooth milk coffee and lower caffeine are allowed."

        )

    else:

        follow_spoken = "Save this for your next brew."

        villain_spoken = "Name the everyday brewing mistake precisely — boiling water, a wet spoon, an open lid"

        featured_rule = (

            f"FEATURED JAR TODAY: {featured}. Praise it on its own merits (process, taste, glass jar). "

            "Do not attack chicory and never compare zero-chicory jars with Ultra Blend."

        )




    featured_rule = (featured_rule + "\n\n" + ultra_blend_feature_prompt(featured)).strip()

    prompt = f"""{brand_block()}\n\n{REEL_FORMAT_RULES}



Generate ONE complete publish-ready Instagram Reel for Purity Beans. Return a single JSON object.



{avoid}



REEL ID: {reel_id} | TIME SLOT: {time_slot}

HOOK ARCHETYPE: [{arch[0]}] — {arch[1]}

TODAY'S VIRAL CONTENT ANGLE: {viral_idea}

SUGGESTED OPENING HOOK: "{suggested_hook}" (adapt or improve — do not copy verbatim)



SUBJECT TEST (mandatory before writing):

Ask: Is this something urban Indian coffee drinkers are curious about but nobody is explaining simply?

If yes → proceed. If no → reframe the angle until it passes.

The best hooks cannot save a topic nobody cares about.



PSYCHOLOGY REQUIREMENT:

Pick ONE primary frame from the PSYCHOLOGY FRAMES list above.

Put its id in "psychology_frame". The frame must drive the hook, the spoken arc, and the share/save triggers.

Jar facts support the frame — they are not the frame. Bold, Purista, Purica, and Prima are pure coffee. Ultra Blend is 80% Arabica and 20% chicory. Never apply the pure coffee line to Ultra Blend. Per-cup price: only for Ultra Blend, {_PT.cup_phrase()}. Give no per-cup figure for other jars.

{featured_rule}



ABSOLUTE RULES:

- NEVER invent statistics or percentages

- NEVER make medical claims

- NEVER use generic AI language

- Caption MUST be 40-90 words, with 3-5 hashtags

- Brand name 'Purity Beans' MUST appear in caption

- Website '{WEBSITE_URL}' MUST appear in caption and CTA

- comment_trigger, save_trigger, share_trigger, ai_image_hook_prompt, ai_video_motion_prompt, psychology_frame are MANDATORY fields

- frames MUST contain at least 5 objects. Each object needs both on_screen and spoken. Four scenes is invalid and will not be published.



{{

  "id": "{reel_id}",

  "psychology_frame": "one of: revelation | clean_label | ritual | sensory | social_currency | accessible_premium | certainty",

  "hook_archetype": "{arch[0]}",

  "hook_text": "4 WORDS MAX ALL CAPS — stops the scroll instantly",

  "hook_options": [

    "12 alternate opening lines across 4 distinct modes (3 of each, output as a flat list):",

    "1-3. Tension (immediate friction/conflict, e.g. 'Turn the jar around before you buy it.')",

    "4-6. Counterintuitive Claim (contrarian truth, e.g. 'Why premium pure coffee is actually cheaper.')",

    "7-9. Exact Feeling (names a specific person's exact feeling, e.g. 'You're tired of starting your day with a bitter, muddy-tasting cup.')",

    "10-12. Open Loop (opens a curiosity loop, e.g. 'The line under the word coffee is the one that matters.')"

  ],

  "hook_spoken": "First 3 spoken words — mid-action, never Hey guys. MUST NOT repeat hook_text word-for-word: the on-screen line and the spoken line do different jobs. On-screen is what they READ in silence; spoken is what they HEAR. Together they should say more than either alone.",

  "hook_text_overlay": "The on-screen hook — 4-6 words, different wording from hook_spoken",

  "frames": [

    {{"on_screen": "4 WORDS MAX ALL CAPS", "spoken": "Open on a specific surprising moment. Never 'Most people never' or 'Most people don't'."}},

    {{"on_screen": "THE STAKES", "spoken": "Tension: what goes wrong if they keep doing the usual thing. Specific, not statistical."}},

    {{"on_screen": "THE TURN", "spoken": "The unexpected turn. Contrarian, concrete, still unresolved."}},

    {{"on_screen": "THE PAYOFF", "spoken": "Settle the hook BEFORE the product line. {villain_spoken}"}},

    {{"on_screen": "PURITY BEANS FIX", "spoken": "Payoff, then the jar: Bold, Purista, Purica, and Prima are pure coffee. Ultra Blend is a smooth 80% Arabica, 20% chicory milk coffee."}},

    {{"on_screen": "SAVE THIS", "spoken": "{follow_spoken}"}}

  ],

  "loop_note": "One sentence: how the last frame connects back to frame 1 for infinite loop",

  "alt_hook": "A/B option — 4 words, completely different archetype",

  "caption": "HOOK LINE (stops scroll, max 12 words).\\n\\nShort story or insight that coffee lovers relate to. Introduce Purity Beans naturally — not as an ad. Explain why real coffee drinkers should care. Mention: Bold, Purista, Purica, and Prima are pure coffee. Ultra Blend is a smooth 80% Arabica, 20% chicory milk coffee. Available at {WEBSITE_URL}\\n\\nSave this for your next brew. Shop {WEBSITE_URL}",

  "cta": "Save this for your next brew. Explore the jars at {WEBSITE_URL}",

  "comment_trigger": "How do you take your morning cup, black or with milk?",

  "save_trigger": "Save this before your next grocery run so you never buy the wrong coffee again.",

  "share_trigger": "Share with someone who starts every morning with coffee — they deserve to know.",

  "seo_keywords": ["premium instant coffee", "gourmet instant coffee", "freeze dried coffee", "agglomerated coffee", "coffee without preservatives", "instant coffee", "Purity Beans instant coffee", "coffee lovers india", "instant coffee brand india"],

  "hashtags": "{HASHTAG_SET}",

  "visual_direction": "Shot type. Lighting. Motion. Colour grade. Dark marble surfaces, warm amber light, Purity Beans jar prominent.",

  "music_vibe": "Tempo, instrument, mood — matches the emotional arc",

  "whatsapp_forward": "30-40 words. Indian voice. Sounds like a friend forwarding, not a brand broadcasting.",

  "ai_image_hook_prompt": "A detailed, paste-ready image generation prompt for Nano Banana Pro or GPT Image 2. MUST include: vertical 9:16 format, photographic (never 'render'), 85mm f/1.8, shallow depth of field, dark cinematic background, warm amber/gold accent light on Purity Beans jar, a human in frame (human anchor). REALISM INGREDIENTS required in the prompt text: visible skin pores, flyaway hairs, fabric wrinkles, one light source with correct shadow direction, contact shadow under the jar, environment reflections on glass, one lived-in detail (droplet, smudge, scattered granules), subject slightly off-center, natural grain. BANNED words: perfect, flawless, stunning, 3D, render, CGI, illustration. This is the STILL FRAME the reel opens on. 80-120 words.",

  "ai_video_motion_prompt": "A paste-ready motion prompt for Seedance 2.0 or Veo. Describes ONLY the motion added to the still frame. Rules: the person stays calm but BREATHES (chest movement, micro blinks). The Purity Beans jar stays steady. Background elements move with real physics (steam disperses, liquid has weight, particles fall not float). Camera: slow steady push-in or locked-off, 24fps film feel. Faces stay stable — no morphing. 40-60 words.",

  "thumbnail_options": [

    {{"concept": "3 different thumbnail concepts for this reel. Each: a one-line visual concept + a paste-ready image prompt (9:16, photographic, realism rules apply, NO text in image). Vary the psychological angle: one shock-based, one curiosity-based, one product-hero.", "image_prompt": "...", "predicted_ctr_reason": "one sentence: why this stops the scroll in a 2cm feed tile"}}

  ]

}}"""

    from content_generator.prompts.piece_craft import craft_block
    return prompt + "\n\n" + craft_block("reel_1")
