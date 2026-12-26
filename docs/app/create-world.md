# Create a world

A world tells the AI where it is, who lives there and what is counted. It can be five answers long, or a novel. What you
leave empty, the AI invents as you play.

## Start small

**Create a world** asks five short questions: a name, the world, where it begins, somebody to meet, what is counted. Only
the name is required, and the world can be played right away.

Play it for ten turns before adding anything. You will quickly see what is missing, and what you had no need to write.

You have a SillyTavern character card? **Import a character card** makes a world of it.

## The workshop

**Edit this world**, in the menu of its card, opens the workshop. One page per subject:

| Page | What it is for |
| --- | --- |
| The basics | The text that the AI rereads at every turn, the first text of the story, the tone |
| Characters | People, groups, creatures |
| Places and map | Places and the ways between them |
| Items | Special objects; the others appear by themselves in the story |
| Knowledge | Cards that the AI only reads when the scene mentions them |
| Stats | What is counted: health, money, reputation… |
| Rules | What happens by itself when a stat reaches a value |
| Events | What happens at a given date |
| Questions | What the player is asked before starting |
| Write with AI | The AI proposes; you read before adding |
| Files | The same world, as text files |

Nothing is written until you save. **Check my world** lists what is unfinished or contradictory.

## What makes a good world

### The world text: short and concrete

The AI rereads it at every turn. A few precise sentences work better than ten pages:

- Weak: “A dark and mysterious city, full of dangers and secrets.”
- Strong: “Highport lives on its cranes. The Guild owns the docks, the Council owns the police, and whoever is caught with
  a crystal loses a hand.”

The strong version gives the AI people, a law and a threat to use.

### The first text: end on something to answer

The player must know where they are, who is there, and feel like reacting. Finish on a question, a noise, a hand held
out; not on a landscape.

### Characters: what they want, what they hide

Two or three lines are enough: a manner, a wish, a secret, a place. Three people who want incompatible things make a
better story than twenty names.

### Secrets: in a card, not in the world text

An AI that knows the end of the story tends to tell it. Write each secret in a **Knowledge** card whose category is
`Secret`, with keywords: the AI only receives it once one of the words appears in the story.

### Stats and rules: few of them

A stat that nothing changes is of no use. Four or five are plenty. For each, ask yourself: what makes it go down? what
happens at the bottom? The second answer is a rule: “when Health is at 0, the character dies”. The AI cannot go against
a rule.

### Questions: one to three

“Where do you come from?”, “What are you running from?”. The answers go into the first text and into the memory of the AI.

## Let the AI help

On the page **Write with AI**, tick what you want, add an idea if you have one, and press **Show me first**. The AI relies on
the world text: write it before asking for the rest.

## Share a world

**Save as a file (.axiom)**, in the menu of the card, makes a single file. Whoever receives it opens it with **Import .axiom**.
Your games are not in it.

The AI answers in the language of the player by itself. The texts you wrote can be translated too: see
[the format of the worlds](https://frosoore.github.io/AxiomAI/en/guides/universe-format.html), which also describes every file for those who prefer to write by hand.

Next: [create your mods](create-mods.md).
