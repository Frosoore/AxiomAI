"""mods/axiom.mod_creator/creator.py

Headless LLM-driven mod creation and modification engine.
Orchestrates prompt assembling, LLM invocation, writing into a preparation folder
(dossier de préparation, ~/.cache/AxiomAI/staged_mods/ by default — a plain folder
with no isolation), unified diff computation and a STATIC validation (Rule §12 & D14).

Nothing generated is executed before the user confirms: `generate_mod` only writes
files into the preparation folder, computes the diff and validates statically
(manifest, AST, known hook/slot names). The mod's code and tests run in
`apply_generated_mod`, i.e. after the user's "yes", before anything is installed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import difflib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import tempfile
import tomllib
from typing import Any

from axiom.backends.base import LLMBackend, LLMMessage
from axiom.config import AppConfig, load_config, resolve_extraction_model
from axiom.kernel.api import KERNEL_API, PUBLIC_HOOKS, PUBLIC_SLOTS
from axiom.kernel.loader import get_official_mods_dir
from axiom.kernel.manifest import _MOD_ID_REGEX, ModManifest, load_manifest
from axiom.kernel.tester import ModTestResult, test_mod, validate_mod_static
from axiom.logger import logger
from axiom.mod_data import check_mod


class ModTestsFailedError(RuntimeError):
    """Raised by apply_generated_mod when the mod's tests fail (nothing is installed)."""


class ModRefusedError(ValueError):
    """The AI will not write what was asked; the message is its reason, for the player."""


class ModTooLongError(ValueError):
    """The answer of the AI was cut: asking the same thing again would not help."""


def _catalogue_text() -> str:
    hooks = "\n".join(f"  - `{name}`: {doc}" for name, doc in PUBLIC_HOOKS.items())
    slots = "\n".join(f"  - `{name}` ({rule}): {doc}" for name, (rule, doc) in PUBLIC_SLOTS.items())
    return f"- Hooks (the ONLY ones fired by Axiom):\n{hooks}\n- Slots (the ONLY ones read by Axiom):\n{slots}"


