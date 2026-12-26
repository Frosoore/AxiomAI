# Axiom AI

[![Website](https://img.shields.io/badge/website-axiom%20ai-89b4fa.svg)](https://frosoore.github.io/AxiomAI/)
[![Documentation](https://img.shields.io/badge/docs-EN%20%7C%20FR-blue.svg)](https://frosoore.github.io/AxiomAI/app/en/)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![Discord](https://img.shields.io/badge/discord-join-5865F2.svg)](https://discord.gg/ttyjqvX3tp)
[![License: AGPL v3](https://img.shields.io/badge/License-AGPL_v3-blue.svg)](LICENSE)

**A role-playing game told by an AI, in a world that does not forget.** You say what your character does; the AI tells
what happens; Axiom keeps the accounts: health, money, objects, time, places, and what people think of you.

*[En français](docs/app/index.fr.md)*

**New: [the Christmas Update, Axiom 1.0 beta](https://frosoore.github.io/AxiomAI/blog/the-christmas-update.html).**

![Axiom in 25 seconds: a turn is told and counted, the player goes back in time, mods are switched on](assets/axiom.gif)

![A game in progress: the story, the character sheet, the people present, the map](assets/in_game.png)

It runs on your computer, with an AI of your choice: one installed on your machine (free, and nothing leaves it) or an
online service. No account, no telemetry. This is **1.0 beta**: it is complete and it works, but few people have tried it yet.

## Start

You need [Python 3.11 or newer](https://www.python.org/downloads/) (on Linux also `python3-venv` and `libxcb-cursor0`).

```bash
git clone https://github.com/Frosoore/AxiomAI.git
cd AxiomAI
bash run.sh          # Windows: run.bat
```

The first start installs what is needed: several minutes, about 1 GB. Then connect an AI in the settings;
[the manual](docs/app/install.md) explains how, step by step. The **Help** menu holds seven short tutorials.

| | |
| --- | --- |
| `bash run.sh` | in a window |
| `bash run.sh --web` | in your browser |
| `bash run.sh --cli` | in the terminal; a world by its folder: `bash run.sh --cli play universes/Myria/` |

Four worlds are ready to play: *Myria* (steam, gunpowder and forbidden magic), *Eleven Minutes in the Dark* (a closed-door
mystery), *Kettle Station* (survival in space) and *Small Repairs* (a gentle, funny tale).

## Documentation

On the web: [the application](https://frosoore.github.io/AxiomAI/app/en/) ([français](https://frosoore.github.io/AxiomAI/app/fr/)) and [the engine](https://frosoore.github.io/AxiomAI/en/) ([français](https://frosoore.github.io/AxiomAI/fr/)).

| I want to… | English | Français |
| --- | --- | --- |
| Install, connect an AI | [Install](docs/app/install.md) | [Installer](docs/app/install.fr.md) |
| Play | [Play](docs/app/play.md) | [Jouer](docs/app/play.fr.md) |
| Create a world | [Create a world](docs/app/create-world.md) | [Créer un monde](docs/app/create-world.fr.md) |
| Create a mod, without programming | [Create your mods](docs/app/create-mods.md) | [Créer ses mods](docs/app/create-mods.fr.md) |
| Find mods, open a mod store | [Mod stores](docs/app/stores.md) | [Magasins de mods](docs/app/stores.fr.md) |
| Adjust it | [Settings and mods](docs/app/settings.md) | [Paramètres et mods](docs/app/settings.fr.md) |
| Fix a problem | [When something is wrong](docs/app/troubleshooting.md) | [Quand ça ne va pas](docs/app/troubleshooting.fr.md) |
| Program a mod | [Guide for mod developers](docs/guides/mods.md) | [Guide du développeur](docs/guides/mods.fr.md) |
| Use the Python library | [Quickstart](docs/quickstart.md) | [Démarrage rapide](https://frosoore.github.io/AxiomAI/fr/quickstart.html) |

## What it does

- **It remembers.** A summary, notes on people and facts, and a search through the whole story, so that turn 200 agrees with
  turn 3.
- **It counts.** Health, money, objects and time change with the story and obey the rules of the world. What a turn counted is
  shown, and can be corrected.
- **It goes back in time.** Any turn, exactly as it was; or a copy, to try another path.
- **The world lives without you.** Characters have a place, an opinion of you, and act while you are away.
- **You make the worlds.** Five questions are enough to begin; the workshop goes as far as you like. A world is a folder of
  text files, shared as one `.axiom` file.
- **You change the game.** Almost every function is a mod that can be turned off. You can add your own: ask the AI for one, copy
  an example made of text files, or write Python.
- **Ten languages**, and SillyTavern character cards can be imported.

| Your worlds | The workshop |
| --- | --- |
| ![Your worlds](assets/main_menu.png) | ![The workshop](assets/creator.png) |

## For developers

The engine (`axiom/`) is a Python library without any window; the desktop application, the web page, the terminal and your
scripts all use it. Its small kernel (`axiom/kernel/`) loads **mods** (`mods/`): even the turn, the memory and the interfaces
are mods.

```python
from axiom.config import load_config, build_llm_from_config
from axiom.db_helpers import create_new_save
import axiom

save_id = create_new_save("MyWorld.db", "Alice", "Normal")
session = axiom.Session("MyWorld.db", save_id, llm=build_llm_from_config(load_config()))
print(session.take_turn("I open the tavern door.").narrative_text)
```

- [Architecture](ARCHITECTURE.md): where the code goes, and why.
- [Commands](docs/guides/cli.md) and [mods](docs/guides/mods.md), among them the recovery mode: `axiom --safe-mode play`.
- Tests: `bash test.sh`. Diagnostic: `.venv/bin/python -m tools.diagnostic`.

Bug fixes, mods, translations and worlds are welcome: open a pull request, or talk about it on
[Discord](https://discord.gg/ttyjqvX3tp) or in the [issues](https://github.com/Frosoore/AxiomAI/issues).

## Licence

[GNU AGPL v3 or later](LICENSE). Whoever redistributes Axiom keeps the `NOTICE` file and its credit: *"Based on Axiom AI
(https://github.com/Frosoore/AxiomAI) by Pinpanicaille and Frosoore."* For now, mods are distributed under the same licence.
