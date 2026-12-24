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
from typing import Any

from axiom.backends.base import LLMBackend, LLMMessage
from axiom.config import AppConfig, load_config, resolve_extraction_model
from axiom.kernel.api import KERNEL_API, PUBLIC_HOOKS, PUBLIC_SLOTS
from axiom.kernel.manifest import _MOD_ID_REGEX, ModManifest, load_manifest
from axiom.kernel.tester import ModTestResult, test_mod, validate_mod_static
from axiom.logger import logger
from axiom.mod_data import check_mod


class ModTestsFailedError(RuntimeError):
    """Raised by apply_generated_mod when the mod's tests fail (nothing is installed)."""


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
`user_input`, `elapsed_minutes`, `write_batch`).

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

### Mods without code (preferred whenever they are enough):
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
Something that changes by itself every turn, or a new button or panel, needs code.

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


def generate_mod(
    prompt: str,
    llm_backend: LLMBackend | None = None,
    staged_mods_base_dir: Path | str | None = None,
    target_mods_dir: Path | str | None = None,
    system_prompt: str | None = None,
) -> ModGenerationResult:
    """Generate or update a mod from a natural language instruction, into a preparation folder.

    Nothing generated is executed here: the result carries the diff and a static
    validation only. Tests run in `apply_generated_mod`, after confirmation.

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
    if llm_backend is None:
        cfg = load_config()
        model = resolve_extraction_model(cfg)
        from axiom.session import resolve_llm_backend  # axiom.providers only (M8)
        llm_backend = resolve_llm_backend(cfg, model_override=model)

    sys_content = system_prompt or build_system_prompt()
    messages: list[LLMMessage] = [
        {"role": "system", "content": sys_content},
        {"role": "user", "content": f"Generate an Axiom AI mod for this specification:\n{prompt}"},
    ]

    # A whole mod is long: the default limit of some backends (1024) always cuts it.
    resp = llm_backend.complete(messages, temperature=0.2, max_tokens=16000)
    if getattr(resp, "finish_reason", "") == "length":
        raise ValueError(
            "The AI stopped before the end of the mod (answer too long for this model). "
            "Ask for something smaller, or choose another model."
        )
    raw_content = resp.content or resp.narrative_text or ""

    # Real LLM backends (GeminiClient, UniversalClient, OllamaClient) run
    # parse_tool_call(), which strips the JSON object out of narrative_text and
    # stores the parsed dict in resp.tool_call. Prefer a valid tool_call dict
    # when raw_content has been stripped empty (or lacks the mod payload).
    data: dict[str, Any] | None = None
    if isinstance(getattr(resp, "tool_call", None), dict) and (
        "mod_id" in resp.tool_call or "files" in resp.tool_call
    ):
        data = resp.tool_call
    else:
        try:
            data = _parse_llm_json(raw_content)
        except Exception as err:
            if isinstance(getattr(resp, "tool_call", None), dict) and resp.tool_call:
                data = resp.tool_call
            else:
                raise ValueError(
                    f"LLM returned invalid or unparseable JSON: {err}\nRaw output:\n{raw_content}"
                ) from err

    mod_id = data.get("mod_id")
    if not isinstance(mod_id, str) or not _MOD_ID_REGEX.match(mod_id) or ".." in mod_id:
        raise ValueError(f"LLM produced invalid mod_id '{mod_id}'. Must be namespaced like 'author.name'.")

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

    # Static validation only: nothing of the generated code is executed (§12).
    validation: ModTestResult = validate_mod_static(staged_dir)
    if validation.manifest is None:
        raise ValueError("Generated manifest is invalid: " + "; ".join(validation.errors))
    manifest = validation.manifest
    errors = validation.errors + check_mod(staged_dir)
    if manifest.id != mod_id:
        errors.append(f"mod_id '{mod_id}' does not match the manifest id '{manifest.id}'.")

    # Compute diff against installed mod if present
    installed_root = _resolve_target_mods_dir(target_mods_dir)
    existing_mod_path = installed_root / manifest.id
    existing_dir = existing_mod_path if existing_mod_path.is_dir() else None

    file_diffs: dict[str, str] = {}
    for rel_path, content in safe_files.items():
        file_diffs[rel_path] = _compute_file_diff(rel_path, content, existing_dir)
    if existing_dir is not None:
        for old_file in sorted(existing_dir.rglob("*")):
            rel = old_file.relative_to(existing_dir).as_posix()
            if old_file.is_file() and rel not in safe_files and "__pycache__" not in rel:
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
        if moved_to_backup and backup_dir.exists():
            shutil.rmtree(backup_dir, ignore_errors=True)
    except BaseException:
        if moved_to_backup and backup_dir.exists() and not dest_dir.exists():
            try:
                backup_dir.rename(dest_dir)
            except OSError:
                pass
        raise
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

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
        save_config(cfg)

    logger.info("Applied generated mod '%s' to %s (axmod: %s)", manifest.id, dest_dir, axmod_path)
    return dest_dir, axmod_path


def start_applied_mod(mod_id: str) -> tuple[str, str]:
    """Start in this process a mod just installed by `apply_generated_mod`.

    Returns (outcome, reason): "now", "next_launch" (it needs a restart, e.g. its previous
    version is running) or "failed" with the reason.
    """
    from axiom.kernel.loader import enable_mod_hot, get_mod_status, is_mod_active

    if is_mod_active(mod_id):
        return "next_launch", ""
    outcome = enable_mod_hot(mod_id, config=load_config())
    if outcome == "now":
        return "now", ""
    if outcome == "failed":
        return "failed", getattr(get_mod_status(mod_id), "reason", "") or outcome
    return "next_launch", ""