_SYSTEM_PROMPT_TEMPLATE = """You are Axiom AI's Mod Architect. You generate complete, fully functional mods for Axiom AI.
Axiom AI is an extensible, headless roleplaying and simulation engine.

### Formal Specification for mod.toml:
```toml
[mod]
id = "<author>.<name>"         # Strictly namespaced (e.g. 'community.hunger')
version = "0.1.0"               # Valid SemVer
axiom_api = __KERNEL_API__                   # Integer, must be __KERNEL_API__
name = "<Human Name>"
description = "<Description>"
author = "<Author Name>"

[contributes]
hooks = ["axiom.step:after_step"] # Hooks used (only names from the list below)
slots = ["axiom.turn:prompt_sections"] # Slots contributed to (only names from the list below)

[provides_slots]                # Optional custom slots declared by this mod
"<mod_id>:<slot_name>" = "collect" # Rule: 'collect', 'chain' or 'exclusive'

[dependencies]                  # Optional dependencies
# "axiom.turn" = ">=1.0.0"

[storage]                       # Save data of the mod (rewound/forked by Axiom, no code needed)
# hunger = { policy = "versioned_kv" }   # read/written with ctx.store
```

### Public ModContext API (init(ctx: ModContext)):
- `ctx.mod_id`: The ID of this mod.
- `ctx.register_hook(hook_name: str, callback: Callable[[Any], Any]) -> None`
- `ctx.contribute_slot(slot_name: str, contribution: Any) -> None`
- `ctx.declare_slot(slot_name: str, rule: SlotRule = SlotRule.COLLECT) -> None`
- `ctx.register_service(service_name: str, service: Any) -> None`
- `ctx.get_service(service_name: str) -> Any | None`
- `ctx.get_slot(slot_name: str) -> Any`, `ctx.invoke_hook(hook_name: str, *args) -> list`
- `ctx.spawn_job(target: Callable, *args) -> Thread` (stop when `ctx.should_stop()`)
- `ctx.patch(target: str, patch_type: PatchType, handler: Callable, priority: int = 100) -> None`
  (target 'module:function' or 'module:Class.method'; an unknown target is an error)
- `ctx.store.get(turn_ctx, key, default)` / `ctx.store.set(turn_ctx, key, value)` /
  `ctx.store.delete(turn_ctx, key)`: save data of this mod (JSON values), written with the
  turn and rewound/forked with the save. Declare it in `[storage]` as `versioned_kv`.
- `ctx.journal.register_reducer(name, reducer, initial)` in init, with a pure
  `reducer(state, event) -> state` (`event`: type, payload, step, target); then
  `ctx.journal.emit(turn_ctx, event_type, payload)` and `ctx.journal.state(turn_ctx, name)`:
  a history of this mod's own events, rewound/forked too. Declare it as `events`.

### Official Hooks & Slots (any other `axiom.*` name is refused: it would never be called):
__CATALOGUE__

Hook callbacks receive the turn context object (attributes such as `save_id`, `turn_id`,
`user_input`, `elapsed_minutes`, `write_batch`). In `axiom.step:after_step`, `new_time` is the date of the game
(minutes since its beginning at 00:00 of day 1): use it for day and night, do not count time yourself.

### Reference Examples:
Example 1 (after-step hook):
```python
# main.py
from typing import Any
from axiom.kernel.context import ModContext

def on_after_step(turn_ctx: Any) -> None:
    # Perform decay or step cleanup
    pass

def init(ctx: ModContext) -> None:
    ctx.register_hook("axiom.step:after_step", on_after_step)
```

Example 2 (hunger gauge that drops with time; mod.toml declares
`[storage] hunger = { policy = "versioned_kv" }`):
```python
# main.py
from typing import Any
from axiom.kernel.context import ModContext

def init(ctx: ModContext) -> None:
    def hunger_section(turn_ctx: Any):
        hunger = ctx.store.get(turn_ctx, "hunger", 100)
        return ("system", 0, f"The player's hunger is {hunger}/100 (0 = starving).")

    def on_hunger_delta(value: Any, turn_ctx: Any) -> None:
        # Parsed value of the 'hunger_delta' field of the LLM output (eating, etc.)
        hunger = ctx.store.get(turn_ctx, "hunger", 100)
        ctx.store.set(turn_ctx, "hunger", max(0, min(100, hunger + int(value))))

    def on_after_step(turn_ctx: Any) -> None:
        # Time passes: -1 hunger per 30 in-game minutes
        hunger = ctx.store.get(turn_ctx, "hunger", 100)
        drop = int(getattr(turn_ctx, "elapsed_minutes", 0) or 0) // 30
        ctx.store.set(turn_ctx, "hunger", max(0, hunger - drop))

    ctx.contribute_slot("axiom.turn:prompt_sections", hunger_section)
    ctx.contribute_slot("axiom.turn:output_fields", {
        "name": "hunger_delta",
        "schema": 0,
        "instruction": "When the player eats or starves, report the hunger change (+/- integer).",
        "handler": on_hunger_delta,
    })
    ctx.register_hook("axiom.step:after_step", on_after_step)
```

### Changing a stat of the game from code
The stats of the game (Health, Coin, Energy...) belong to the world: never keep your own copy of one in `ctx.store`. In
`axiom.step:after_step`, `turn_ctx.all_stats` gives the values (texts) of every character, and a change is an event:
```python
player = turn_ctx.player_entity_id
health = turn_ctx.all_stats.get(player, {}).get("Health")
if health is not None:  # not every world has it
    turn_ctx.write_batch.events.append((turn_ctx.save_id, turn_ctx.turn_id, "stat_change", player,
                                        {"entity_id": player, "stat_key": "Health", "delta": -min(2, max(0, float(health)))}))
```
Count by the time elapsed (`elapsed_minutes`), not by the turn: a turn lasts from a minute to several days.

### A setting the player can choose
Only when the request asks for one. Slot `axiom.ui.web:settings_tab`; the value is read each time it is needed:
```python
ctx.contribute_slot("axiom.ui.web:settings_tab", {"id": "<mod_id>", "title": "Pirate voice", "fields": [
    {"key": "strength", "label": "Strength, from 1 to 3", "type": "number", "default": 2}]})  # or "text", "bool"
strength = ctx.config.get("strength", 2)  # the player may have typed anything: check it
```

### What costs a lot, the player may turn down
Long instructions sent at every turn, one more request to the AI, heavy work: declare each as an option in `init`, and
read it every time it is needed. Most mods have none: add no option for a short prompt section.
```python
from axiom.options import SLOT, option_value  # SLOT is "axiom.options:entries", to list in `slots`

ctx.contribute_slot(SLOT, {"name": "long_weather", "title": "Weather told at every turn", "normal": True, "light": False,
                           "saves": ["prompt"], "loses": "The narrator forgets the weather more often."})
if option_value("<author>.<name>:long_weather", True): ...
```
`saves` lists what is spared ("prompt", "requests", "memory"). `title` and `loses` are read by the player.

### What makes a mod good for the player (they cannot read code):
- Every text the player can see (name, description, panel titles and lines, button labels, messages, names of
  things the mod invents) is written in the language of the request. Plain text only: no Markdown, no HTML.
- Whatever the mod counts or remembers (a gauge, money owed, a reward list, the weather) is shown in an
  `axiom.ui.web:side_panel`, with what it means and when something happens ("Bounty 15 / hunters at 50"),
  from the first turn, before anything was saved.
- The narrator only knows what you write to it: when a field expects an id or a fixed word, list every accepted
  value in its instruction. A handler gets whatever the AI wrote, null and text included: ignore what it cannot
  use, never let it raise (`try: n = int(value) except (TypeError, ValueError): return`).
- Worlds differ: the money or health stat may have another name or not exist. Look it up in `turn_ctx.all_stats`
  without assuming it, and when it is missing keep your own count or say so in the panel.
- A way of telling (an accent, a mood): the story is told in the player's own language, so describe the voice (whose it is,
  its rhythm, its images, its oaths "in the language of the story") and never list English words. Say that the narration
  itself takes it in every paragraph, even if the story so far was told otherwise, and give one short example. Return it as
  `("in_chat", 0, text)`, next to the player's action: among the long instructions of the beginning, it is not followed.
- Things that happen "at" an amount or a date must happen by themselves: tell the narrator, in a prompt section,
  what to make happen now.
- A panel's `render(session)` and a button's `on_click(session)` have no date, stats or turn: only
  `ctx.store.get(session, ...)`. Save in `after_step` whatever the panel must show (the day, a count).
- Most turns last 1 to 10 minutes. Whatever moves with time adds up the minutes and keeps the rest
  (`total = ctx.store.get(turn_ctx, "minutes", 0) + turn_ctx.elapsed_minutes`): `elapsed // 15` stays at 0 for ever.
- Chance that decides an action is drawn BEFORE the story: in the prompt section of the turn, seeded so that telling
  the turn again gives the same (`random.Random(f"{turn_ctx.save_id}:{turn_ctx.turn_id}")`), with what each result
  means ("if the player tries something risky, they rolled 7 of 20: below 10 it fails"). Drawn from an output field, it
  comes after the story and decides nothing. Remember it in `after_step` to show it in a panel.
- What only the story knows (is the player indoors, did they eat, were they seen stealing) is asked to the narrator with
  an output field that says exactly when to fill it, with examples ("-15 for a theft, -5 for a lie, 10 for a favour;
  0 when nobody is concerned"); never guess it from the name of a place.
- Nothing is shown that the mod does not really count.
- A mod stays in its game: no network, no file, no other program, nothing about the player's other games or their
  person. When the request asks for that, leave it out and say so in the description; when nothing else is left, answer
  only {"refused": "<one plain sentence that says why, in the language of the request>"}.
- What is used once (a dice roll, a warning) is deleted by the turn that used it.
- A button's `on_click(session)` saves with `ctx.store.set(session, ...)` and returns a short sentence. In tests:
  `ctx.slots["axiom.ui.web:action_button"][0]["on_click"](turn)`.

### Mods without code (preferred whenever they are enough):
A character who follows the player, a tone, a house rule the narrator applies by himself need NO code: put them
in `data/prompts/`. 
When the request only adds content (lore, stats, rules, characters, places, objects, dated events, a narration style), write NO main.py, no tests, no
`[contributes]`: only mod.toml and files under `data/` (no other file is accepted there). They apply to every universe.
- `data/lore/<name>.md`: a header between two `+++` lines (TOML: name, category, keywords = "a, b"), then the text.
- `data/stats/definitions.toml`: `[[definitions]]` with stat_id, name, description, value_type = "numeric" or
  "categorical", applies_to = ["player"], temporary = false, parameters = { min = 0, max = 100, start = 100 }.
- `data/rules/<name>.toml`: rule_id, target_entity = "player", `[conditions]` with stat, comparator
  (<=, >=, ==, !=, <, >), value; one `[[actions]]` or more: type = "stat_change" (stat, delta), "stat_set" or
  "set_status" (stat, value).
- `data/entities/<id>.toml`: one character. entity_id (snake_case), entity_type = "npc" or "faction", name,
  description, then `[stats]` with text values, e.g. Location = "<location_id>" or Location = "start".
- `data/locations/map.toml`: `[[locations]]` with location_id (snake_case), name, scale (country, zone, city, district,
  building, room or poi), description, optional parent_id; `[[connections]]` with source_id, target_id, distance_km (integer).
  A mod is played in any universe and does not know its map: the word "start" is the place where the player begins. Always
  connect at least one new place to "start", or nobody can go there. Mention a new place in `data/lore/` too.
- `data/items/<id>.toml`: one object. item_id (snake_case), name, description (needed: the narrator reads it),
  category, is_container = false.
- `data/events/<id>.toml`: event_id, trigger_minute (integer, in-game minutes since the beginning), title, description.
- `data/prompts/<name>.md`: instructions for the narrator, in plain text.
Something that changes by itself every turn, or a new button or panel, needs code. A mod with code may have `data/` files too.

### Tests of a mod with code:
Keep them SHORT: 2 to 5 tests, under 60 lines in all, on the behaviour the player notices. Axiom itself then plays a few
turns with the mod, rewinds and turns it off: do not test that, nor what happens without Axiom (it is always importable).
Use the stand-ins of `axiom.testing.mod_fakes` as below, never your own version of them, never a `dict` in place of `store`:
- `FakeContext()` is the `ctx` of `init`. `ctx.run_hook(name, turn)` calls your hooks; `ctx.store.values` (a dict) is
  what you saved; `ctx.prompt_text(turn)` is the text you add to the prompt; `ctx.answer_field(name, value, turn)` plays
  the answer of the AI to one of your output fields; `ctx.journal.events` lists what you emitted.
- `fake_turn(elapsed_minutes=60, total_mins=480)` is one turn (`new_time` is their sum); any attribute can be given.
- `stat_changes(turn)` is the sum of your "stat_change" events, e.g. {"Health": -2}; {} when there is none.
```python
# tests/test_hunger.py
import importlib.util
from pathlib import Path

from axiom.testing.mod_fakes import FakeContext, fake_turn, stat_changes

spec = importlib.util.spec_from_file_location("hunger_main", Path(__file__).resolve().parents[1] / "main.py")
main = importlib.util.module_from_spec(spec)
spec.loader.exec_module(main)

def test_hunger_drops_with_time():
    ctx = FakeContext()
    main.init(ctx)
    turn = fake_turn(elapsed_minutes=60)
    ctx.run_hook("axiom.step:after_step", turn)
    assert ctx.store.values["hunger"] == 98
    assert "98/100" in ctx.prompt_text(turn)
    assert stat_changes(turn) == {}
```
Chance: set the value you want in `ctx.store.values` before the call, never rely on a random draw.

### Output Format Requirement:
You MUST respond with a single valid JSON object containing:
{
  "mod_id": "<author>.<name>",
  "files": {
    "mod.toml": "<content of mod.toml>",
    "main.py": "<content of main.py>",
    "tests/test_<name>.py": "<content of unit test>"
  }
}
(a mod without code has "data/..." files instead of main.py and tests)
or, for a request that a mod may not do, this object alone, without mod_id nor files:
{"refused": "<one plain sentence that says why, in the language of the request>"}
Do NOT wrap the JSON in commentary or extra text outside the JSON.
"""


