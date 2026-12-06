# Writing a good prmopt

> Story-specific passages in this file were removed or replaced with bracketed placeholders.

This document will teach you how to write good prompts.

## Preamble

But before we start, there's one CRITICAL rule.

> NEVER WRITE MORE THAN ONE PROMPT IN ONE GO.

Prompts are _hard_. They require a lot of thought and _careful crafting_.
It may seem simple on the surface, but the formula is actually quite dense and punishing.

It's the equivalent of asking an AI agent: "Write me a cohesive, fun, exciting 800 page novel in one-go without stopping. Do not make mistakes." You know that if someone does that, the novel will start out okay, but as the _context gets longer_ and further along we get, the more generic pattern-matched AI slop we'll get.

It's the same here.

So always. When writing a _prompt_, EVEN IF you already have a good idea of what you are generally going to write about:

Take the idea -> Sit on it -> Work through how you're going to translate that idea to a prompt, and what makes prompt work -> write the prompt -> STOP and review it yourself once -> and only _then_ move on to the next thing, whether that's generating it right away or writing a second prompt.

## Prompt-writing guidelines for Moody and Krea 2

Krea 2 is a text-to-image diffusion model released in 2026.
Moody is the version this repo currently uses -- it is a [description removed] custom checkpoint on top of base Krea 2. We do not use the 'turbo' verison of Krea 2.

The Krea 2 authors are quite explicit in prompting guidelines:

"We recommend users to use natural language prompts to generate images. Long detailed prompts yield best results, but the model is capable of generating high quality images with minimal prompt engineering."

Long, natural-language prompts are the way to go. We are not using 2022 Stable Diffusion style keywords and commas.

To give you a _very early rough sense_ on the types of prmopts that work, here are a few examples from the official Krea 2 Github Repository itself. Note how they are all differing in detail or scope or composition, but achieve the same goal:

- A tiny figure and a small white dog sit side-by-side in the deep green shadow of a massive tree on a sloping grassy hill. The enormous tree canopy dominates the upper composition, textured with thousands of stippled, light blue and yellow dabs representing leaves. A sharp diagonal line divides the vibrant, sunlit yellow-green grass in the foreground from the dark shade sheltering the pair. The stylized, painterly landscape features flattened perspective, visible brushstrokes, and intense color contrast.
- A tiny, russet-brown harvest mouse clings to a slender diagonal branch amid vibrant green lobed leaves and small round buds. The mouse has soft textured fur, glossy black eyes, a pink nose, fine whiskers, and delicate pink paws firmly gripping the wood. In this macro photograph, an extremely shallow depth of field sharply focuses on the animal's face. The deep green background dissolves into a smooth, creamy bokeh, illuminated by soft, diffused natural lighting that highlights the intricate details of the fur and foliage.
- A surreal retro-futuristic space scene features liquid chrome forming an abstract face merging with a glowing planetary horizon. The foreground is dominated by swirling, highly reflective metallic fluid that distorts into a stylized, melting facial profile with deep shadows and bright silver highlights. This undulating chrome form rests against the curved, atmospheric edge of a massive planet bathed in a soft electric blue and purple glow. Above the primary planet, a smaller eclipsed celestial sphere sits in the upper center, crowned by a sharp, cross-shaped starburst flare. Two additional radiant flares burst from the left and right edges of the horizon. Set against a deep black starfield, the artwork employs a vintage 1980s airbrush aesthetic with smooth gradients, ethereal lighting, and high-contrast metallic rendering.
- extreme close-up of a woman's face partially obscured by tousled dark brown hair, soft parted lips, smooth skin on lower cheek and jawline, stray hair strands falling loosely across the nose, deep moody shadows enveloping the left frame, cinematic warm lighting, delicate highlights on the mouth, muted earthy color palette, sepia-toned warmth, intimate portrait photography, macro lens, shallow depth of field, distinct film grain texture, vintage atmospheric aesthetic

Note how various different prompt patterns work. Since natural language is decoded by Qwen, what matters is describing the scene _clearly_ rather than using a certain set of magic words.

For our workflow specifically, here are the GENERAL prompting rules you should use:

## Prompting Rules in flux-lora-runpod

This section is dense.

When reviewing your written prompt, I recommend going through these bullets _one by one at a time again_, since small details are easy to mess and may result in catastrophic errors.

