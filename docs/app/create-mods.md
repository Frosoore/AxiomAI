# Create your mods

A __mod__ adds something to the game, in all your worlds: a way of telling the story, a character, a gauge, a rule, a
market… You do not need to know how to program. There are two ways:

1. __[Ask the AI](#ask-the-ai)__: you describe, it writes. A few minutes.
2. __[Write small text files](#write-a-mod-yourself)__: you copy an example from this page and change the words.

:::{tip}
To add something to __one__ world only, you do not need a mod: change that world ([Create a world](create-world.md)).
A mod is for what you want everywhere, or want to give to others.
:::

## Ask the AI

1. Open the **Mods** menu, then **Manage Mods…**, then **Create a mod with AI…**.
2. Describe what you want, then press **Create the mod**.
3. Read what the AI proposes. **Show the files** shows everything it wrote.
4. Press **Install**. Axiom first tries the mod in a short pretend game. If it does not work, nothing is installed, and
   **Ask the AI to correct it** shows it the error.

### Asking well

Say __what happens__, __when__, and __what the player sees__. One idea at a time: it is easier to grow a mod that works
than to repair one that is too big.

| Too vague | Good |
| --- | --- |
| “Make the game more realistic.” | “When it rains, those who are outside lose 1 Warmth per hour. A fire gives it back. Show Warmth on my sheet.” |
| “Add magic.” | “The player has a Mana gauge, from 0 to 20. A spell costs 2 to 6. Sleeping fills it. At 0, no spell works.” |
| “A mod about rumours.” | “Every five turns, a rumour runs through the town. Keep them, and show the last five in a panel.” |

### Changing it

Choose the mod in the list, press **Change with AI…**, then say what you want different: “Warmth goes down half as fast”.
The former version is kept aside. A mod shipped with Axiom is not touched: you get your own copy.

:::{warning}
When text is not enough, the AI writes a small program. A program can do anything on your computer, and Axiom does not
lock it in. Read what you are shown; if in doubt, ask somebody who can read code, or add “without code, text files only”
to your request.
:::

## Write a mod yourself

A mod without code is a folder that holds small text files. A simple editor is enough: Notepad on Windows, TextEdit on
macOS (Format menu, then “Make Plain Text”), or the one you like.

### Where to put it

In the desktop application, the **Mods** menu, then **Manage Mods…**, has an **Open Mods Folder** button. It is the folder
`AxiomAI/mods` in your home folder. Create one folder per mod there, then close and reopen Axiom: the mod is in the list,
turned on.

You play in the browser? The folder is the same.

### Example 1: change the tone of the story

The smallest possible mod: two files.

```text
me.bedtime_story/
├── mod.toml
└── data/
    └── prompts/
        └── tone.md
```

`me.bedtime_story/mod.toml` — the identity card of the mod:

```toml
[mod]
id = "me.bedtime_story"
version = "1.0.0"
axiom_api = 1
name = "Bedtime story"
description = "The story is told gently, like a tale."
author = "Me"
```

`me.bedtime_story/data/prompts/tone.md` — what the narrator must know, in your own words:

```markdown
Tell it like a story read in the evening to an eight-year-old: short sentences, simple images, a touch of humour.
Nobody dies in front of the player; a danger ends with an escape, a trick or an encounter.
```

That is all. The name of the folder and the `id` are the same word: `your_name.name_of_the_mod`, in lower case, without
spaces or accents. Leave `axiom_api = 1` as it is.

:::{tip}
The narrator rereads these instructions at every turn. Ten clear lines work better than two pages, and cost less. Say what
to do rather than what to avoid.
:::

### Example 2: a character, a place, an object, a secret

```text
me.the_greenhouse/
├── mod.toml
└── data/
    ├── entities/iris.toml
    ├── locations/map.toml
    ├── items/seed.toml
    └── lore/secret.md
```

`me.the_greenhouse/mod.toml`

```toml
[mod]
id = "me.the_greenhouse"
version = "1.0.0"
axiom_api = 1
name = "The greenhouse"
description = "A hidden greenhouse, a gardener who knows too much, and a seed that should not be planted."
author = "Me"
```

`me.the_greenhouse/data/entities/iris.toml` — one file per character:

```toml
entity_id = "iris"
entity_type = "npc"
name = "Iris"
description = "A gardener in her sixties, hands stained green. Kind to her plants, rude to people. She wants help to find her sister; she hides that she knows why her sister left."

[stats]
Location = "greenhouse"
```

`me.the_greenhouse/data/locations/map.toml` — the places and the ways, all in this file:

```toml
[[locations]]
location_id = "greenhouse"
name = "The greenhouse"
scale = "building"
description = "Misted glass, a smell of warm earth, and plants that nobody can name."

# "start" means: where the player begins, whatever the world.
[[connections]]
source_id = "start"
target_id = "greenhouse"
distance_km = 1.5
```

`me.the_greenhouse/data/items/seed.toml` — one file per object:

```toml
item_id = "black_seed"
name = "Black seed"
description = "Warm, even in winter. Once planted, it grows in a single night."
category = "curiosity"
rarity = "unique"
```

`me.the_greenhouse/data/lore/secret.md` — what the narrator only knows once it is mentioned:

```markdown
+++
name = "The sister of Iris"
category = "Secret"
keywords = "sister, seed"
+++
The sister of Iris planted a black seed nine years ago. The tree at the back of the greenhouse is her.
```

- `scale` is the size of the place: `world`, `country`, `zone`, `city`, `district`, `building`, `room`, or `poi` for a precise spot.
- `rarity = "unique"`: the game never holds two of it.
- A `Secret` card is only given to the narrator once one of its keywords appears in the story: it cannot give the game
  away before. If your players write in several languages, give the keywords in each. The other categories
  (`History`, `Legends`…) are up to you.

### Example 3: a gauge and its rule

```text
me.bitter_cold/
├── mod.toml
└── data/
    ├── stats/definitions.toml
    ├── rules/frost.toml
    ├── events/storm.toml
    └── prompts/cold.md
```

`me.bitter_cold/mod.toml`

```toml
[mod]
id = "me.bitter_cold"
version = "1.0.0"
axiom_api = 1
name = "Bitter cold"
description = "Outside, the cold takes your warmth. A fire or a shelter gives it back."
author = "Me"
```

`me.bitter_cold/data/stats/definitions.toml` — all the gauges in this file:

```toml
[[definitions]]
stat_id = "Warmth"
name = "Warmth"
description = "Goes down outside in the cold, goes up near a fire, indoors or with dry clothes."
value_type = "numeric"
applies_to = ["player"]
temporary = false
parameters = { min = 0, max = 100, start = 100 }
```

`me.bitter_cold/data/rules/frost.toml` — one rule per file:

```toml
rule_id = "frost"
target_entity = "player"

[conditions]
stat = "Warmth"
comparator = "<="
value = 0

[[actions]]
type = "stat_change"
stat = "Health"
delta = -10
```

`me.bitter_cold/data/events/storm.toml` — what happens at a given date:

```toml
event_id = "storm"
trigger_minute = 2880
title = "The storm"
description = "After two days, a snowstorm closes the roads until the next day."
```

`me.bitter_cold/data/prompts/cold.md`

```markdown
This is the hardest winter in a hundred years. In every reply where the player is outside, lower their Warmth by 5 to 15
depending on the time spent and their clothes; near a fire or under shelter, raise it by 20. Show the cold through
details (stiff fingers, white breath) rather than numbers.
```

- The gauge appears on the sheet of the player. The narrator is the one who moves it, hence the instruction: without it,
  the gauge would be forgotten.
- The rule does not depend on the narrator. As long as Warmth is at 0, health goes down by 10 at every turn.
- A rule compares with `<=`, `>=`, `<`, `>`, `==` or `!=`. It can add or remove (`stat_change` and `delta`) or set a value
  (`stat_set` and `value`).
- The name of a stat is written exactly as in the world. In the worlds shipped with Axiom, health is called `Health` in
  the files, even when the screen shows a translation. A rule on a stat that the world does not have does nothing.
- `trigger_minute` counts the minutes of the story since the beginning: 1440 per day.

### Everything a mod without code can hold

| File | What it brings |
| --- | --- |
| `data/prompts/*.md` | Instructions for the narrator |
| `data/entities/*.toml` | Characters, groups, creatures |
| `data/locations/map.toml` | Places and ways |
| `data/items/*.toml` | Objects |
| `data/stats/definitions.toml` | Gauges and other things to count |
| `data/rules/*.toml` | What happens when a gauge reaches a value |
| `data/events/*.toml` | What happens at a given date |
| `data/lore/*.md` | Knowledge and secrets |

These are the same files as those of a world; every key is described in
[the format of the worlds](https://frosoore.github.io/AxiomAI/en/guides/universe-format.html). The world always comes first: if it already has a character `iris`,
yours is ignored. A mod cannot bring the character of the player.

Two mods of this kind come with Axiom, turned off: **Three-legged dog** and **Film noir narrator**.

### Try, then correct

1. Close and reopen Axiom. If your `mod.toml` holds a mistake, a message above the list says so. If nothing appears, the file is in the wrong place.
2. A file that the game does not understand prevents the mod from starting, and its page says which one and why (for
   example a missing quotation mark, or `descripton` instead of `description`).
3. Start a game. **Undo** lets you play the same scene again after a change.
4. You changed a file? Turn the mod off and on again: it is read again. If it could not start, reopen Axiom.

Turning a mod off removes what it brought; its gauges and characters come back as they were if you turn it on again.

:::{tip}
For a complete check, with a short pretend game, type in the folder of Axiom: `bash run.sh --cli mod test` followed by the
path of your mod (on Windows: `run.bat --cli mod test`). The same command with `mod new me.trial --type content` creates a
sample mod that holds one file of each kind.
:::

## Give it to others

A mod is given as a single file whose name ends with `.axmod`. It is simply a renamed zip file.

1. Compress __the folder of the mod__:
   - Windows: right click on the folder, “Compress to”, “ZIP file” (or “Send to”, “Compressed folder”);
   - macOS: right click, “Compress”;
   - Linux: right click, “Compress”, in zip format.
2. Rename the file: `me.bitter_cold.zip` becomes `me.bitter_cold.axmod`. On Windows, if you do not see `.zip`, first tick
   “File name extensions” in the View menu of the explorer.
3. Send it. The other person opens **Manage Mods…**, then **Install from a file…**.

Before sharing it:

- play five turns with it, in two different worlds;
- raise `version` at every change (`1.0.1`, `1.1.0`…);
- only put in it texts that you wrote or have the right to share.

For now, mods are shared under the same free licence as Axiom ([AGPL](https://www.gnu.org/licenses/agpl-3.0.html)):
everybody may use them, change them and pass them on. You can also
[open your own mod store](stores.md), or exchange them on [Discord](https://discord.gg/ttyjqvX3tp).

### Translate it (optional)

The narrator already speaks the language of the player. To translate the name and the description of the mod too, add one
file per language, `locales/fr.json`, `locales/es.json`…:

```json
{
  "title": "Grand froid",
  "description": "Dehors, le froid vous prend votre chaleur. Un feu ou un abri vous la rend."
}
```

## Going further

Dice, buttons, a panel, prices that move by themselves: that takes Python code. The simplest way is to ask the AI, then to
read what it did. Three mods shipped with Axiom serve as models: **Survival**, **Market** and **Dice duels**. To write
your own, follow the [guide for mod developers](https://frosoore.github.io/AxiomAI/en/guides/mods.html).