def build_system_prompt() -> str:
    """System prompt of the creator, built from the single public catalogue."""
    return (
        _SYSTEM_PROMPT_TEMPLATE.replace("__KERNEL_API__", str(KERNEL_API))
        .replace("__CATALOGUE__", _catalogue_text())
    )


@dataclass
class ModGenerationResult:
    """Structured report returned by the mod generation engine (Rule §12 & D14)."""

    mod_id: str
    staged_dir: Path
    manifest: ModManifest
    file_diffs: dict[str, str]
    # Static validation only (manifest, AST, hook/slot names): no generated code was run.
    validation_passed: bool
    error_report: str | None = None

    @property
    def tests_passed(self) -> bool:
        """Backward-compatible alias of `validation_passed` (static validation, nothing executed)."""
        return self.validation_passed

    @property
    def has_code(self) -> bool:
        """True if installing it brings Python that will run in the game (its tests aside)."""
        return any(
            path.endswith(".py") and not path.startswith("tests/") and "+++ /dev/null" not in diff
            for path, diff in self.file_diffs.items()
        )


_MAX_TOKENS = 32000  # a reasoning model spends most of it before writing
_SMALLER_MAX_TOKENS = 16000  # the most that some models accept
_ATTEMPTS = 3
_LANGUAGE = (  # said next to the request: in the long instructions alone, the AI forgets it
    "Whatever the player will read (name, description, titles, panel lines, settings, buttons, messages, names of things) "
    "and whatever the mod tells the narrator must be in "
    "the language of the request above, not in English unless the request is in English. A request that only wants what a mod "
    'may not do (Internet, files, other games) gets {"refused": "<why, in that language>"} and no mod.'
)
_MAX_PROBLEM = 6000
#: The mods shipped as examples: the only shipped ones the player may ask to change (as a copy).
_EXAMPLES = "community."


