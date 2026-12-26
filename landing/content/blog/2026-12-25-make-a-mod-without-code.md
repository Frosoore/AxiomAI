+++
title = "Make a mod in five minutes, without writing code"
slug = "make-a-mod-without-code"
date = "2026-12-25"
author = "Pinpanicaille"
summary = [
  "A mod can be two small text files in a folder. No Python, no tools, nothing to compile.",
  "If even that is too much, describe what you want and the AI writes the mod, then shows it to you before anything is installed.",
  "To share your mods, put them in a folder online: that's a store, and Axiom knows how to browse it.",
]
+++

"I'd love to mod this, but I can't code." Good news: for a big part of what you probably have in mind, you don't need to.

## Two files

Let's make the narrator tell everything like a bedtime story. Open the folder of your mods (there's a link at the bottom of the mod manager) and create this:

```text
me.bedtime_story/
├── mod.toml
└── data/
    └── prompts/
        └── tone.md
```

`mod.toml` is the identity card:

```toml
[mod]
id = "me.bedtime_story"
version = "1.0.0"
axiom_api = 1
name = "Bedtime story"
description = "The story is told gently, like a tale."
author = "Me"
```

`tone.md` is what you want the narrator to know, in your own words:

```markdown
Tell it like a story read in the evening to an eight-year-old: short sentences, simple images, a touch of humour.
Nobody dies in front of the player; a danger ends with an escape, a trick or an encounter.
```

Close Axiom, open it again, done. Your grim war story now has a gentle voice. It's surprisingly unsettling.

## A bit more ambitious

With the same kind of files, a mod can bring characters, places, objects, secrets that only come out when the right word is said, events on a given date, and gauges with their own rules. The manual has three complete mods to copy, including a **bitter cold** that takes your warmth outside and gives it back near a fire: [Create your mods](https://frosoore.github.io/AxiomAI/app/en/create-mods.html).

And if you mess up a file (you will, we all do), Axiom tells you which one and why when it opens. Down to "did you mean `description`?".

## Or just ask

In the mod manager there's a button to create a mod with the AI. You type something like "my character is afraid of the dark, and it gets worse the longer they stay in it", and it writes the mod, tests it, and shows you what it made. You say yes or no.

Small warning. When text isn't enough, the AI writes an actual program, and Axiom says so clearly. A program can do anything on your computer, so read it, or have somebody read it, before you accept. And results are uneven: a good AI makes good mods, a small one makes interesting accidents.

## Give it to the world

One mod is one file: zip the folder, rename it to `.axmod`, send it.

Several mods? Open a store! Sounds fancy, it's a folder:

1. put your mods in a folder;
2. run one command, it writes the list for you (`mods store build`);
3. put the folder online. A public GitHub project is free and works out of the box;
4. give people the address.

They paste it into Axiom and browse your mods. The [page about stores](https://frosoore.github.io/AxiomAI/app/en/stores.html) has the details.

We don't validate stores, we don't rank them, we don't take a cut. It also means nobody checks them for you, so be a bit picky about whose store you add.

If you make something fun, come show it on [Discord](https://discord.gg/ttyjqvX3tp). For now mods are shared under the same licence as Axiom (AGPL), so everybody can learn from everybody.

Now go make something weird.