- Write your prompt as one paragraph, not bullets. Avoid run-on sentences, and use natural English.
- Group subjects with your their own attributes and actions.
- Use grounded phrasing for poses, interactions, and spacial layout. [Example removed.] Adapt this to your own prompt and scenario.
- WATCH OUT FOR TRIGGER WORDS. Specifically, do NOT confuse your 'goals and references' with actual output text that go in the prompt. For example, say you want a photo that is decorated 'like a cute manga', with stickers and hearts and emojis. Your job is to _take that idea_ and think: "what does manga-style actually mean?". You may break it down as little 'action-lines' on the perimeter of the target. Perhaps bright pastel colors. And cute stickers bolted on to the corners. That is what goes in your prompt. On the other hand, if you write 'like a cute manga' directly into the prompt, the result you will get will _no longer be photo-realistic; it will be a 2D manga_. This pattern _generalizes_ to a lot of different patterns. [A second example removed.]
- Make sure the scene you are describing is possible to geometrically recreate. Let me explain. We had many instances where an LLM wrote a prompt that sounded clever and very detailed. They might say something like "...woman sitting sideways on the edge of a hot bath crossing her legs". But this can be interpreted in _so many different ways_, leading the image model to improvise. For example, what does 'sitting sideways' mean? Does that mean her butt is on the bath but her body is turned? Or is she literally perpendicular to the perimeter of the bath? Similarly, what is a 'hot bath'? Is it a tub? Or a natural hot-spring style enclosement? Is the bath level with the ground, below, or above? For instance, if we mentioned the woman "is sitting on the edge of a white bathtub, facing directly at the camera with her leggs crossed" that is very clear. There is only one real way to picture it. But with that _ambiguity in geometry_, the generations become more and more 'broken' because the model tries to compensate. Here is a more subtle, and more fatal example. The prompt-writing model may want to generate an image of our character walking into the apartment. The prompt writer wants to be descriptive. It knows the character's apartment # is 319, and that she lives in an old brick apartment building. So it writes something like that: "Japanese girl entering her apartment... old brick apartment something... apartment #319.." and so on. But if you stop and think, this geometry is incoherent. First, if the photo is supposed to _be of the woman_, then the camera is likely going to be looking at her face. Unless we specifically specifiy this photo was taken from the outside, on a side-profile view as she is about to walk in the door... we'll likely get a head-on photo of the woman as she enters her apartment. Worse, in a photo where the camera is indoors, and the main subject is walking into the apartment from outside, how do we show the "Unit #319" placard from _inside the home_? We can't. So the model will either do something weird like making the photo some strange indoor/outdoor hybrid, or just smack a "#319' placard indoors on the door... which makes the photo unrealistic. Lastly, the 'brick apartment' will confuse the model too. It was in the prompt, so the image model will want to generate it. And while apartments are made of bricks... you can't tell from the inside. Your room likely is plastered with regular drywall. So then the model is choose: should I ignore the brick, or should I make this a weird apartment where the indoor walls are made of bricks? And you know the answer on what it will choose. All in all, these 'helpful details' meant to add color to the image ends up producing a "head-on shot of a woman walking in through a door where the photo is somehow simultaneously indoors and outdoors, and she lives in a unit that has bricks for indoor walls and her #319 placard sits above her microwave". Which is not what we want. So take this lesson as you will. Read your own prompt. Ask yourself: "Do any of these details contradict each other? Am I adding certain phrases that 'help me understand the context but shouldn't be in the actual prompt?' (like the brick apartment, etc)."
- Make sure the photo is doing one thing and one thing only. Do not ask for an image of "a woman walking in with high-heels and about to trip as the microwave and...." The best rule-of-thumb: One photo = One idea. "Woman walking into her apartment." "Man slouched in his chair crying". And so on. EVEN IF you want to show a lot, the more central, competing ideas you try to cram in, the worse it will get.
- If your image should display actual _text_ and words, put it around quotation marks in the prompt. Avoid trying to make very detailed and precise layouts of text as well: for example, the model is great at illustrating a generic 'video game scren' on the monitor; if you try to specify every inventory layout and rows of visible items, it will fail. Understand the imprecision and deal with it.
- Your prompt should not exceed 400 words. Expect most prompts to end up around 250-350 words.

## The anatomy of a good prompt

The simplest way to understand a good prompt is to try to mimic the example prompts above while running the failure-mode tests mentioned in the previous section.

But more specifically, this is a recipe you can use.

Start out by describing what is the big picture in the image.
If it's a woman walking her dog in the park, start with "A 21 year old Japanese woman is walking her dog in the park". This is the 'thumbnail test'. If someone saw the thumbnail of your image, what would they say? [A second example removed.] The rest can add the details and geometry, but we should be able to know what the photo is about from just the first sentence.
If you are looking for a simple realistic photo, do not use terms like 'photo-realistic' or 'photograph' or 'high-quality'. Just describe the _thing_ - the photorealistic high-quality photo _is_ the default. On the other hand, if you are trying to make a special medium like a polaroid image, start off with that: "A polaroid image of..."

Then describe the subject in detail. Age, gender, nationality if applies -- as well as clothing, body shape, and more. Respect the previous section's advice of "group attributes with the subject it describes". The more detailed you are, the less 'generic AI girl' you will get. Two key descriptions that matter ALWAYS are gaze and expression. Let's start with expression. If you do not specify the expression in detail (or, independently or together, what the eyes/brows/etc are doing), the character will likely have an empty AI-looking expression. Whenever possible, include an expression that is more than just 'happy' or 'excited'. Then we have gaze. Make sure you describe where she is looking - if at all - so you do not get a soul-less stare into an empty direction.

After the subject itself, be exceptionally clear about the actual _scene_. [Two examples removed.] Again: _help the generation by describing limbs where needed_.

The next is the background. And counterintuitively, you can spend less time and effort on the background than you think. First, AI is terrible with detailed backgroudns. You can spend 5 sentences describing this marvelous statue and gold-tiled floor, but stochastic generations will give you a different statue and different tile everytime, making it a waste of time. So for the **background specifically**, prefer more general terms like 'old apartment' or 'fancy luxury hotel lobby' rather than going through the effort of describing the locations and positions of every single chair and microwave.

Lighting and camera are next. This is what separates a 'regular photo' from a masterpiece. Describe what the lighting source is coming from. Is it just 'bright overhead lights'? A ray of sunlight through the window? Dark room lit up dimly from neon signs? What colors are the lights? Similarly, _what is the camera angle_? This is hugely important. The model is surprisingly good at taking instructions like '.. from 1 meter away' or '...at 15 degrees angle' as long as you specify. At the minimum, you should include phrases like "head-on" or "side profile-view" or similar.

Last but not least, decide any stylistic details or crucial props. Whether it's ornaments, cute stickers, some kind of post-editing mock, take the remainder of the prompt to write out those details.