def _ask(llm: LLMBackend, messages: list[LLMMessage]) -> dict[str, Any]:
    """One answer of the AI, as a dict."""
    from axiom.backends.base import LLMConnectionError

    # A whole mod is long: the default limit of some backends (1024) always cuts it.
    for _ in range(2):  # an AI that goes round in circles once usually answers the next time
        try:
            resp = llm.complete(messages, temperature=0.2, max_tokens=_MAX_TOKENS)
        except LLMConnectionError as err:
            if "token" not in str(err).lower():
                raise
            resp = llm.complete(messages, temperature=0.2, max_tokens=_SMALLER_MAX_TOKENS)
        if getattr(resp, "finish_reason", "") != "length":
            break
    else:
        from core.localization import tr
        raise ModTooLongError(tr("mod_creator_too_long"))
    raw_content = resp.content or resp.narrative_text or ""

    # Real LLM backends (GeminiClient, UniversalClient, OllamaClient) run
    # parse_tool_call(), which strips the JSON object out of narrative_text and
    # stores the parsed dict in resp.tool_call. Prefer a valid tool_call dict
    # when raw_content has been stripped empty (or lacks the mod payload).
    tool_call = getattr(resp, "tool_call", None)
    if isinstance(tool_call, dict) and ("mod_id" in tool_call or "files" in tool_call):
        return tool_call
    try:
        data = _parse_llm_json(raw_content)
    except Exception as err:
        if isinstance(tool_call, dict) and tool_call:
            # A last brace forgotten by the AI: only the inner object, the files, could be read.
            return {"files": tool_call} if all("." in str(name) for name in tool_call) else tool_call
        raise ValueError(f"LLM returned invalid or unparseable JSON: {err}\nRaw output:\n{raw_content}") from err
    if not isinstance(data, dict):
        raise ValueError("The answer of the LLM is not a JSON object.")
    return data


def _fix_request(problem: str) -> str:
    return (
        f"This mod does not pass the checks of Axiom:\n{problem[-_MAX_PROBLEM:]}\n\n"
        "Find the cause and correct it: the mod when it is wrong, the test when the test is wrong. Do not remove a test "
        "to hide a real fault. Answer with the same JSON object, beginning with \"cause\": two or three sentences that follow "
        "the failing line step by step in main.py (which value it gives, where it was saved or not) and say what must change. "
        'Then "files" holds only the files that change (complete content; leave out the others), and null for a file to delete.'
    )


def get_default_staged_mods_dir() -> Path:
    """Return the default root of the preparation folders (one per generated mod)."""
    env_dir = os.environ.get("AXIOM_STAGED_MODS_DIR")
    if env_dir:
        return Path(env_dir).resolve()
    from axiom import paths
    if paths._data_root_override is not None or os.environ.get("AXIOM_DATA_DIR"):
        return (paths._data_root() / "staged_mods").resolve()
    return (paths.get_app_cache_dir() / "staged_mods").resolve()


