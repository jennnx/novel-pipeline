> Story-specific passages in this file were removed or replaced with bracketed placeholders.

## Summary

KiraPop is a made-up shorthand term that describes a specific image aesthetic.
This aesthetic feels as if someone took an existing image, then combined Photoshop and Hand-drawn vectors to make the image cute and over-the-top, in a kawaii style.

Its key defining features are:

- One key light source that adds dramatic lighting to the scene. This could be a ray of morning light through the window, a halogen lamp in the top right corner that lights up the dim room, neon signs in certain ways, a reflection off of the pool.. what have you.
- What we call 'ornaments/embellishments' densely present throughout the image.

## Ornaments

An Ornament (or Embellishment) is a graphic/drawing/sticker/patch/emoticon, usually in a cute pastel color in a shade that matches the theme of the image, that are added on top of the image. The best way to think of it is if "A Japanese girl has a photo she wants to make super cute, so she draws some lines, adds some stickers, recolors or add accent marks, little triple ticks or other types of "kawaii-style _ornaments_" to make the image feel cuter and over-the-top.

We care about two things: inter-diversity of ornaments, and intra-diversity of ornaments

### Inter-diversity

Simply put: No two images should contain the _exact same catalogue of ornaments_. This is especially important for AI models. Say the user really liked an image which had "pastel hearts", "little cat-shaped speech bubbles", and "flowing ribbons" as its KiraPop ornament.

A common failure mode is for the AI to repeat this pattern everywhere.

- On a photo of a guy eating at a ramen shop
- On a photo of a woman during a run
- On a photo of a girl taking a selfie in the photobooth

There are infinitely many ornaments we can choose from. We should ensure that while individual ornaments may be repeated across images, we never have an identical set because 'it works well'.

### Intra-diversity

This is the more significant one.

_Within_ a KiraPop image, you should have a minimum of three distinct ornament types. Let me explain.

When generating a KiraPop style image of a woman baking, some models might just put a few croissant stickers here and there and call it a day. This lacks _intra-diversity_. The photo may have 8 different croissant stickers, but the only embellishment type then becomes "stickers of bread". Changing some into baguettes doesn't solve the issue. Neither does changing some breads to mixing bowls.

There are a few main types of KiraPop ornaments, and every image should aim to have an embellishment from every category:

1. Long lines and anchors

This refers to fluid line or line-adjacent ornaments that span major areas of the image. Think of it as "a ribbon that goes from the bottom left to the top right of the image". Or "geometric curves of neon spiraling along the borders". Or "A bright white arc that makes a half-moon shape above the character's head, from the left edge to the right". Note the line _itself_ could have embellishments; you could have an image with a ribbon that spans the image, and a similar one where the ribbon also has sparkles that follow along the adjacent path. Both would work.

2. Perimeters and ticks

This refers to ornaments that are placed around the perimeter/edges of the subject, usually a person or an object of focus. This can be a neon "cutout" of the person's sihllouete, a few manga-style "action-lines" that show that kind of "shuddering" effect on the hips and shoulders, a very VERY thin pastel color outlining the character's perimeter, or triple-line ticks (almost like sweat emoticon) that is placed next to the character's face. Cat whiskers would also be relevant here. So specifically: things placed near or around the character and its perimeter/edges.

3. Stickers

This is the easiest to understand. Think "Heart Icon" or "Croissant Icon" and so on. Like a real sticker of _a thing_ slapped on to the image.

4. Sparkles, hearts, and other small effects.

Unlike 'stickers' in the previous section which usually refers to 'one big thing' (or a few big things), this refers to more densely placed vectors, emojis, or icons. Think about a 'brush tool' in an editing software, where you hold it down and drag, and it leaves behind a trail of stars, hearts, clovers, or other cute shapes.

These 'small effects' should fill up a lot of the negative space in the photo -- it is what gives the 'over-the-top' feeling.

## A few important notes when using different types of ornaments.

1. First, be VERY careful of prompting. Words such as "kawaii" or "japanese-style" or "ornaments" and "photoshop" or "brush" are all _internal speak_, to help YOU understand what we're making. They (and other similar terms that may be incorrectly interpreted) should never be present in the prompt.
2. Be _extra cautious on the colors used per ornaments_. You have a few strategies here. You can go for tone-on-tone vibe, where you have a pink-themed room, and all your ornaments may take on different shades of pink/red/white. You may alternatively go for a tone-in-tone vibe, where you use different similar versions of grey, blue, turqoise, and others, to give a more varied vibe. Both strategies work, and what matters is that you have an actual intentional strategy, not which one you take.
3. Multiple types of a single category. Use this strategy as well when needed. For instance, you may have a neon cutout _and_ triple ticks together. You may have multiple different types of long geometric lines going across the image.
4. Pastel-kawaii. The _aesthetic_ we are going for was mentioned many times: like a Japanese girl decorating a cute journal. This means that our ornaments should likely take on pastel or pastel-adjacent colors (or light neons if needed), and the actual _depth_ of these ornaments should lean more 'cheap and casual' than 'luxury'. The image itself can still be refined and luxurious, but KiraPop remains the same. For example, take a Cherry sticker. We could make that cherry a luxurious, Dior like glossy cherry sticker. Alternatively, we can make it a more 'flat', and 'cute but cheap daiso-sticker-like' Cherry instead. Go for the latter, and be very careful that these terms like 'casual cherry' or 'daiso cheap' do not show up, and you rather take this idea and translate it correctly.
5. Adapting to the image. This is the last and biggest one. Recall earlier in the previous section we talked about Inter-Diversity. This is where we can pull the lever. Different images and their vibes call for different types of ornaments. On the most basic level, an image of a cat playing with a yarn ball may have stickers of fish, and 'small effects' showing up as little cat whiskers rather than hearts or stars. The lines and curves may be more playful and twisty like the yarn-ball, rather than long and elegant. On a total contrast, a picture of an elegant office lady walking down the hall may use stickers of lipsticks and purses, refined, gentle hearts and sparkles to show her 'aura', and long, continuous, elegant lines of ribbon spanning the image. These are just two simple exmaples. Your task is to take this and _adapt it_ to the version that creatively fits your image.

## Examples

Last but not least, here are two example KiraPop-style images that you can reference. Do not copy them, but study them and why they work. Also note how these prompts _still adhere to the general prompting guidelines from PROMPT.md_ as the source of truth, while adding KiraPop as a layer _on top of it_.

Office prompt
A stylish Korean woman in her mid-twenties stands in the polished lobby of a high-end office building. She has long black hair pulled into a sleek side ponytail, a composed slightly smug half-smile, and one eyebrow faintly raised. She wears a tailored white blouse [phrase removed], tucked into a fitted black pencil skirt and black heels, with one hand lightly resting on her hip. Cool overhead architectural lighting fills the space, with a soft warm key light from the front-left that gently highlights her face [phrase removed]. All the hand-drawn decorations borrow a clean teal-and-gold glow. The camera is positioned 1 meter from her, framing her from the waist up at eye level and facing her straight on. A long continuous teal-and-gold geometric swirl anchors the image, rising from the lower left past her body and ending in the upper right, always passing behind her where the lines intersect her form. Flat geometric stickers and soft gold accents occupy the empty space around her. Dense clusters of tiny teal sparkles follow the path of the swirl and scatter through the remaining open areas. A few short tapered gold ticks sit near her raised eyebrow and the corner of her smile, placed next to her face rather than on top of it. A thin teal-and-gold outline traces her silhouette a little outside the body.

[A second example prompt removed.]
