# Architecture of Axiom AI

> **Read this before you add or change a feature**, whether you are a person or an AI assistant. It says **where the code
> goes**, **which rules to follow** and **why**, so that the logic of the game does not spread into the interfaces and the
> engine stays reusable.

The long-term direction, "a minimal kernel and mods", and its safeguards are described in
[`maintenance/Mods/DOC.md`](maintenance/Mods/DOC.md) (in French). This document describes the **current** state.

## The five golden rules

1. **The logic of the game lives in `axiom/` and in the game mods (`mods/`).** Not in `mods/axiom.ui.qt/ui/`, not in `workers/`.
2. **`axiom/` is headless: it NEVER imports Qt (PySide6), `mods.`, `ui/` or `workers/`.**
3. **Dependencies go one way: `mods/axiom.ui.qt/ui/` and `workers/` import `axiom/`, never the reverse.**
4. **One source of truth per feature.** A Qt worker is a **thin shell** that runs the engine's logic in a thread and relays its
   progress. It does not hold the logic itself.
5. **To use a helper in the engine, MOVE it into `axiom/`** (no `from workers... import` in `axiom/`).

Check that nothing broke:

```bash
bash test.sh
.venv/bin/python debug/startup_check.py
```

## The layers

```
axiom/                ← THE ENGINE AND KERNEL. Headless: no Qt, no import of `mods.`.
  ├── kernel/         ← Loads mods, orders them, keeps hooks/slots/services, ModContext,
  │                     `@patchable` patches, per-mod storage (`Mod_KV`), stores, mod tester.
  ├── storage_registry.py ← The one declarative registry of tables and outside storage
  │                     (going back in time, copies, cleaning, export).
  ├── session.py      ← A game in progress, `TurnWriteBatch`, session epochs.
  ├── mod_data.py     ← Mods without code: lore, stats, rules and instructions of a `data/` folder.
  ├── turn_contract.py ← The contract of a turn: `TurnStepContext` (given to the installed
  │                     pipeline) and `TurnResult` (returned).
  └── ...             ← AI backends, SQLite and event sourcing, Universe-as-Code, command line.
mods/                 ← OFFICIAL AND THIRD-PARTY MODS (`.axmod` files or folders).
  ├── axiom.world/          ← Rules (`RulesEngine`), characters, places and stats.
  ├── axiom.turn/           ← The turn: `arbitrator.py`, `narrative_prompt.py`, `regenerate.py`
  │                           (slots `prompt_sections`, `output_fields`, `llm_backend`).
  ├── axiom.minimal_chat/   ← Minimal fallback pipeline (`--safe-mode`, or everything unticked).
  ├── axiom.companion/      ← Companion mode: the AI hero decides what they do.
  ├── core.stat_dynamics/   ← Temporary modifiers, stats that change with time.
  ├── axiom.time/           ← Causal time, calendar, timeline, Chronicler.
  ├── axiom.inventory/      ← Inventory and nested containers.
  ├── axiom.relations/      ← What characters think of the player, and what they do about it.
  ├── axiom.rag/            ← Search through the past (ChromaDB + BM25).
  ├── axiom.living_memory/  ← Facts, observations, mental models, story so far.
  ├── axiom.options/        ← Options of the mods and performance profiles.
  ├── axiom.providers/      ← Connections to the AIs (local and online).
  ├── axiom.illustrations/  ← Images of the scenes.
  ├── axiom.ui.qt/ui/       ← Desktop interface, Qt6/PySide6.
  ├── axiom.ui.web/         ← Web interface: `server.py` (local HTTP server, JSON API) and `static/` (pages).
  ├── axiom.cli/            ← Bridge for `axiom play`.
  ├── axiom.mod_creator/    ← Mods written by the AI (service `mod_creator`).
  ├── axiom.help_system/    ← Tooltips, page explanations, tutorials.
  ├── axiom.sillytavern/    ← Import of SillyTavern cards.
  └── community.*/          ← Five example mods, off by default.
workers/              ← THE QT THREADING BRIDGE. QThread/QRunnable that run the engine's logic
                        outside the main thread and relay progress as Qt signals.
core/                 ← Shared by the applications (texts in `core/locales/*.toml`, shipped worlds).
                        NOT the engine.
main_web.py           ← Launcher of the web interface (through `axiom.ui.web`).
main.py               ← Launcher of the desktop interface (through `axiom.ui.qt`).
```

The engine is used **without Qt** through the public class `Session`:

```bash
python -m axiom.cli play <world.axiom>     # in the terminal
```
```python
from axiom import Session, Universe
from axiom.config import load_config
from axiom.session import resolve_llm_backend
sess = Session("world.db", save_id, llm=resolve_llm_backend(load_config()))
sess.take_turn("I open the door.", on_token=print)   # streaming
```

## How a turn works

`Session.take_turn(...)` is **the only machine that plays a turn**, shared by the desktop, the web server and the terminal:

1. it rebuilds the history from `Event_Log`, the canonical source;
2. it lets the mods add the action of the characters they play (hook `axiom.kernel:collect_intents`, for instance the hero of
   `axiom.companion`);
3. it hands over to the installed turn pipeline (`mods/axiom.turn/`, or `mods/axiom.minimal_chat/` as a fallback), which runs
   `ArbitratorEngine`: context and memories, prompt sections of the mods, **streaming** from the AI, validation, rules and
   modifiers, one transactional write (`TurnWriteBatch`), then the jobs that follow the write;
4. it returns a `TurnResult`.

On the desktop, `workers/narrative_worker.py` (`NarrativeWorker`) **wraps** this call in a QThread. On the web,
`mods/axiom.ui.web/server.py` calls it and streams to `static/app.js` over SSE. In the terminal, `axiom/cli/play.py` calls it
directly. **Same engine code**, three interfaces.

### Progress: callbacks, not Qt signals

The engine knows nothing of Qt. It takes **callbacks** (`on_token`, `on_status`, `on_hero_decision`), and the worker **maps them
to Qt signals**. Follow this pattern for anything long.

## Where does a new feature go?

- **Logic of the game, simulation, call to an AI, access to the database?**
  → In a mod if it can be turned off, else in `axiom/` (a method of `Session`, or a new module `axiom/xxx.py`).
  → If it is long and called by the desktop, add a **thin worker** in `workers/` that runs it in a QThread and relays progress.
  → Connect the interface in `mods/axiom.ui.qt/ui/` and `mods/axiom.ui.web/`.
- **Only how it looks (widget, dialogue, style, layout)?**
  → `mods/axiom.ui.qt/ui/` or `mods/axiom.ui.web/` only. No logic of the game there.

### The thin worker, to copy

```python
# axiom/  : the logic, headless, testable, with callbacks for progress
class Session:
    def do_something(self, arg, *, on_status=None, on_token=None):
        if on_status: on_status("Working…")
        ...  # AI / database / rules
        return result

# workers/  : thin Qt shell, threads and relays, NO game logic
class SomethingWorker(QThread):
    status_update = Signal(str)
    token_received = Signal(str)
    done = Signal(object)
    def __init__(self, session, arg): super().__init__(); self._s, self._a = session, arg
    def run(self):
        res = self._s.do_something(self._a,
                                   on_status=self.status_update.emit,
                                   on_token=self.token_received.emit)
        self.done.emit(res)
```

Existing models: `workers/narrative_worker.py`, `workers/vector_worker.py`.

## Code not yet moved into the engine

These features still hold logic on the application side. **When you touch one, move its logic into `axiom/`** rather than adding
to the worker. **Keep this table up to date**: remove a line as soon as the feature has moved, add one if you add logic to the
application meanwhile.

| Feature | File | Where it should go |
|---|---|---|
| Full loading and saving of the workshop (`LoadFullUniverseTask`, `SaveFullUniverseTask`), fixing what happened in the world (`CanonizeStoryTask`) | `workers/db_tasks.py` | `axiom/db_helpers.py` / `axiom/canonize.py` |
| SillyTavern import on the Qt side (`_run_import_st`) | `workers/import_export_worker.py` | `mods/axiom.sillytavern/` |

The other tasks of `workers/db_tasks.py` only **read** the database through `axiom/db_helpers.py` and `axiom/events.py`: nothing
to move. `axiom/multiplayer.py::ActionQueue` is a public API that the application no longer uses.

## Where things went (old place → current place)

| You look for… | It is now… |
|---|---|
| `ui/*`                  | `mods/axiom.ui.qt/ui/*`                              |
| `core.arbitrator`       | `mods/axiom.turn/arbitrator.py`                      |
| `core.chronicler`       | `mods/axiom.time/chronicler.py`                      |
| `core.rules_engine`     | `axiom/rules.py` (`RulesEngine`)                      |
| `core.time_system`      | `mods/axiom.time/time_system.py`                     |
| `core.config`           | `axiom.config`                                       |
| `core.paths`            | `axiom.paths`                                        |
| `core.logger`           | `axiom.logger`                                       |
| `core.localization`     | `core.localization` (+ texts in `mods/*/locales`)|
| `database.schema`       | `axiom.schema` + `axiom.storage_registry`            |
| `database.event_sourcing` | `axiom.events`                                     |
| `database.checkpoint`   | `axiom.checkpoint`                                   |
| `database.modifier_processor` | `mods/core.stat_dynamics/modifiers.py`         |
| `database.presets`      | `axiom.presets`                                      |
| `llm_engine.base`       | `axiom.backends.base`                                |
| `llm_engine.*_client`   | `axiom.backends.*` + `mods/axiom.providers`          |
| `llm_engine.vector_memory` | `axiom.memory` + `mods/axiom.rag`                 |
| `llm_engine.prompt_builder` | `axiom.prompts` + `mods/axiom.turn/narrative_prompt.py` |
| `workers.db_helpers`    | `axiom.db_helpers`                                   |

## Why all this?

- **Reusable**: the engine runs on the desktop (`main.py`), on the web (`main_web.py`), in a terminal (`axiom play`) or in a Python
  script. Same code, no Qt.
- **Testable**: no `QApplication`, so the engine's tests are fast and deterministic.
- **Cheap to change**: as long as the logic is not scattered in the interfaces, redoing a feature is easy.
- **Distributable**: see below.

## Packaging

The engine is published on PyPI as **`axiomai-engine`** (the names `axiom`, `axiom-engine` and `axiomai` were taken or refused). It is
**imported** as `axiom`. The repository is not split: the `pyproject.toml` at the root only packs `axiom/`. The Qt application is not
distributed there. The export adds three basic mods in `axiom/bundled_mods/` (`axiom.minimal_chat`, `axiom.providers`, `axiom.cli`,
without Qt screens) and the shipped worlds.

| What | Where |
|---|---|
| Recipe of the package | `pyproject.toml` |
| Version, the **only** source of truth | `axiom/__init__.py::__version__` |
| Built-in guide for users of the library | `axiom.help` |
| Export, version bump, build | `export_engine.py` |
| Publication | `publish_engine.sh` |
| Tests, including the guard against imports of the application | `tests/test_packaging.py` |

- A new third-party dependency in `axiom/` goes in **`pyproject.toml`** (the package) **AND** `requirements.txt` (the application).
  Never Qt in the dependencies of the package.
- **Never** edit `__version__` by hand: use `export_engine.py --bump` or `publish_engine.sh`.

## What NOT to do

- ❌ Put AI, database or rules logic in a worker or a widget "because it is quicker".
- ❌ `from workers... import` or `from ui... import` in `axiom/` (a test catches it).
- ❌ Write again in a worker what the engine already does.
- ❌ Import Qt in `axiom/`.
- ❌ Recreate `core/arbitrator.py` and the like: they moved, see the table above.
- ❌ Add a third-party dependency to the engine without declaring it in `pyproject.toml`: the package would break for its users.
