# Axiom Engine

**Axiom Engine** (`axiomai-engine`, imported as `axiom`) is the Python library behind Axiom AI: a narrative game engine without
any window. The AI tells the story, the engine keeps the accounts. Drive it from a script, a bot, a server or a terminal.

:::{tip}
You want to play, create a world or make a mod without programming? That is the other documentation:
[Axiom AI, the application](https://frosoore.github.io/AxiomAI/app/en/).
:::

```python
import axiom
from axiom.config import load_config, build_llm_from_config
from axiom.db_helpers import create_new_save

llm = build_llm_from_config(load_config())
save_id = create_new_save("MyWorld.db", "Alice", "Normal")

session = axiom.Session("MyWorld.db", save_id, llm=llm)
result = session.take_turn("I open the tavern door.")
print(result.narrative_text)
```

## Where to start

| I want to… | |
| --- | --- |
| **Play a first turn from Python** | [Quickstart](quickstart.md) |
| **Do it from the terminal** | [The commands](guides/cli.md) |
| **Connect an AI** | [The backends](guides/backends.md) |
| **Write a world in text files** | [The format of the worlds](guides/universe-format.md) |
| **Fill a world with an AI** | [Populate](guides/populate.md) |
| **Program a mod** | [The guide of the mods](guides/mods.md) |
| **Understand the saves and going back in time** | [The saves](guides/saves.md) |
| **Understand the memory** | [The memory](guides/memory.md) |
| **Look for a function** | [The reference](api/index.md) |

```{toctree}
:hidden:
:maxdepth: 1
:caption: Start

quickstart
guides/cli
guides/backends
```

```{toctree}
:hidden:
:maxdepth: 1
:caption: Create

guides/universe-format
guides/populate
guides/mods
```

```{toctree}
:hidden:
:maxdepth: 1
:caption: How it works

guides/saves
guides/memory
guides/images
```

```{toctree}
:hidden:
:maxdepth: 2
:caption: Reference

api/index
```

## Links

- [Source code](https://github.com/Frosoore/AxiomAI)
- [Discord](https://discord.gg/ttyjqvX3tp)
- [Report a problem](https://github.com/Frosoore/AxiomAI/issues)

Axiom AI is distributed under the [GNU AGPL v3 or later](https://www.gnu.org/licenses/agpl-3.0.html). Whoever passes it on
keeps the `NOTICE` file and its credit: “Based on Axiom AI by Pinpanicaille and Frosoore”.
