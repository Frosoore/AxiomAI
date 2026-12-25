# Axiom AI: AI Role Playing Game

[![Website](https://img.shields.io/badge/website-axiom%20ai-89b4fa.svg)](https://frosoore.github.io/AxiomAI/)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![Qt 6](https://img.shields.io/badge/Qt-6-green.svg)](https://www.qt.io/)
[![PyPI](https://img.shields.io/pypi/v/axiomai-engine.svg)](https://pypi.org/project/axiomai-engine/)
[![Documentation](https://img.shields.io/badge/docs-EN%20%7C%20FR-blue.svg)](https://frosoore.github.io/AxiomAI/en/)
[![Discord](https://img.shields.io/badge/discord-join-5865F2.svg)](https://discord.gg/ttyjqvX3tp)
[![License: AGPL v3](https://img.shields.io/badge/License-AGPL_v3-blue.svg)](LICENSE)

**Axiom AI** is a local-first, deterministic sandbox RPG platform that bridges the gap between the narrative freedom of Large Language Models (LLMs) and the strict, mathematical logic of traditional tabletop RPGs.

No cloud servers required. No telemetry or data collection. Absolute player sovereignty.

🌐 **Website:** <https://frosoore.github.io/AxiomAI/> · 💬 **Discord:** <https://discord.gg/ttyjqvX3tp> · 📚 **Docs:** <https://frosoore.github.io/AxiomAI/en/> (EN / FR)

---

<table border="0" style="width: 100%;">
  <tr>
    <td align="center" width="33%">
      <b>Main Menu (Desktop Qt)</b><br>
      <img src="assets/main_menu.png" alt="Main Menu" style="max-width:100%;">
    </td>
    <td align="center" width="33%">
      <b>In Game (Tabletop)</b><br>
      <img src="assets/in_game.png" alt="In Game" style="max-width:100%;">
    </td>
    <td align="center" width="33%">
      <b>Creator Studio</b><br>
      <img src="assets/creator.png" alt="Creator Studio" style="max-width:100%;">
    </td>
  </tr>
</table>

---

## Three Ways to Play & Build

Axiom AI provides three first-class, fully decoupled interfaces powered by the same underlying headless engine:

1. **Native Desktop GUI (PySide6 / Qt6):** Complete rich experience with sound, dark mode, custom glassmorphic wallpapers, in-game image generation, and the Creator Studio.
2. **Modern Web Interface (SPA):** Local browser-based interface (`main_web.py`) with responsive Tabletop player view, Creator Studio editor, and built-in Mods Manager (enable/disable, load priority, slot conflict overview, AI Mod Creator).
3. **Interactive Terminal CLI (`axiom play`):** Lightweight terminal text-adventure for headless servers, SSH sessions, and purist players.

---

## Vision & Core Principles

Traditionally, AI-driven narrative games suffer from "hallucinations" where the language model ignores character sheets, invents contradictory lore, or forgets inventory items. Axiom AI resolves this using a **deterministic Arbitrator architecture**: every narrative turn is validated against a deterministic state machine before being committed to the timeline.

- **Local-First:** Engineered for privacy and local inference. With a local AI, your universes, saves and stories never leave your machine. An online AI, if you choose one, receives the text of the game.
- **Event Sourcing & Perfect Rewind:** Every action is recorded as an immutable event in SQLite. Rewind any playthrough to any previous turn with bit-for-bit state reconstruction.
- **World Simulation:** An autonomous **Chronicler** simulates off-screen factions, locations, and NPCs using diegetic in-game minutes, ensuring the world lives independently of the player.
- **Extensible Modding Architecture:** Core engine (`axiom/`) with a plugin kernel (`axiom/kernel/`). Mechanics, turn orchestration, memory, AI drivers, and UIs are packaged as modular **mods** (`.axmod`), including the game turn itself.

---

## Technical Stack

- **Micro-Kernel Engine:** Python 3.11+ strictly typed, pip-installable as [`axiomai-engine`](https://pypi.org/project/axiomai-engine/) (headless, zero GUI dependencies).
- **Modding Architecture:** `.axmod` packaging, DAG dependency resolution, typed hook/slot buses, transactional write batches, and bytecode patcher.
- **Desktop Application:** PySide6 (Qt for Python).
- **Web Application:** Python HTTP/REST API + Vanilla JavaScript Single-Page Application (SPA).
- **Storage & Event Sourcing:** SQLite (ACID transactions, open schema, versioned migrations).
- **Cognitive Memory:**
  - *Vector Memory (RAG):* Local ChromaDB and a small search model (`all-MiniLM-L6-v2`, no PyTorch needed), fused with a keyword search (BM25) that works alone on small computers.
  - *Living Memory:* Structured facts, observations, and entity mental models.
- **AI Inference:**
  - *Local:* [Ollama](https://ollama.com) / Universal OpenAI-compatible HTTP endpoints (LM Studio, llama.cpp, vLLM).
  - *Cloud:* Google Gemini, Anthropic Claude, OpenAI, Venice, Fireworks, OpenRouter (optional).
  - *Illustrations:* Stable Diffusion WebUI / ComfyUI / Gemini Image generation (optional).

---

## Prerequisites

| Platform | Requirement | Command / Action |
|---|---|---|
| **Linux** | **Python 3.11+** | `sudo apt install python3 python3-pip python3-venv` |
| | **Desktop window only** | `sudo apt install libxcb-cursor0` |
| **Windows** | **Python 3.11+** | [Download from python.org](https://www.python.org/downloads/) |
| **macOS** | **Python 3.11+** | `brew install python` |
| **Local AI (free, private)** | **Ollama** | [Install from ollama.com](https://ollama.com), then `ollama pull llama3.2` (nothing else to download; it needs about 4 GB of free memory) |

---

## Quick Start

### 1. Clone the Repository
```bash
git clone https://github.com/Frosoore/AxiomAI.git
cd AxiomAI
```

### 2. Choose Your Interface to Launch

#### Option A: Native Desktop GUI
```bash
# Linux / macOS
bash run.sh

# Windows
run.bat
```
*(The first run creates a virtual environment and installs the dependencies: several minutes, about 1 GB. The small search model of the memory, about 80 MB, is downloaded in the background the first time you play.)*

#### Option B: Modern Web Interface (SPA)
```bash
bash run.sh --web      # Windows: run.bat --web
# Your browser opens http://127.0.0.1:8000/ (another port: bash run.sh --web 8010)
```

#### Option C: Interactive Terminal CLI
```bash
bash run.sh --cli                      # Windows: run.bat --cli
bash run.sh --cli universes/Myria/     # a universe that is not in your library
bash run.sh --cli mods list            # every `axiom ...` command below works this way
```

Four universes are ready to play: **Myria** (steam, gunpowder and forbidden magic), **Eleven Minutes in the Dark**
(a closed-circle mystery), **Kettle Station** (survival in the rings of a planet) and **Small Repairs** (a gentle,
funny tale). Their opening texts are translated into the languages of the interface.

### 3. Configure Your AI Backend
- Desktop and Web: **File → Settings**, then the tab of the local AI or of the online AI. **Test Connection** says whether it works, and what to fix if not.
- Terminal: the first launch asks; later, `.venv/bin/python -m axiom.cli setup` (Windows: `.venv\Scripts\python`).
- With **Ollama** installed and `llama3.2` downloaded, there is nothing to set. LM Studio, llama.cpp and KoboldCpp work too: give their address (often `http://localhost:1234/v1`, `http://localhost:8080/v1`, `http://localhost:5001/v1`). Load the model there with a context of at least 16384 tokens, or the AI forgets the start of the story.
- Online: Google Gemini, Anthropic Claude, OpenAI, OpenRouter, Venice or Fireworks, with your own API key.

### 4. Built-in Self-Diagnostic & Health Check
If you experience any issues, run the built-in diagnostic tool:
```bash
# In the environment prepared by run.sh (Windows: .venv\Scripts\python)
.venv/bin/python -m tools.diagnostic           # Fast system and backend check
.venv/bin/python -m tools.diagnostic --gui     # Interactive graphical diagnostic
.venv/bin/python -m tools.diagnostic --tests   # Run part of the test suite (all of it: bash test.sh)
```

---

## The Python Library (`axiomai-engine`)

The game engine is designed as a GUI-free Python library (`axiom/`):

> **Note:** `Session.take_turn` and `resolve_llm_backend` come from mods. The engine finds the `mods/` folder of this repository; the exported pip package carries three basic ones (`axiom.minimal_chat`, `axiom.providers`, `axiom.cli`), enough for a plain conversation without game rules. Version 1.0.0, the first with mods, is not on PyPI yet: until then, run `pip install .` from this repository.

```bash
pip install axiomai-engine
```

```python
import axiom
from axiom.config import load_config, build_llm_from_config
from axiom.db_helpers import create_new_save

# 1. Connect configured AI backend
llm = build_llm_from_config(load_config())

# 2. Create or open a session
save_id = create_new_save("MyUniverse.db", player_name="Alice", difficulty="Normal")
session = axiom.Session("MyUniverse.db", save_id, llm=llm)

# 3. Play a narrative turn with deterministic arbitration
result = session.take_turn("I examine the glowing runes carved into the archway.")
print(result.narrative_text)
```

### Full CLI Command Reference (`axiom`)

The engine provides a complete CLI tool suite (`axiom` or `python -m axiom.cli`):

```bash
# === PLAYING ===
axiom setup                            # Choose the AI that tells the story, and its key
axiom play [<universe>]                # Interactive terminal text-adventure (library name, .db, .axiom, or source dir)
axiom --safe-mode play <universe>      # Recovery mode (essential official UI, providers & minimal chat only)

# === UNIVERSE-AS-CODE ===
axiom compile <source_dir>/ [-o out.db]# Compile plain text (TOML/MD) into .db cache
axiom decompile <universe.db> <dir>    # Decompile .db universe into versionable text
axiom dev <source_dir>/                # Live hot-reload watcher during universe authoring
axiom pack <source_dir>/ world.axiom   # Pack source tree into portable .axiom archive
axiom import world.axiom [<dir>]       # Import a .axiom archive into a playable source tree

# === SAVES MANAGEMENT ===
axiom save-list <universe>             # List the games of a universe and their identifiers
axiom save-show <universe.db> <id>     # Inspect a save's state at a given turn
axiom save-export <universe.db> <id> <out.toml> # Export save state to editable save_state.toml
axiom save-import <universe.db> <toml> # Create a save from save_state.toml
axiom save-fork <universe.db> <id>     # Fork a save at a chosen turn
axiom save-edit <universe.db> <id> <patch.toml> # Apply a correction file to a save
axiom save-pack <universe.db> <id> <out.axiomsave> # Export save into portable .axiomsave file
axiom save-unpack <universe.db> <in.axiomsave> # Import portable save into a universe

# === AI-ASSISTED UNIVERSE POPULATION & TESTING ===
axiom populate <universe> -t entities  # Generate lore, entities, and rules with an LLM
axiom test --golden                    # Run built-in test harness / golden step runner

# === MODS MANAGEMENT & STORE ===
axiom mods list                        # List installed mods, activation status, and API
axiom mods enable <mod_id>             # Enable a mod in user configuration
axiom mods disable <mod_id>            # Disable a mod in user configuration
axiom mods preset all|minimal          # Every mod, or just a chat and an AI
axiom mods install <file.axmod>        # Install a mod you received (file or folder)
axiom mods uninstall <mod_id>          # Remove it (a copy is kept aside)
axiom mods search <query> --repo URL   # A catalogue of mods, once somebody hosts one
axiom mods install <mod_id> --repo URL # Download from it, with SHA-256 verification
axiom mods update --repo URL           # Update the mods that came from it
axiom mods patches                     # Inspect declared bytecode and function patches

# === MOD AUTHORING & TESTING ===
axiom mod new <mod_id> [--type {content,hook,slot,data}] # Scaffold standard mod structure
axiom mod dev <mod_dir>/               # Live hot-reloading development loop for mods
axiom mod test <mod_path_or_axmod>     # Checks, unit tests & a short scripted game with the mod
axiom mod validate <mod_path>          # Statically validate mod.toml and patch targets
axiom mod pack <mod_dir>/              # Package mod into distributable .axmod archive
axiom mod generate "<instruction>"     # Generate complete mod via LLM with staged diff
```

---

## Extensible Modding Architecture (`.axmod`)

> **EN:** Axiom AI is built around an extensible plugin kernel (`axiom/kernel/`). Gameplay features, world rules, turn orchestration, memory, inference providers, and user interfaces are packaged as modular **mods** (`.axmod`) that can be enabled or disabled independently. The game turn itself (arbitration, narration prompt) is a mod. A mod can be made of text files only, with no code (`axiom mod new … --type content`).
>
> **FR :** Axiom AI repose sur un noyau de plugins extensible (`axiom/kernel/`). Les mécaniques de jeu, règles du monde, orchestration de tour, mémoire, fournisseurs d'IA et interfaces sont packagés sous forme de **mods** modulaires (`.axmod`) activables/désactivables individuellement. Le tour de jeu lui-même (arbitrage, prompt de narration) est un mod. Un mod peut être fait uniquement de fichiers texte, sans code (`axiom mod new … --type content`). Une limite actuelle : le code de l'interface web reste hors de son mod.

### System Topology / Cartographie du Système

```
                     ┌──────────────────────────────────────────────┐
                     │          Store Distant / Index JSON           │
                     │         (axiom mods search / install)        │
                     └──────────────────────┬───────────────────────┘
                                            │ Hash SHA-256
                                            ▼
┌──────────────────────────────────────────────────────────────────────────────────┐
│                             ÉCOSYSTÈME DE MODS (.axmod)                          │
├──────────────────────┬─────────────────────────────┬─────────────────────────────┤
│   MODÈLE DE MONDE    │     PIPELINE DE TOUR        │          MÉMOIRE            │
│     axiom.world      │        axiom.turn           │    axiom.rag (ChromaDB)     │
│   (Stats, Entités)   │   (Fabric API du moteur)    │ axiom.living_memory (Faits) │
├──────────────────────┼─────────────────────────────┼─────────────────────────────┤
│  MÉCANIQUES DE JEU   │     FOURNISSEURS & ART      │         INTERFACES          │
│      axiom.time      │       axiom.providers       │        axiom.ui.web         │
│   axiom.inventory    │     axiom.illustrations     │        axiom.ui.qt          │
│  core.stat_dynamics  │    (Gemini, Ollama, SD)     │         axiom.cli           │
└───────────┬──────────┴──────────────┬──────────────┴──────────────┬──────────────┘
            │ Hooks                   │ Slots (Collect, Chain, Excl)│ Patches (@patchable)
            ▼                         ▼                             ▼
┌──────────────────────────────────────────────────────────────────────────────────┐
│                              MICRO-NOYAU (axiom/kernel/)                         │
├──────────────────────────────────────────────────────────────────────────────────┤
│ • Chargeur & Résolveur DAG (Topologie, Conflits, Ordre utilisateur)              │
│ • Registre Central (Hooks, Slots typés, Services inter-mods)                     │
│ • Bus d'Exécution & Gel de Pas (step_patch_freeze, KernelStepContext)            │
│ • Persistance Transactionnelle (TurnWriteBatch, Époques de Session)              │
│ • Registre de Sauvegarde Déclaratif (EVENTS, STEP_KEYED, VERSIONED_KV, CUSTOM)   │
│ • CLI & Mode Sans Échec (--safe-mode natif sans UI)                              │
└──────────────────────────────────────────────────────────────────────────────────┘
```

### The 17 Official Mods (+ 1 Community Example) / Les 17 Mods Officiels (+ 1 Exemple Communautaire)

| Mod ID | Role & Responsibility / Rôle & Responsabilité | Key Anchor Points / Points d'ancrage | Persistence / Persistance |
| --- | --- | --- | --- |
| **`axiom.world`** | Entities, base stats, RulesEngine, locations / Entités, stats, règles et lieux | Hooks `gather_context`, `arbitrate_mutations` ; Slot `entity_types` | `events` (`Event_Log` / `State_Cache`) |
| **`axiom.turn`** | Narrative pipeline & tool-calls / Pipeline narratif & tool-calls | Hooks `execute_step`, `regenerate_step` ; Slots `prompt_sections`, `output_fields`, `llm_backend` | `events` (`Event_Log`) |
| **`axiom.minimal_chat`** | Minimal fallback chat pipeline (safe mode / all-off) / Pipeline de secours minimal | Hooks `execute_step`, `regenerate_step` ; Slot `llm_backend` | `events` (`Event_Log`) |
| **`axiom.companion`** | AI companion hero / Héros compagnon joué par l'IA | Hook `collect_intents` | Aucune |
| **`axiom.mod_creator`** | Writes mods with AI / Écrit des mods avec l'IA | Service `mod_creator` | Aucune |
| **`core.stat_dynamics`** | Passive stat evolution, fatigue decay / Décroissance des jauges | Hooks `arbitrate_stats`, `after_step` | `step_keyed_table` (`Modifier_Snapshots`) |
| **`axiom.time`** | Diegetic clock & Chronicler / Horloge causale & Chronicler | Hook `after_step` ; Service `time` ; Slot `output_fields` | `step_keyed_table` (`Timeline`, `Fired_Scheduled_Events`) |
| **`axiom.inventory`** | Nested container item tree / Arborescence de conteneurs | Service `inventory` ; Slot `output_fields` (`inventory_changes`) | `step_keyed_table` (`Inventory_Snapshots`) |
| **`axiom.rag`** | Local semantic memory (ChromaDB) / Mémoire vectorielle locale | Hook `after_step` ; Slot `prompt_sections` ; Service `rag` | `custom` (vector rollback/fork) |
| **`axiom.living_memory`** | Symbolic facts & mental models / Faits symboliques & modèles mentaux | Hook `after_step` ; Service `living_memory` | `step_keyed_table` (`Facts`, `Observations`, `Mental_Models`) |
| **`axiom.providers`** | Inference drivers (Gemini, Ollama, OpenAI, Claude, Venice, Fireworks, OpenRouter) / Pilotes d'inférence LLM | Slot `axiom.turn:llm_backend` ; Slot ouvert `axiom.providers:drivers` | Stateless / Aucune |
| **`axiom.illustrations`** | Scene illustrations (SD/ComfyUI/Gemini) / Génération d'images par tour | Hook `after_step` ; Service `illustrations` | `custom` (PNG cleanup/fork) |
| **`axiom.ui.web`** | Web SPA & local HTTP server / Serveur HTTP & interface Web SPA | Service `web_ui` ; Slots ouverts `side_panel`, `settings_tab` | Aucune |
| **`axiom.ui.qt`** | Native desktop GUI (PySide6) / Interface graphique native PySide6 | Service `qt_ui` ; Slots ouverts `sidebar_widget`, `settings_tab` | Aucune |
| **`axiom.cli`** | Interactive terminal game / Jeu textuel dans le terminal (`axiom play`) | Service `cli_play` | Aucune |
| **`axiom.help_system`** | In-app tooltips, Explain This Page & Doc Directory / Infobulles et aide intégrée | Service `help_system` | Aucune |
| **`axiom.sillytavern`** | SillyTavern character card importer / Import de cartes SillyTavern | Service `sillytavern` | Aucune |

*Included example mods (disabled by default):* `community.survival`, `community.market`, `community.duel`, `community.stray_dog`, `community.noir_narrator` — small mods to play with and to learn from ([mods guide](docs/guides/mods.md)).

### Mod Authoring & Tooling / Création de Mods

```bash
# 1. LLM Generation with staged diff / Génération LLM avec diff avant installation
axiom mod generate "Add a thirst mechanic that increases when traveling through the desert"

# 2. Manual scaffolding & live hot-reload / Échafaudage manuel & rechargement à chaud
axiom mod new myauthor.myfeature --type slot
axiom mod dev ~/AxiomAI/mods/myauthor.myfeature/

# 3. Test and pack archive / Tests unifiés et packaging
axiom mod test ~/AxiomAI/mods/myauthor.myfeature/
axiom mod pack ~/AxiomAI/mods/myauthor.myfeature/

# 4. Search & install from a store index (--repo)
axiom mods search "survival" --repo https://example.org/axiom-mods/index.json
axiom mods install community.survival --repo https://example.org/axiom-mods/index.json
```

### Canonical `main.py` Template / Modèle Canonique `main.py`

```python
from axiom.kernel.context import ModContext

def init(ctx: ModContext) -> None:
    # 1. Contribute to turn prompt / Injecter dans le prompt
    def inject_prompt(step_ctx):
        return {"position": "system", "depth": 50, "text": "Special rule: The player is thirsty."}
    ctx.contribute_slot("axiom.turn:prompt_sections", inject_prompt)

    # 2. Intercept LLM outputs / Traitement des sorties LLM
    def handle_output(data, turn_ctx):
        turn_ctx.write_batch.stage_event("thirst_update", {"value": data})
    ctx.contribute_slot("axiom.turn:output_fields", {
        "name": "thirst_level",
        "schema": 0,
        "instruction": "Updated thirst level (0-100).",
        "handler": handle_output,
    })

    # 3. Reversible patch if needed / Patch chirurgical réversible (D11)
    def patch_prompt(orig_fn, *args, **kwargs):
        messages = orig_fn(*args, **kwargs)
        if messages:
            messages[0]["content"] += "\n(Scorching Desert)"
        return messages
    # The target lives in another mod: declare it in mod.toml so that it is loaded first:
    #   [dependencies]
    #   "axiom.turn" = ">=1.0.0"
    ctx.patch("mods.axiom.turn.narrative_prompt:build_narrative_prompt", "around", patch_prompt)
```

### Compliance & Robustness Guarantees / Garanties de Robustesse

- **Isolated CI Test Batches:** Automated test suites in `.github/workflows/tests.yml` (`tests/` main batch, Qt Multimedia batch, and `mods/*/tests` batch) with autouse config/data isolation.
- **Golden Step Harness:** Deterministic multi-turn simulation, rewind, timeline fork, and `.axiomsave` reimport verification (`tests/test_golden_step.py`).
- **Core ↔ Mod Decoupling:** `axiom/` never imports `mods.`, `ui/`, or `workers/` (verified by `tests/test_mods_decoupling_and_effectivity.py`). *(The pip package made by `export_engine.py` carries three basic mods; see `export_engine.py`).*
- **Fail-Safe Startup:** Native `--safe-mode` flag across launchers (`python main.py --safe-mode`, `python main_web.py --safe-mode`, `axiom --safe-mode play ...`) loads only the essential official recovery set (interfaces, providers, and `axiom.minimal_chat`).

Full guides available: **[English Guide](docs/guides/mods.en.md)** | **[Guide en Français](docs/guides/mods.fr.md)**.

---

## Key Engine Features

- **Dual-Agent Architecture:** An *Arbitrator* (deterministic rule-enforcer) and a *Chronicler* (macro-world simulator) work together to keep the story grounded.
- **Event Sourcing & Rewind:** Every game event is logged. Rewind any session to any previous turn with perfect state reconstruction.
- **Universe-as-Code:** A universe is a plain-text source tree (TOML/Markdown) you can read, edit, version with git, and share; the SQLite `.db` is just a compiled cache. Hot reload (`axiom dev`) applies source edits to a running world without touching ongoing games.
- **Portable Worlds & Saves:** Export/import whole universes as `.axiom` archives and individual playthroughs as `.axiomsave` files. Saves live in their own files: duplicate, fork, rename, hand-edit, or share them freely.
- **Game Modes:** *Normal*, *Hardcore* (character death triggers permanent file deletion and memory wipe) and *Companion* (an AI-driven Hero plays alongside you, with its own decision model and enriched narrative context). Risky actions can be made *easier* or *harder*.
- **Causal Time:** A *Timekeeper* model estimates how much in-game time each action takes; the world clock, custom calendars and the Chronicler's "World Turns" all run on in-game minutes. Long journeys make the world move on without you.
- **AI Illustrations (optional):** Each turn can be illustrated via a local Stable Diffusion WebUI, ComfyUI, or Google Gemini Image backend; images follow their save through duplication, export, and rewind.
- **Spreadsheet Studio:** Powerful universe creator with bulk-editing, keyboard navigation, a Files tab over the source tree, and AI-assisted population: targeted generation with a diff preview before anything is written, plus in-game "canonization" of story events into universe lore.
- **Hybrid Memory (RAG + Living Memory):** Local semantic search via ChromaDB combined with lexical BM25 and structured facts/observations for deep, long-term consistency.
- **Resilient Free-Tier Usage:** Automatic retry with countdown on LLM quota errors (429), request-rate throttling, fallback model, and cancellable generations. Large AI population jobs resume where they stopped.
- **Architecture Optimized:**
  - *Headless Micro-Kernel:* All game logic lives in the `axiom` package (zero Qt): the GUI, the Web SPA, the terminal CLI, and your own scripts drive the exact same code.
  - *Lazy-Loading:* Heavy AI libraries (ChromaDB, Transformers) only load when needed, saving RAM on startup.
  - *Snapshots:* Periodic snapshots for near-instant state reconstruction in long campaigns.
  - *Context Pruning:* Heuristic entity filtering to support small local models (7B/8B) without context overflow.

---

## Community & Contributing

- 💬 **Discord:** Join the community at <https://discord.gg/ttyjqvX3tp> for discussions, universe sharing, and mod development.
- 💡 **Request a Feature:** Open an issue directly in the [issue tracker](https://github.com/Frosoore/AxiomAI/issues) or suggest it on our [website](https://frosoore.github.io/AxiomAI/#request).
- 🤝 **Contributing:** Contributions (bug fixes, new mods, UI enhancements, documentation) are welcome!
  1. Fork the repository.
  2. Create a feature branch: `git checkout -b feature/MyFeature`.
  3. Ensure all tests pass: `bash test.sh` (isolates Qt Multimedia tests that conflict when run in-process with the rest of `tests/`).
  4. Commit and push your changes.
  5. Open a Pull Request.

---

## License & Third-Party Mods

Distributed under the **GNU Affero General Public License v3.0 (or later)**. See `LICENSE` for details.

- **Attribution Notice:** Under AGPLv3 section 7(b), any redistribution must preserve the `NOTICE` file and credit the original project: *"Based on Axiom AI (https://github.com/Frosoore/AxiomAI) by Pinpanicaille and Frosoore."*
- **Third-Party Mods:** for now, every mod must be distributed under the AGPL-3.0-or-later.

---

## Acknowledgments

- Built for the Linux community and AI roleplaying enthusiasts.
- Inspired by the tabletop RPG tradition, Fabric/Forge modular architectures, and the sovereign power of local AI inference.
