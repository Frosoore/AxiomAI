# Axiom AI

You say what your character does. An AI tells what happens. Meanwhile Axiom keeps the accounts, health, money, objects,
time, places, so that the world stays the same world from the first turn to the hundredth.

It runs on your computer, it is free software, and it is an **early alpha**: it works, and it still changes a lot.

## I want to…

| | |
| --- | --- |
| **Install Axiom** | [Install and connect an AI](manual/install.md) |
| **Play** | [Play](manual/play.md): act, correct the AI, go back in time |
| **Create a world** | [Create a world](manual/create-world.md): from five answers to a novel |
| **Change the game** | [Create your mods](manual/create-mods.md): with the AI, or by copying an example. No programming |
| **Adjust it** | [Settings and mods](manual/settings.md) |
| **Fix a problem** | [When something is wrong](manual/troubleshooting.md) |
| **Program with it** | [Quickstart of the Python library](quickstart.md) |

The application holds seven short tutorials too: **Help** menu, then **Tutorials**.

```{toctree}
:hidden:
:maxdepth: 1
:caption: Manual

manual/install
manual/play
manual/create-world
manual/create-mods
manual/settings
manual/troubleshooting
```

```{toctree}
:hidden:
:maxdepth: 1
:caption: In depth

guides/universe-format
guides/saves
guides/memory
guides/images
guides/populate
```

```{toctree}
:hidden:
:maxdepth: 1
:caption: For developers

quickstart
guides/mods
guides/cli
guides/backends
api/index
```

## The library

The engine is also a Python library without any window, `axiomai-engine`: the application, the web page and the terminal all
use it. See the [quickstart](quickstart.md) and the [reference](api/index.md).

## Links

- [Source code](https://github.com/Frosoore/AxiomAI)
- [Discord](https://discord.gg/ttyjqvX3tp)
- [Report a problem](https://github.com/Frosoore/AxiomAI/issues)

Axiom AI is distributed under the [GNU AGPL v3 or later](https://www.gnu.org/licenses/agpl-3.0.html). Whoever passes it on
keeps the `NOTICE` file and its credit: “Based on Axiom AI by Pinpanicaille and Frosoore”.
