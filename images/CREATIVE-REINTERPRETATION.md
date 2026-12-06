> Story-specific passages in this file were removed or replaced with bracketed placeholders.

If you're reading this, you're likely tasked with generating images for something like a particular scene in a novel.

The sad reality is: **the ideal image you have in your head** is not going to be the one you generate. And more importantly, it is also not the _best image_ you will be able to generate with this stack.

One day, once LLMs become much more powerful, we may get omnipotent diffusion models that generate anything we ask for at 100% fidelity. However, especially given that the model in this repo is an _open-source model_, that is not possible.

This means that **we have to intentionally accept certain limitations, and tailor our expectations**.

The image you are going for thus is NOT:

> The most accurate visual recreation of a scene in the book

Instead, you are going for this image:

> A beautiful high-quality [word removed] image that may get some details wrong but more-or-less depict the same scene.

Chasing for every detail for a perfect recreation is only going to make the image worse. So rather than going for a "bad image AND inaccurate details", we opt for "great image with inaccurate details". One is clearly better than the other.

## In practical terms

We're going to go over a few examples. But all of this starts with understanding what diffusion models are _good at_, and what they are _bad at_.

Diffusion models are great at making generally beautiful images.

They can perfectly recreate a pristine, non-broken version of "A marble-coated luxurious hotel lobby". It will give you something - and that something may be slightly off every time - but it will give you something beautiful. On the other hand, if you say "A luxurious hotel lobby. The entrance has the word '[a name]' in front of a long brown checkin counter. Across the counter are two sofas, each brown with classic gold finishing. The hall goes deep and branches into three separate rooms. Five chandeliers hang from the ceiling..."

The second is VERY LIKELY to give you something broken. Perhaps the geometry is weird. Your chandelier is demented. You get a mansion rather than a hotel. The letters are broken.

In this case, the dumb, novice move is to chase after the exact details. The better move is to go for the general vibe, and if you MUST include details, limiting it to just one or two ("Marble-coated luxurious hotel lobby with chandeliers on the ceiling"). So EVEN IF the original source/novel whatever you're trying to illustrate has a VERY clear 'this building hash this exact pattern', do not get confused. Generalize those details, and only kee pwhat is GENUINELY needed and distinctive.

We also know it's bad at **very complicated human geometry, especially with hands**.

If you ask for...

"A cute japanese woman in a Spanish cafe sitting at a window seat enjoying a parfait. Her left hand has a spoon and she is just about to swallow the ice cream, her right hand holds a dog leash of a poodle that is resting beneath the table. She is crossing her knees, and the table has three different types of tea, ice cream, and a slice of cake."

... You're going to get spaghetti. The model will obsess over every single placement of the hand, making sure every element is fully visible... and you'll get something with actually broken/grotesque anatomy.

On the other hand, if you said "Japanese woman eating parfait at a European cafe. She's enjoying her ice cream, cake, and tea while her pet poodle rests on the ground" -- you'll get something that's not 100% accurate to what you imagined, but it will be pretty, and it won't be grotesque.

It's an easy choice, but you can clearly see which is better.

[A second example removed. It made the case for adding a facial expression that the source text does not state.]

Again, the answer is clear.

## Choosing the right scene

Sometimes, you may be doomed from the start. If you are tasked with illustrating a super complicated multi-part choreography, no amount of prompting will save you. Thus, it's just as important to pick the _right_ scenes to illustrate.
