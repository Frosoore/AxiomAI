+++
title = "The Christmas Update: Axiom 1.0 beta is here"
slug = "the-christmas-update"
date = "2026-12-25"
author = "Pinpanicaille"
summary = [
  "Axiom 1.0 beta is out, and it is by far the biggest update we have ever made.",
  "Nearly everything is now a mod, the AI keeps much better accounts, characters remember what you did to them, and anybody can open a mod store.",
  "It is a beta: complete, tested to death by us, but barely tried by anyone else. That's where you come in.",
]
+++

Back in September I wrote that Axiom would be quiet for a while. "Not a lot of activity", I said. "Small batches", I said.

So anyway, here is an update that touches more than a thousand files.

![Axiom in 25 seconds: a turn, going back in time, mods](../assets/axiom.gif)

## If you're new here

Axiom is a role-playing game where you write what your character does and an AI tells what happens. The catch with that kind of game is that the AI forgets. Your wounds heal by themselves, your gold comes back, the innkeeper you insulted greets you like an old friend.

Axiom sits next to the AI and keeps the accounts: health, money, objects, time, places, people. The AI tells the story, Axiom remembers it. It runs on your computer, with an AI on your machine or an online one, and it's free software.

## Nearly everything is a mod

This is the big one. The inventory, the clock, the memory, the way characters judge you, even the interfaces: they are all mods now, with an on/off switch. Frosoore built the first version of that system, and then we spent weeks making it solid.

You can add your own, too. Three ways, from laziest to bravest:

- **ask the AI**: describe what you want in plain words, read what it proposes, accept or refuse;
- **write a few lines of text**: a tone, a character, a place, a gauge that goes down in the cold. No programming at all;
- **write Python**: dice, buttons, panels, whatever you like.

Five come with the game to play with, turned off by default: survival (hunger, thirst, sleep), a market with prices that move, dice duels, a film noir narrator, and a three-legged dog with no manners.

There is a whole article on how to [make a mod without code](make-a-mod-without-code.html).

## Mod stores, and you don't need us

I had planned to host a mod store one day. Then I realised you shouldn't have to wait for me.

A store is just a folder on a web site, with a small list in it. A free GitHub project does the job. Give the address to Axiom, and you can browse and install from it. No approval, no account, no middleman.

The flip side: we don't check what's in there. A mod can contain a program, so only install from people you trust.

## People remember

Characters now have an opinion of you, and a reason for it. Help somebody and they may go out of their way for you. Rob them, and don't be surprised if something happens to you a few days later while you were looking elsewhere. They act behind your back, with their own means, and you find out through the first sign: a letter, a price that went up, a few dockers waiting for you.

## What was counted is written down

Under each answer, you can see what the turn counted: 5 coin spent, one lantern gained, 25 minutes passed. The AI got it wrong? Untick the line. That's it.

And you can still go back to any turn, with everything exactly as it was. Now that really means everything, objects and memory included.

## The rest of the sleigh

- The desktop application and the web page have been redone, and they work the same way.
- A new world takes five questions. The workshop goes as deep as you like after that.
- [Four worlds](four-worlds-for-the-holidays.html) are included, from cosy to nerve-racking.
- A map that only shows what your character knows, with real travel times.
- A Light profile that sends the AI roughly half as many requests. Your wallet says thanks.
- Seven short tutorials inside the application, and a [real manual](https://frosoore.github.io/AxiomAI/app/en/) (also [in French](https://frosoore.github.io/AxiomAI/app/fr/)).
- Everything in ten languages.

The full list is on the [Dev updates page](../dev-updates.html). Bring a snack.

## Why "beta"?

Because it's honest. It's complete, more than two thousand automatic tests pass, and we played real games of forty turns to find what breaks ([that was fun](forty-turns-with-a-real-ai.html)). But almost nobody outside of our little circle has tried it. In particular, we need people on **Windows**, and people with small AIs running **on their own machine**.

Your existing games should open just fine. Copy your `AxiomAI` folder somewhere safe first anyway. You never regret a backup.

## Get it

Everything is on [GitHub](https://github.com/Frosoore/AxiomAI), and the [installation page](https://frosoore.github.io/AxiomAI/app/en/install.html) walks you through it. If you only want the Python engine:

```bash
pip install "axiomai-engine>=1.0.0b1"
```

Then come tell us what broke on [Discord](https://discord.gg/ttyjqvX3tp) or in the [issues](https://github.com/Frosoore/AxiomAI/issues). What you report in the coming weeks is what stands between this beta and the real 1.0.

Yes, the logo has a hat. No, it's not staying. Probably.

Merry Christmas!
