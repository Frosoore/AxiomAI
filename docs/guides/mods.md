# The Modding System (`.axmod`)

*[Lire ce guide en Français](https://github.com/Frosoore/AxiomAI/blob/main/docs/guides/mods.fr.md)*

To make a mod __without programming__, see [Create your mods](https://frosoore.github.io/AxiomAI/app/en/create-mods.html) instead.

Axiom AI uses an **extensible micro-kernel architecture**: most gameplay mechanics, narrative orchestration, cognitive memory, AI inference providers, help tooling, SillyTavern import, and user interfaces live in modular **mods** (folders or `.axmod` ZIP archives), while the core (`axiom/`) provides the kernel, SQLite persistence, event sourcing, transactional turns and the universe format.

This guide documents the architecture, the **19 official mods + 5 bundled examples** (`community.*`), the authoring workflow, CLI commands, and current boundaries.

---

## 1. Fundamental Vision & Architectural Principles

The modding system is built around three core principles:

1. **Modularity:** Gameplay subsystems (turn pipeline, world rules, time, inventory, RAG, living memory, illustrations, providers, interfaces, help, SillyTavern import) are packaged as toggleable mods under `mods/`.
2. **Authoring Workflow (Manual or LLM-Assisted):** Scaffolding (`scaffold`), static/unit validation (`tester`), live hot-reload (`dev`), and LLM-assisted generation (mod `axiom.mod_creator`) stage new mods in a preparation folder and show a human-readable diff before installation. **Note:** mods execute in-process as standard Python code — there is **no OS or Python sandbox**; always review the diff and code of third-party or generated mods before enabling them.
3. **Reversibility:** Every registration passes through `ModContext`. Standard hooks, slots, services, and jobs can be enabled and disabled while the game runs; mods that use patches or declared raw code wait for the next launch.

---

## 2. Mod System Architecture Map

```
                     ┌──────────────────────────────────────────────┐
                     │          Store / JSON Index (opt-in)         │
                     │      (axiom mods search / install --repo)     │
                     └──────────────────────┬───────────────────────┘
                                            │ SHA-256 Hash
                                            ▼
┌──────────────────────────────────────────────────────────────────────────────────┐
│                             MOD ECOSYSTEM (.axmod)                               │
├──────────────────────┬─────────────────────────────┬─────────────────────────────┤
│     WORLD & TURN     │       GAME MECHANICS        │           MEMORY            │
│     axiom.world      │      axiom.time             │    axiom.rag (ChromaDB)     │
│     axiom.turn       │      axiom.inventory        │ axiom.living_memory (Facts) │
│   axiom.minimal_chat │      core.stat_dynamics     │                             │
├──────────────────────┼─────────────────────────────┼─────────────────────────────┤
│   PROVIDERS & ART    │         INTERFACES          │      TOOLS & EXAMPLES       │
│   axiom.providers    │        axiom.ui.web         │      axiom.help_system      │
│ axiom.illustrations  │        axiom.ui.qt          │      axiom.sillytavern      │
│                      │        axiom.cli            │ community.survival (off)    │
└───────────┬──────────┴──────────────┬──────────────┴──────────────┬──────────────┘
            │ Hooks                   │ Slots (Collect, Chain, Excl)│ Patches (@patchable)
            ▼                         ▼                             ▼
┌──────────────────────────────────────────────────────────────────────────────────┐
│                                 MICRO-KERNEL                                     │
├──────────────────────────────────────────────────────────────────────────────────┤
│ • Loader & DAG Resolver (Topology, Conflicts, User ordering)                     │
│ • Central Registry (Hooks, Typed Slots, Inter-mod Services)                      │
│ • Execution Bus & Step Freezing (step_patch_freeze, KernelStepContext)           │
│ • Transactional Persistence (TurnWriteBatch, Session Epochs)                     │
│ • Declarative Save Registry (EVENTS, STEP_KEYED, VERSIONED_KV, CUSTOM)           │
│ • CLI & Safe Mode (axiom --safe-mode ...)                                        │
└──────────────────────────────────────────────────────────────────────────────────┘
```

---

## 3. Directory of the 19 Official Mods (+ 5 Bundled Examples)

| Mod ID | Role & Responsibility | Key Anchor Points | Persistence Policy |
| --- | --- | --- | --- |
| **`axiom.world`** | Entities, base stats, RulesEngine evaluation, and spatial location graph. | Hooks `gather_context`, `arbitrate_mutations`; Slot `entity_types`. | `events` (`Event_Log` / `State_Cache`) |
| **`axiom.turn`** | Full narrative pipeline, correction loop, canonization, and tool-call routing. | Hooks `execute_step`, `regenerate_step`; Slots `prompt_sections`, `output_fields`, `stream_filter`, `final_text_filter`, `llm_backend`. | `events` (`Event_Log`) |
| **`axiom.minimal_chat`** | Lightweight chat-only fallback pipeline (**disabled by default**, auto-promoted when `axiom.turn` is off or faults). | Hooks `axiom.kernel:execute_step`, `axiom.kernel:regenerate_step`. | None |
| **`axiom.companion`** | Companion mode: a hero played by the AI decides its own action every turn. | Hook `axiom.kernel:collect_intents`. | None |
| **`axiom.mod_creator`** | Writes a mod with AI from a request, then installs it once confirmed (desktop and web mods manager, `axiom mods generate`). | Service `mod_creator`. | None |
| **`core.stat_dynamics`** | Temporary stat modifiers, temporal decay, and rest/fatigue dynamics. | Hooks `gather_context`, `arbitrate_stats`, `after_step`. | `step_keyed_table` (`Modifier_Snapshots`) |
| **`axiom.time`** | Diegetic clock, Timekeeper, Timeline, scheduled events, and off-screen Chronicler. | Hook `after_step`; Service `time`; Slot `output_fields` (`elapsed_minutes`). | `step_keyed_table` (`Timeline`, `Fired_Scheduled_Events`) |
| **`axiom.inventory`** | Nested item and container tree (maximum depth 5). | Service `inventory`; Slot `output_fields` (`inventory_changes`). | `step_keyed_table` (`Inventory_Snapshots`) |
| **`axiom.rag`** | Local vector memory backed by ChromaDB and Sentence-Transformers. | Hook `after_step`; Slot `prompt_sections`; Service `rag`. | `custom` (surgical vector rollback/fork) |
| **`axiom.living_memory`** | Symbolic distillation of facts, beliefs (observations), and entity mental models. | Hook `after_step` (epoch guard); Service `living_memory`. | `step_keyed_table` (`Facts`, `Observations`, `Mental_Models`) |
| **`axiom.options`** | Table of the options mods let the player turn down, and profiles (Light, Balanced, Full). | Service `options`; Open slot `axiom.options:entries`. | None |
| **`axiom.relations`** | What each character thinks of the player and why, and what they do about it out of sight. | Slots `output_fields` (`relations`), `prompt_sections`, `recorded_changes`, `character_notes`; Service `relations`. | `events` (`Event_Log`) |
| **`axiom.providers`** | Inference drivers (Gemini, Claude, OpenAI, Venice, Fireworks, OpenRouter, Ollama, OpenAI-compatible) & connectivity tests. | Slot `axiom.turn:llm_backend`; Open slot `axiom.providers:drivers`. | None (stateless) |
| **`axiom.illustrations`** | Per-turn visual generation (Stable Diffusion / ComfyUI / Gemini Image) with epoch guard. | Hook `after_step` (post-commit callback); Service `illustrations`. | `custom` (PNG cleanup/copy on rewind/fork) |
| **`axiom.ui.web`** | Local HTTP server and Tabletop / Studio SPA Web interface. | Service `web_ui`; Open slots `side_panel`, `settings_tab`, `action_button`. | None |
| **`axiom.ui.qt`** | Native PySide6 desktop GUI application. | Service `qt_ui`; Open slots `sidebar_widget`, `settings_tab`. | None |
| **`axiom.cli`** | Interactive terminal-based text adventure (`axiom play`). | Service `cli_play`. | None |
| **`axiom.help_system`** | Integrated documentation dialogs, tooltips, and F1 help bridge (headless-safe). | Service `help_system`; Slot `axiom.help_system:contributions`. | None |
| **`axiom.sillytavern`** | SillyTavern character card (`.png` / `.json`) importer. | Service `sillytavern`. | None |
| **`community.survival`** *(example, off by default)* | Hunger, thirst and sleep: the narrator reports meals and nights, the engine keeps the clocks and tells the player. | Slots `prompt_sections`, `output_fields`, `side_panel`; Hook `response_parsed`. | `events` (`Event_Log`) |
| **`community.market`** *(example, off by default)* | Prices that move every turn; buy and sell with the money of the character. | Hook `after_step`; Slots `prompt_sections`, `side_panel`, `action_button`. | `versioned_kv` |
| **`community.duel`** *(example, off by default)* | Fights decided by dice drawn before the story; the roll is shown under it. | Slots `prompt_sections`, `output_fields`, `final_text_filter`. | `events` (`Event_Log`) |
| **`community.stray_dog`** *(example, no code, off by default)* | A three-legged dog that follows the player in any universe. | `data/entities`, `data/prompts` | None |
| **`community.noir_narrator`** *(example, no code, off by default)* | The narrator tells the story like a noir novel. | `data/prompts` | None |

---

## 4. Mod Author Reference Guide

Mod authors have four complementary approaches to develop official or third-party mods:

### A. Via LLM-assisted generation
```bash
axiom mod generate "Add a thirst mechanic that increases when traveling through the desert"
```
The engine stages the generated files in a preparation folder (`<cache>/staged_mods/`, or `<AXIOM_DATA_DIR>/staged_mods/` when `AXIOM_DATA_DIR` is set), validates the manifest, and prints a color-coded diff before asking for confirmation. When you apply the staged mod, `apply_generated_mod` runs `test_mod` (static validation + mod unit tests), then a short scripted game, before installing it into your user mods folder. When one of them fails, the AI can be shown the error and correct its mod ("Ask the AI to correct it" in the applications): the new version is shown again and waits for your confirmation.

The AI writes mods without code when content is enough, and mods with code (gauges that move by themselves, dice, web panels…) otherwise. Read the code before accepting: it runs on your computer with your rights.

### B. Without any code
```bash
axiom mod new myauthor.horror --type content
```
creates a mod made of text files only, written like those of a universe (see `universe-format.md`):
```
myauthor.horror/
├── mod.toml
└── data/
    ├── lore/moon.md             # lore entries
    ├── stats/definitions.toml   # gauges; parameters.start = value at the start
    ├── rules/madness.toml       # "when Sanity falls to 0, Mind becomes Mad"
    ├── entities/hermit.toml     # characters
    ├── locations/map.toml       # places and the ways between them
    ├── items/lantern.toml       # objects (with a description: the narrator reads it)
    ├── events/eclipse.toml      # events at a given time
    └── prompts/style.md         # instructions for the narrator
```
The content is added to every game while the mod is on, whatever the universe; the files of the universe never change. On the same identifier, the universe wins, then the first mod of the order. When the mod is turned off its content is no longer used; its gauges and characters come back as they were when it is turned on again, and an object that someone holds stays. Any other file in `data/` is refused by `axiom mod test`. A mod with code may have a `data/` folder too.

A mod does not know the map of the universe it is played in: write `start` for "the place where the player begins", as an end of a connection, as `parent_id`, or as the `Location` of a character. Ways go in both directions. An event whose time has already passed when the mod is turned on happens on the next turn. A mod cannot bring a player character.

### C. Via manual scaffolding & live development
```bash
# 1. Create scaffold
axiom mod new myauthor.myfeature --type slot

# 2. Start live hot-reload development
axiom mod dev ~/AxiomAI/mods/myauthor.myfeature/

# 3. Validate, test, and package archive
axiom mod validate ~/AxiomAI/mods/myauthor.myfeature/
axiom mod test ~/AxiomAI/mods/myauthor.myfeature/
axiom mod pack ~/AxiomAI/mods/myauthor.myfeature/
```

### D. Canonical `main.py` template
```python
from axiom.kernel.context import ModContext

def init(ctx: ModContext) -> None:
    # 1. Tell the narrator how things are, at every turn
    def thirst_section(turn_ctx):
        return {"position": "system", "text": f"THIRST: {ctx.store.get(turn_ctx, 'thirst', 0)}/100 (100: dying of thirst)."}

    ctx.contribute_slot("axiom.turn:prompt_sections", thirst_section)

    # 2. Read what the narrator says happened. The AI may answer anything: ignore what makes no sense.
    def drank(value, turn_ctx):
        if value is True:
            ctx.store.set(turn_ctx, "thirst", 0)

    ctx.contribute_slot("axiom.turn:output_fields", {
        "name": "drank",
        "schema": False,  # an example of the value
        "instruction": "true only if the player drank in this reply.",
        "handler": drank,
    })

    # 3. Count by yourself, at the end of each turn, by the time elapsed
    def after_step(turn_ctx):
        hours = turn_ctx.elapsed_minutes / 60
        ctx.store.set(turn_ctx, "thirst", min(100, round(ctx.store.get(turn_ctx, "thirst", 0) + 4 * hours)))

    ctx.register_hook("axiom.step:after_step", after_step)

    # 4. Show it to the player (web page and desktop app). Plain text.
    ctx.contribute_slot("axiom.ui.web:side_panel", {
        "id": "myauthor.thirst", "title": "Thirst",
        "render": lambda session: f"{ctx.store.get(session, 'thirst', 0)}/100",
    })
```
and in `mod.toml`: `[dependencies]` `"axiom.turn" = ">=1.0.0"`, `[storage]` `thirst = { policy = "versioned_kv" }`, and the hooks
and slots used in `[contributes]`.

Read a working mod: `community.market` (buttons, a panel, money), `community.duel` (dice, a line under the story),
`community.survival` (gauges, warnings). `axiom/kernel/api.py` lists every hook and slot, with what each one receives.

### E. Save data
```toml
[storage]
hunger = { policy = "versioned_kv" }   # small values: ctx.store
meals = { policy = "events" }          # a history: ctx.journal

[schema]                               # only for a mod with its own SQL tables
version = 2
migrate = "tables:migrate"             # migrate(conn, from_version): one step at a time
```
Values and events follow rewinds and forks, with no code in the mod.

```python
ctx.store.set(turn_ctx, "hunger", 40)         # in a turn; in a panel or a button, give `session` instead
ctx.store.get(session, "hunger", 0)
ctx.journal.register_reducer("meals", lambda count, event: count + 1, 0)   # in init
ctx.journal.emit(turn_ctx, "meal", {"dish": "soup"})                      # a dictionary
ctx.journal.state(turn_ctx, "meals")
```
A list that grows, or that one searches, deserves a table of the mod:
```toml
[storage.rumours]
policy = "step_keyed_table"
step_column = "turn_id"
columns = ["rumour_id", "save_id", "turn_id", "text"]
id_column = "rumour_id"
id_autoincrement = true
create = "tables:create"               # create(conn): CREATE TABLE IF NOT EXISTS ...
```
Write there in a turn with `turn_ctx.write_batch.stage_op(lambda conn, save_id, turn_id: conn.execute(...))`, without `commit`,
`close` nor `executescript`: Axiom writes the whole turn, or nothing. Never open the file of the game yourself.

- Do not keep anything in a Python variable: a rewind, a copy of the game or a restart would not follow.
- Once a mod with `[schema]` has raised its version, its older version refuses the save.
- Data of a store outside the database (files) needs `ctx.register_storage(name, rewind_callback=..., fork_callback=...)`.

### F. Follow changes made outside a turn
The hook `axiom.session:on_narrative_edited` tells when a text already played is edited, regenerated or replaced by another variant; `axiom.session:on_state_edited` when a save is corrected or a story canonized.

### G. Recommend mods for a universe
```toml
# universe.toml
[mods]
"community.survival" = ">=1.0"
```
The player is told at the start of a game when one is missing; nothing is imposed.

### H. Let the player turn an option down

An option costs something (longer instructions, one more request, memory) and brings something. Declare it in the slot
`axiom.options:entries`; the mod `axiom.options` shows it in the settings and puts it in the profiles (Automatic, Light, Balanced,
Full, and those the player saves):

```python
from axiom.options import SLOT, option_value

ctx.contribute_slot(SLOT, {
    "name": "weather_report", "title": "Weather told at every turn", "normal": True, "light": False,
    "saves": ["prompt"], "loses": "The AI forgets the weather more often.",
})
# later, each time it is needed:
if option_value("my.mod:weather_report", True):
    ...
```

`normal` is `True`/`False`, a number (with `min`, `max`) or one of `choices`; `light`, `balanced`, `full` and `local` (a local AI,
in Automatic) replace it in a profile. Without `axiom.options`, `option_value` returns the normal value. To translate the texts,
add `option_my_mod_weather_report` and `option_my_mod_weather_report_loses` to the `locales/` of the mod.

A line on the card of a character, in every interface: slot `axiom.world:character_notes`
(`fn(db_path, save_id, player_id) -> {entity_id: {"title", "text", "detail", "tone"}}`), as `axiom.relations` does.

### I. The turn, step by step

| When | What the mod can do |
| --- | --- |
| `axiom.kernel:collect_intents` | Add the action of a character it plays. |
| `axiom.step:gather_context` | Read the state of the world (`all_stats`, `history`, `total_mins`). |
| slot `axiom.turn:prompt_sections` | Tell the narrator something. |
| slot `axiom.turn:stream_filter` | Change the text while it is shown, piece by piece: a piece may cut a word in two. |
| slot `axiom.turn:output_fields` | Read what the narrator reports (`handler(value, turn_ctx)`). |
| slot `axiom.turn:final_text_filter` | Change the finished text (`fn(text, turn_ctx)`). |
| `axiom.step:response_parsed` | `elapsed_minutes` is known; the stats have not moved yet. |
| `axiom.step:arbitrate_mutations` | Stats and rules are being settled. |
| `axiom.step:after_step` | All is settled, nothing is written yet: count, record. `new_time` is the date of the game. |

`turn_ctx` has `save_id`, `turn_id`, `player_entity_id`, `user_input`, `narrative_text`, `all_stats` (`{id: {stat: text}}`, temporary
bonuses included), `elapsed_minutes`, `write_batch`, `llm`. Give a field a value of its own type, and never replace `all_stats`,
`history` or `write_batch`: Axiom refuses it and turns the mod off.

- **Change a stat**: `turn_ctx.write_batch.stage_event("stat_change", {"entity_id": who, "stat_key": "Gold", "delta": -5}, target_entity=who)`,
  or `"stat_set"` with `"value"`. Look first whether the stat exists: every universe has its own.
- **Objects**: ask the narrator for them; do not call the `inventory` service during a turn.
- **Chance**: `random.Random(f"{save_id}:{turn_id}")`, so that a turn played again gives the same draw. A copy of the game has another
  `save_id`: to keep the same draws there, store the seed in `ctx.store`.
- **Decide before the story**: an AI asked "does he win?" says yes. Draw first, tell the narrator the result (`community.duel`).
- **Another version of a text** (`turn_ctx.is_regeneration`) builds the prompt again and calls `final_text_filter`, but neither the
  fields nor the hooks of a turn: write nothing there, read what the turn had recorded.
- **A text changed afterwards** (`axiom.session:on_narrative_edited`): write with `ctx.journal.emit_at(..., step=edit.turn_id)`.

### J. Buttons, panels, settings

A panel is `{"id", "title", "render": fn(session) -> str, "order"}`, a button `{"id", "label", "on_click": fn(session) -> str | None, "order"}`.
Plain text: no HTML, no Markdown. They have no stats and no date: save in `after_step` what they must show. A click between two
turns should leave an order that the next turn carries out (`community.market`): it is then undone with it.

`title` and `label` may be a function without argument, called each time: `lambda: tr("mymod_title", default="Market")` follows the
language of the player. The texts live in `locales/en.json`, `locales/fr.json`... (`{"title": name of the mod, "description": ...,
"mymod_title": ...}`).

Settings: slot `axiom.ui.web:settings_tab`, `{"id", "title", "fields": [{"key", "label", "type": "text" | "number" | "bool", "default"}]}`;
read them with `ctx.config.get("key", default)`. For the desktop only, `axiom.ui.qt:sidebar_widget` and `axiom.ui.qt:settings_tab` take a
widget class, never a widget already built.

### K. Long work, other mods, patches

**Work in the background** (one more request to the AI, a picture) starts once the turn is written, and gives up when the player has gone back:
```python
from axiom.epoch import get_session_epoch_manager

def work(llm, db_path, save_id, turn_id, epoch):
    text = llm.complete([{"role": "user", "content": "..."}]).narrative_text
    with get_session_epoch_manager(save_id).guarded_write(epoch) as valid:
        if valid and not ctx.should_stop():
            ctx.store.set_at(db_path, save_id, "page", text, step=turn_id)

def after_step(turn_ctx):
    args = (turn_ctx.llm, turn_ctx.db_path, turn_ctx.save_id, turn_ctx.turn_id, turn_ctx.epoch)
    turn_ctx.write_batch.post_commit_callbacks.append(lambda: ctx.spawn_job(work, *args))
```
`set_at`, `get_at` and `emit_at` are for this and for edited texts only; in a turn, use the versions without `_at`.

**Other mods.** `ctx.register_service("me.dice", Dice())` offers something; `ctx.get_service("me.dice")` takes it, **at the time of use**
(in `init` the other mod may not be there yet) and may return `None`. An optional dependency:
`"me.dice" = { version = "*", optional = true }`. To open a slot of your own: `[provides_slots]` `"me.watch:gauges" = "collect"`, then
`ctx.get_slot_entries("me.watch:gauges")`. `[ordering] after = ["axiom.world"]` runs your hooks after its own.

**Patches** (`ctx.patch(target, type, handler)`) are the last resort: they depend on the inside of another mod, and turning them off waits
for the next launch. `before(*args, **kwargs)` returns `None` or new `(args, kwargs)`; `around(original, *args, **kwargs)` returns the
result; `after(result, *args, **kwargs)` returns the new result. Declare the mod that holds the target in `[dependencies]`.

**Replacing the whole turn** (`axiom.kernel:execute_step`): only the last mod of the order plays it, and everything above that comes from
`axiom.turn` is gone. Nearly always, slots are enough.

### L. What Axiom forbids

A mod that raises, or that leaves something absurd behind, is turned off with its reason; its turn is undone and the game goes on.
No `sys.exit()`, no `signal`, no own connection to the file of the game. `axiom mod test` plays a few turns, goes back and copies the game:
it proves that the mod harms nothing, not that it does what you want. Write that in `tests/`.

### M. Change an existing mod

In the mods window, "Change with AI..." writes another version of a mod you installed, from a request in plain words. You read
what changes, then install it or not; the replaced version stays in the mods folder, under the name `.<mod id>.replaced`. Hidden files
(`.env`, `.git`...) are never sent to the AI. An example shipped with Axiom is changed as a copy (`my.survival`) that takes its place and starts
afresh: in a game in progress, it does not take over what the example had recorded. The official mods cannot be changed that way: ask for a new mod.

### Current limits
- Test games use a scripted fake AI: also try your mod with a real model.

---

## 5. Dependencies and Licensing Boundary

- **Lightweight Python Dependencies (`[python].requires`):** Mods declare required third-party Python packages in their `mod.toml`. The loader verifies them statically at boot time and gracefully disables the mod with an informative warning if requirements are unsatisfied (Rule D-7), without running hidden `pip` installs.
- **Fallback mods (`[ordering] fallback_for`):** a mod providing a role (`provides = ["turn_pipeline"]`) may add `fallback_for = ["turn_pipeline"]`: it is loaded as soon as no other mod provides that role, even if disabled by default, unless the user turned it off. With several fallbacks, the user's mod order decides.
- **Mod license:** for now, every mod must be distributed under the AGPL-3.0-or-later, like the project.

---

## 6. CLI Mod Management & Store Commands

```bash
# List installed mods, status, and API version
axiom mods list

# Enable or disable a mod (e.g. the bundled survival example)
axiom mods enable community.survival
axiom mods disable community.survival

# Install a mod you received (.axmod file or folder), then remove it
axiom mods install mymod.axmod
axiom mods uninstall myauthor.mymod
# (or, in the application: Mods > "Install from a file…" and "Remove")

# Start again from everything, or from the minimum (a chat and an AI)
axiom mods preset all
axiom mods preset minimal

# Stores: a site that holds an axiom-store.json file. A site, a folder or a GitHub project is enough as an address
axiom mods store add https://github.com/someone/their-mods
axiom mods store list
axiom mods search "cold"                # in the stores you added, or in one with --repo ADDRESS
axiom mods install me.bitter_cold       # the same; --repo is needed when several stores offer it

# Open your own store: writes axiom-store.json for the mods of a folder, to be put online
axiom mods store build my-store --name "My store"

# Update installed mods from one store (picks highest SemVer matching axiom_api)
axiom mods update --repo https://example.org/mods

# Launch in safe mode (disables all non-safe-mode mods; --safe-mode goes BEFORE the subcommand)
axiom --safe-mode play universes/Myria
```

The format of the list and free hosting: [Mod stores](https://frosoore.github.io/AxiomAI/app/en/stores.html). In Python: `axiom.kernel.stores`
(`open_store`, `offered`, `build_store`).

---

## 7. Testing & Current Status

For the unit tests of a mod, `axiom.testing.mod_fakes` gives a stand-in for the game (`FakeContext`, `fake_turn`,
`stat_changes`): no save, no AI, no other mod.

* **Automated Test Suite:** Run `bash test.sh` (which isolates Qt GUI tests that otherwise conflict in-process). Includes the Golden Step harness and audit regression suites.
* **Golden Step Harness:** 10 deterministic turns with `ScriptedLLMBackend`, followed by mid-campaign Fork, Rewind to T8, and `.axiomsave` Pack/Unpack — verified with a **strictly zero diff** across all registered save-scoped tables (`Event_Log`, `State_Cache`, `Snapshots`, `Timeline`, `Fired_Scheduled_Events`, `Active_Modifiers`, `Item_Instances`, `Facts`, `Observations`, `Mental_Models`, `Mod_KV`).
* **Headless Engine Packaging (`export_engine.py`):** the exported `axiomai-engine` package carries three basic mods and plays a simple game on its own; version 1.0.0 is not published on PyPI yet.
* **Safe Mode:** Emergency startup via `axiom --safe-mode <command>` (or `--safe-mode` on `main.py` / `main_web.py`) is active across CLI, Qt, and Web, while preserving your persisted mod choices in `settings.json` for the next normal launch.