def _parse_llm_json(raw_text: str) -> dict[str, Any]:
    """Parse JSON payload from LLM response, stripping markdown wrappers if present."""
    text = raw_text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()

    first_brace = text.find("{")
    last_brace = text.rfind("}")
    if first_brace != -1 and last_brace != -1 and last_brace > first_brace:
        candidate = text[first_brace : last_brace + 1]
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            pass

    return json.loads(text)


def _compute_file_diff(
    rel_path: str,
    new_content: str,
    existing_mod_dir: Path | None,
) -> str:
    """Generate a readable unified diff for a generated file."""
    new_lines = new_content.splitlines(keepends=True)
    if not new_lines or not new_lines[-1].endswith("\n"):
        new_lines = [line + ("\n" if not line.endswith("\n") else "") for line in new_lines]

    old_file = (existing_mod_dir / rel_path) if existing_mod_dir else None
    if old_file and old_file.is_file():
        old_lines = old_file.read_text(encoding="utf-8").splitlines(keepends=True)
        from_file = f"a/{rel_path}"
    else:
        old_lines = []
        from_file = "/dev/null"

    to_file = f"b/{rel_path}"
    diff_lines = list(
        difflib.unified_diff(
            old_lines,
            new_lines,
            fromfile=from_file,
            tofile=to_file,
        )
    )
    return "".join(diff_lines) if diff_lines else f"--- {from_file}\n+++ {to_file}\n@@ (identical) @@\n"


def _safe_relative_path(rel_path: Any) -> PurePosixPath:
    """Validate a file path proposed by the LLM: relative, inside the preparation folder."""
    if not isinstance(rel_path, str) or not rel_path.strip():
        raise ValueError(f"Invalid file path in LLM payload: {rel_path!r}")
    norm = rel_path.replace("\\", "/")
    pure = PurePosixPath(norm)
    if pure.is_absolute() or norm.startswith("/") or (len(norm) > 1 and norm[1] == ":"):
        raise ValueError(f"Refused absolute file path from LLM: '{rel_path}'")
    if any(part in ("..", "") for part in norm.split("/")):
        raise ValueError(f"Refused file path leaving the preparation folder: '{rel_path}'")
    return pure


def _files_of(folder: Path) -> list[Path]:
    """The files that make the mod. Not the hidden ones (.env, .git) nor what tools and links bring in:
    the AI service would read them, and they may hold keys."""
    found: list[Path] = []
    for path in sorted(folder.iterdir()):
        if path.name.startswith(".") or path.is_symlink() or path.name in ("__pycache__", "node_modules"):
            continue
        if path.is_file():
            found.append(path)
        elif path.is_dir() and not (path / "pyvenv.cfg").exists():
            found += _files_of(path)
    return found


def _read_mod(folder: Path) -> tuple[dict[str, str], dict[str, bytes]]:
    """The files of a mod: the texts, shown to the AI, and the others (pictures), kept as they are."""
    texts: dict[str, str] = {}
    others: dict[str, bytes] = {}
    for path in _files_of(folder):
        raw, name = path.read_bytes(), path.relative_to(folder).as_posix()
        try:
            texts[name] = raw.decode("utf-8").replace("\r\n", "\n")
        except UnicodeDecodeError:
            others[name] = raw
    return texts, others


def generate_mod(
    prompt: str,
    llm_backend: LLMBackend | None = None,
    staged_mods_base_dir: Path | str | None = None,
    target_mods_dir: Path | str | None = None,
    system_prompt: str | None = None,
) -> ModGenerationResult:
    """Generate or update a mod from a natural language instruction, into a preparation folder.

    Nothing generated is executed here: the result carries the diff and a static
    validation only. Tests run in `apply_generated_mod`, after confirmation. The AI is
    shown the mistakes found by that validation and gets two more tries.

    Args:
        prompt: Natural language user instruction.
        llm_backend: Optional pre-configured LLM backend (for testing or overrides).
        staged_mods_base_dir: Optional custom root of the preparation folders.
        target_mods_dir: Installed mods folder to diff against (default: user mods folder).
        system_prompt: Optional override for system prompt.

    Raises:
        ValueError: invalid LLM payload, or a file path leaving the preparation folder
            (nothing is written in that case).
    """
    messages: list[LLMMessage] = [
        {"role": "system", "content": system_prompt or build_system_prompt()},
        {"role": "user", "content": f"Generate an Axiom AI mod for this specification:\n{prompt}\n\n{_LANGUAGE}"},
    ]
    return _generate(messages, {}, None, llm_backend, staged_mods_base_dir, target_mods_dir)


def fix_mod(
    staged_dir: Path | str,
    problem: str,
    llm_backend: LLMBackend | None = None,
    target_mods_dir: Path | str | None = None,
) -> ModGenerationResult:
    """Ask the AI to correct a prepared mod that `apply_generated_mod` refused (``problem``).

    Same rules as `generate_mod`: nothing is executed, the corrected files wait for a new
    confirmation in the same preparation folder.
    """
    source = Path(staged_dir).resolve()
    files, kept = _read_mod(source)
    messages: list[LLMMessage] = [
        {"role": "system", "content": build_system_prompt()},
        {"role": "user", "content": "Here is an Axiom AI mod:\n"
            + json.dumps({"mod_id": source.name, "files": files}, ensure_ascii=False)
            + "\n\n" + _fix_request(problem)},
    ]
    return _generate(messages, files, source.name, llm_backend, source.parent, target_mods_dir, kept)


