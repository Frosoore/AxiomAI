+++
title = "We played forty turns with a real AI. It cheated."
slug = "forty-turns-with-a-real-ai"
date = "2026-12-25"
author = "Pinpanicaille"
summary = [
  "Tests with a fake AI all passed. Then we played long games with real ones, and found everything the tests could not see.",
  "The AI forgot to report what it had done, handed out free friendship, and copied the summary instead of summarising.",
  "The numbers are much better now, not perfect, and we'd rather show them to you than pretend.",
]
+++

Axiom has more than two thousand automatic tests. They're great. They also use a fake AI that always answers politely and in the right format, which is not exactly what happens in real life.

So for this update we did the obvious thing: we played. Long games, thirty to forty turns, with real models from several providers, and a bunch of AI reviewers told to be as nasty as possible. Here's the hall of shame.

## The forgetful accountant

At each turn, the AI tells the story, and then has to declare what changed: this much gold, this object, this place. That's what Axiom checks and records.

Except that from about the ninth turn, it forgot to declare anything **one turn out of two**. The story said you bought a sword. Your bag said otherwise.

Now Axiom shows the AI its past declarations, asks again when one is missing, and reads the story a second time to check that nothing slipped through. In normal games we got down to about one miss out of ten, and the second reading catches part of what is left.

We also wrote nasty little stories full of traps (promises that aren't gifts, two different keys, objects that are only mentioned). One pass of fixes took the correct accounts from 34 to 43 out of 48.

## The goldfish

A story of two hundred turns doesn't fit in what an AI can read at once, so Axiom has to pick what to remind it of. We asked 24 questions about things that happened long ago.

Before: 9 right answers, 10 wrong ones. Wrong is worse than "I don't know", by the way.

After: 20 right, 0 wrong.

One detail we enjoyed: on long stories, the "summary of the story so far" kept growing, because the AI was copying it instead of summarising it. We've all had that classmate.

## Everybody loves you

Characters now have an opinion of the player. In the first version, listening politely was enough to earn the friendship of every stranger in town. Very sweet, not very credible. Politeness is now just politeness.

Burn someone's trust, on the other hand, and it sticks. In our tests a theft, a fight and a promise were all remembered. A *betrayed* promise was missed once out of three. We're on it.

## Assorted nonsense

- "Tell me more" made the narrator switch to Spanish. One word looked Spanish. One.
- One provider's model, with the wrong setting, wrote pure gibberish with great confidence.
- An iron key and a brass key were the same object, because a key is a key, right?
- One English game turned Chinese at turn 11. It happened once, and we still don't know why.

## And one that wasn't the AI's fault

A few days before this release, a library we depend on published a new major version. The memory that searches by meaning stopped working on every new install. Nothing on our side had changed, and on our own machines everything looked fine, because we had the old version.

What caught it was a test that runs on a brand new machine. It had been red for a while. We just hadn't looked. Lesson learned: look at the red light.

## What's still wrong

Let's be fair. If you use words that never appeared in the story, old memories can still be hard to find. If you walk somewhere in the text without using the map, the AI can forget to say you moved (the second reading often saves it). And small AIs running on your own computer struggle with the richest worlds, even with the Light profile.

That's also why every turn shows what it counted, with a box to untick. The AI will be wrong again. At least now you can see it, and fix it in one click.

Play a long game, and tell us [what went wrong](https://github.com/Frosoore/AxiomAI/issues). The weirder the better.