def can_change(mod_id: str, path: Path | str) -> bool:
    """True for a mod of the player and for an example. The official mods hold the game together
    and are loaded first: what one wants different there is a new mod."""
    from axiom.kernel.store import is_removable

    return is_removable(path) or mod_id.startswith(_EXAMPLES)


def _as_a_copy(texts: dict[str, str], old_id: str, new_id: str) -> dict[str, str]:
    """An example under the name of the player: the original would be loaded in its place.
    The two exclude each other, or everything would happen twice."""
    texts = {name: text.replace(old_id, new_id) for name, text in texts.items()}
    line, toml = f'conflicts = ["{old_id}"]', texts["mod.toml"]
    if "[ordering]" in toml:
        toml = toml.replace("[ordering]", f"[ordering]\n{line}", 1)
    else:
        toml = f"{toml.rstrip()}\n\n[ordering]\n{line}\n"
    # The player asks for it: it is not an example turned off.
    return {**texts, "mod.toml": toml.replace("enabled_by_default = false", "enabled_by_default = true")}


def change_mod(
    mod_id: str,
    prompt: str,
    llm_backend: LLMBackend | None = None,
    staged_mods_base_dir: Path | str | None = None,
    target_mods_dir: Path | str | None = None,
) -> ModGenerationResult:
    """Ask the AI for a version of an installed mod changed as ``prompt`` says.

    As in `generate_mod`, nothing is executed nor installed: the diff with the present version
    waits for the player. A mod of the player keeps its id (its saves go on), an example becomes a copy.
    """
    from axiom.kernel.loader import discover_mods
    from axiom.kernel.store import is_removable, safe_extract_zip

    paths = {m.id: p for m, p in discover_mods()}
    if mod_id.startswith(_EXAMPLES) and (copy := "my." + mod_id.split(".", 1)[1]) in paths:
        mod_id = copy  # changed once already: the second change adds to the first
    path = paths.get(mod_id)
    if path is None:
        raise ValueError(f"No installed mod is called '{mod_id}'.")
    if not can_change(mod_id, path):
        raise ValueError(f"'{mod_id}' is an official mod: ask for a new mod that adds what you want.")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        folder = safe_extract_zip(path, tmp) if path.is_file() else path
        texts, kept = _read_mod(folder)
        new_id = mod_id
        if not is_removable(path):
            new_id = "my." + mod_id.split(".", 1)[1]
            texts = _as_a_copy(texts, mod_id, new_id)
        messages: list[LLMMessage] = [
            {"role": "system", "content": build_system_prompt()},
            {"role": "user", "content": "Here is an Axiom AI mod that the player uses:\n"
                + json.dumps({"mod_id": new_id, "files": texts}, ensure_ascii=False)
                + f"\n\nChange it as the player asks:\n{prompt}\n\n{_LANGUAGE} "
                "Change only what the request needs and keep the rest as it is. Keep the mod_id. Raise the version. Games in "
                "progress use this mod: keep the names of its [storage] entries, of its store keys and of its events, and "
                "accept the values already saved. Update its description and its tests when they are no longer true, and its "
                'locales/ in every language present. Answer with the same JSON object; "files" may hold only the files that '
                "change (complete content), and null for a file to delete."},
        ]
        return _generate(messages, texts, new_id, llm_backend, staged_mods_base_dir, target_mods_dir, kept,
                         changed_from=folder)


def _id_in(files: dict[str, Any]) -> str | None:
    try:
        return str(tomllib.loads(files["mod.toml"])["mod"]["id"])
    except (KeyError, TypeError, ValueError):
        return None


def _generate(
    messages: list[LLMMessage],
    files: dict[str, Any],
    mod_id: str | None,
    llm_backend: LLMBackend | None,
    staged_mods_base_dir: Path | str | None,
    target_mods_dir: Path | str | None,
    kept: dict[str, bytes] | None = None,
    changed_from: Path | None = None,
) -> ModGenerationResult:
    """``kept``: files the AI does not see. ``changed_from``: the mod it changes, whose id stays."""
    if llm_backend is None:
        cfg = load_config()
        model = resolve_extraction_model(cfg)
        from axiom.session import resolve_llm_backend  # axiom.providers only (M8)
        llm_backend = resolve_llm_backend(cfg, model_override=model)

    for attempt in range(1, _ATTEMPTS + 1):
        answer: Any = None
        try:
            answer = _ask(llm_backend, messages)
            if answer.get("refused") and not answer.get("files"):
                raise ModRefusedError(str(answer["refused"])[:600])
            changed = answer.get("files")
            if isinstance(changed, dict):
                refused = ""
                for path, text in changed.items():  # a refused file must not stay for the next tries
                    try:
                        _safe_relative_path(path)
                        if text is not None and not isinstance(text, str):
                            raise ValueError(f"Content of '{path}' must be a string.")
                    except ValueError as err:
                        refused = refused or str(err)
                        continue
                    files = {**files, path: text}
                files = {path: text for path, text in files.items() if text is not None}
                if refused:
                    raise ValueError(refused)
            if changed_from is None:
                mod_id = answer.get("mod_id") or mod_id or _id_in(files)
            result = _stage({"mod_id": mod_id, "files": files}, staged_mods_base_dir, target_mods_dir, kept, changed_from)
            if result.validation_passed or attempt == _ATTEMPTS:
                return result
            problem = result.error_report or ""
        except (ModTooLongError, ModRefusedError):
            raise
        except ValueError as err:
            if attempt == _ATTEMPTS:
                raise
            problem = str(err)
        logger.info("Generated mod refused (try %d): %s", attempt, problem[:300])
        messages = [
            *messages,
            {"role": "assistant", "content": json.dumps(answer, ensure_ascii=False) if answer else "(unreadable answer)"},
            {"role": "user", "content": _fix_request(problem)},
        ]
    raise AssertionError("unreachable")


def _stage(
    data: dict[str, Any], staged_mods_base_dir: Path | str | None, target_mods_dir: Path | str | None,
    kept: dict[str, bytes] | None = None, changed_from: Path | None = None,
) -> ModGenerationResult:
    """Write the files of an answer into the preparation folder and check them, running nothing."""
    mod_id = data.get("mod_id")
    if not isinstance(mod_id, str) or not _MOD_ID_REGEX.match(mod_id) or ".." in mod_id:
        raise ValueError(f"LLM produced invalid mod_id '{mod_id}'. Must be namespaced like 'author.name'.")
    if (get_official_mods_dir() / mod_id).exists():
        raise ValueError(f"'{mod_id}' is the id of a mod shipped with Axiom, which would be loaded instead: choose another mod_id.")

    files = data.get("files")
    if not isinstance(files, dict) or "mod.toml" not in files:
        raise ValueError("LLM payload missing 'files' dictionary or required 'mod.toml'.")

    # Validate every path BEFORE writing anything.
    safe_files: dict[str, str] = {}
    for rel_path, content in files.items():
        pure = _safe_relative_path(rel_path)
        if not isinstance(content, str):
            raise ValueError(f"Content of '{rel_path}' must be a string.")
        safe_files[pure.as_posix()] = content

    base_staged = Path(staged_mods_base_dir).resolve() if staged_mods_base_dir else get_default_staged_mods_dir()
    staged_dir = (base_staged / mod_id).resolve()
    if base_staged not in staged_dir.parents:
        raise ValueError(f"Refused preparation folder outside {base_staged}: {staged_dir}")
    if staged_dir.exists():
        shutil.rmtree(staged_dir)
    staged_dir.mkdir(parents=True, exist_ok=True)

    for rel_path, content in safe_files.items():
        file_path = (staged_dir / rel_path).resolve()
        if staged_dir not in file_path.parents:
            shutil.rmtree(staged_dir, ignore_errors=True)
            raise ValueError(f"Refused file path leaving the preparation folder: '{rel_path}'")
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(content, encoding="utf-8")
    for rel_path, raw in (kept or {}).items():
        if rel_path not in safe_files:
            (staged_dir / rel_path).parent.mkdir(parents=True, exist_ok=True)
            (staged_dir / rel_path).write_bytes(raw)

    # Static validation only: nothing of the generated code is executed (§12).
    validation: ModTestResult = validate_mod_static(staged_dir)
    if validation.manifest is None:
        raise ValueError("Generated manifest is invalid: " + "; ".join(validation.errors))
    manifest = validation.manifest
    errors = validation.errors + check_mod(staged_dir)
    if manifest.id != mod_id:
        errors.append(f"mod_id '{mod_id}' does not match the manifest id '{manifest.id}'.")

    # Compute diff against the mod it changes, or the installed mod if present
    existing_dir = changed_from or _resolve_target_mods_dir(target_mods_dir) / manifest.id
    if not existing_dir.is_dir():
        existing_dir = None

    file_diffs: dict[str, str] = {}
    for rel_path, content in safe_files.items():
        file_diffs[rel_path] = _compute_file_diff(rel_path, content, existing_dir)
    if existing_dir is not None:
        for old_file in _files_of(existing_dir):
            rel = old_file.relative_to(existing_dir).as_posix()
            if rel not in safe_files and rel not in (kept or {}):
                file_diffs[rel] = f"--- a/{rel}\n+++ /dev/null\n@@ file removed @@\n"

    return ModGenerationResult(
        mod_id=mod_id,
        staged_dir=staged_dir,
        manifest=manifest,
        file_diffs=file_diffs,
        validation_passed=not errors,
        error_report="\n".join(errors) if errors else None,
    )


def _resolve_target_mods_dir(target_mods_dir: Path | str | None) -> Path:
    if target_mods_dir is None:
        from axiom.kernel.loader import get_user_mods_dir
        return get_user_mods_dir()
    return Path(target_mods_dir).resolve()


def apply_generated_mod(
    staged_dir: Path | str,
    target_mods_dir: Path | str | None = None,
    compile_axmod: bool = True,
    enable_in_config: bool = True,
    run_tests: bool = True,
    expected_mod_id: str | None = None,
) -> tuple[Path, Path | None]:
    """Install a prepared mod after the user's confirmation (Rule §12 & D14).

    Order: static validation, then the mod's tests (`test_mod`, which executes its code:
    this is the first execution, after confirmation), then a clean replacement of the
    installed folder (old files do not survive), optional .axmod next to the
    preparation folder, and activation in the config.

    Raises:
        ModTestsFailedError: validation or tests failed; nothing is installed.

    Returns:
        (installed_dir, axmod_path)
    """
    import threading
    src_dir = Path(staged_dir).resolve()
    if not src_dir.is_dir() or not (src_dir / "mod.toml").is_file():
        raise FileNotFoundError(f"Invalid preparation folder (missing mod.toml): {src_dir}")

    # Run static validation and enforce mod_id match BEFORE executing any code in test_mod (C1).
    static = validate_mod_static(src_dir)
    errors = static.errors + check_mod(src_dir)
    if static.manifest is None or errors:
        raise ModTestsFailedError("\n".join(errors) or "Static validation failed.")
    manifest = static.manifest

    # Enforce mod_id == manifest.id when caller specifies expected_mod_id or when
    # staged_dir is named after a mod_id (standard generate_mod layout).
    if expected_mod_id is not None and manifest.id != expected_mod_id:
        raise ModTestsFailedError(
            f"Staged mod_id '{expected_mod_id}' does not match manifest id '{manifest.id}'."
        )
    if expected_mod_id is None and _MOD_ID_REGEX.match(src_dir.name) and manifest.id != src_dir.name:
        raise ModTestsFailedError(
            f"Preparation folder '{src_dir.name}' does not match manifest id '{manifest.id}'."
        )

    if run_tests:
        result = test_mod(src_dir)
        if not result.passed:
            report = "\n".join(f"  - {e}" for e in result.errors)
            if result.pytest_output:
                report += "\n" + result.pytest_output.strip()
            raise ModTestsFailedError(report)
        from axiom.testing.mod_game import check_mod_in_game
        game = check_mod_in_game(src_dir)
        if game.problems:
            raise ModTestsFailedError("\n".join(f"  - {p}" for p in game.problems))
        if game.skipped:
            raise ModTestsFailedError(f"  - No game could be played with it: {game.skipped}")
        manifest = result.manifest

    target_root = _resolve_target_mods_dir(target_mods_dir)
    target_root.mkdir(parents=True, exist_ok=True)
    dest_dir = target_root / manifest.id

    # True atomic sibling swap with backup & rollback on failure (H8).
    tmp_dir = Path(tempfile.mkdtemp(prefix=f".{manifest.id}.", dir=target_root))
    backup_dir = target_root / f".{manifest.id}.backup.{os.getpid()}-{threading.get_ident()}"
    had_existing = dest_dir.exists()
    moved_to_backup = False
    try:
        shutil.copytree(
            src_dir,
            tmp_dir / "mod",
            ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"),
        )
        if backup_dir.exists():
            shutil.rmtree(backup_dir, ignore_errors=True)
        if had_existing:
            dest_dir.rename(backup_dir)
            moved_to_backup = True
        (tmp_dir / "mod").rename(dest_dir)
        if moved_to_backup and backup_dir.exists():  # the AI may have spoiled it: the last version is kept, hidden
            previous, n = target_root / f".{manifest.id}.replaced", 1
            while previous.exists():
                n += 1
                previous = target_root / f".{manifest.id}.replaced{n}"
            backup_dir.rename(previous)
    except BaseException:
        if moved_to_backup and backup_dir.exists() and not dest_dir.exists():
            try:
                backup_dir.rename(dest_dir)
            except OSError:
                pass
        raise
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    from axiom.kernel.store import _set_aside_other_copies
    _set_aside_other_copies(manifest.id, target_root, dest_dir)

    axmod_path: Path | None = None
    if compile_axmod:
        from axiom.kernel.archive import pack_mod
        # Next to the preparation folder, never in the repository nor in a discovered folder.
        axmod_path = pack_mod(dest_dir, output_path=src_dir.parent / f"{manifest.id}-{manifest.version}.axmod")

    if enable_in_config:
        cfg = load_config()
        from axiom.config import save_config
        from axiom.kernel.loader import set_mod_enabled
        set_mod_enabled(cfg, manifest.id, True)
        for example in _replaced_examples(manifest):
            set_mod_enabled(cfg, example, False)
        save_config(cfg)

    logger.info("Applied generated mod '%s' to %s (axmod: %s)", manifest.id, dest_dir, axmod_path)
    return dest_dir, axmod_path


def _replaced_examples(manifest: ModManifest) -> list[str]:
    """The examples this mod is a copy of (see `_as_a_copy`)."""
    return [other for other in manifest.ordering.conflicts if other.startswith(_EXAMPLES)]


def start_applied_mod(mod_id: str) -> tuple[str, str]:
    """Start in this process a mod just installed by `apply_generated_mod`.

    Returns (outcome, reason): "now", "next_launch" (it needs a restart, e.g. its previous
    version is running) or "failed" with the reason.
    """
    from axiom.kernel.loader import disable_mod_hot, discover_mods, enable_mod_hot, get_mod_status, is_mod_active

    if is_mod_active(mod_id):
        return "next_launch", ""
    for manifest, _path in discover_mods():
        if manifest.id == mod_id:
            for example in _replaced_examples(manifest):
                if is_mod_active(example):
                    disable_mod_hot(example)
    outcome = enable_mod_hot(mod_id, config=load_config())
    if outcome == "now":
        return "now", ""
    if outcome == "failed":
        return "failed", getattr(get_mod_status(mod_id), "reason", "") or outcome
    return "next_launch", ""
