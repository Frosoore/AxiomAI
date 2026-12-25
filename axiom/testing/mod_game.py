"""axiom.testing.mod_game — play a short scripted game with a mod (`axiom mod test`, DOC §12).

The mod is loaded with the installed ones, in a separate process and in temporary folders:
nothing of the user's is read or written. A scripted storyteller plays a few turns, then the
game is copied and rewound: the state must be exactly the one of that time.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_TIMEOUT_SECONDS = 180
_BACK_TO = 2
_MARK = "AXIOM_MOD_GAME:"

_UNIVERSE = {
    "universe.toml": '[meta]\nname = "Test world"\n\n[narrative]\nsystem_prompt = "You tell a story."\n',
    "stats/definitions.toml": (
        '[[definitions]]\nstat_id = "Health"\nname = "Health"\nvalue_type = "numeric"\n'
        '\n[[definitions]]\nstat_id = "Location"\nname = "Location"\nvalue_type = "categorical"\n'
        'parameters = { options = ["inn", "road"] }\n'
    ),
    "entities/player.toml": (
        'entity_id = "player"\nentity_type = "player"\nname = "Hero"\n\n'
        '[stats]\nHealth = "100"\nLocation = "inn"\n'
    ),
    "entities/guide.toml": (
        'entity_id = "guide"\nentity_type = "npc"\nname = "Guide"\n\n[stats]\nLocation = "inn"\n'
    ),
}

_HTML_TAG = re.compile(r"</?[a-zA-Z][^<>]*>")

_TURNS: list[tuple[str, dict[str, Any]]] = [
    ("You leave the inn.", {
        "state_changes": [{"entity_id": "player", "stat_key": "Location", "value": "road"}],
        "elapsed_minutes": 30,
    }),
    ("The guide hands you a lamp.", {
        "inventory_changes": [{
            "action": "add", "item_id": "lamp", "name": "Lamp", "quantity": 1,
            "holder_kind": "entity", "holder_id": "player",
        }],
        "elapsed_minutes": 180,
    }),
    ("You stumble in the dark.", {
        "state_changes": [{"entity_id": "player", "stat_key": "Health", "delta": -10}],
        "elapsed_minutes": 200,
    }),
    ("You walk back to the inn and rest.", {
        "state_changes": [{"entity_id": "player", "stat_key": "Location", "value": "inn"}],
        "elapsed_minutes": 480,
    }),
]


@dataclass
class GameCheck:
    """``problems`` empty = the game went well. ``skipped``: why no game was played."""

    problems: list[str] = field(default_factory=list)
    skipped: str = ""


def check_mod_in_game(mod_path: Path | str) -> GameCheck:
    """Play the scripted game with the mod (folder or .axmod). EXECUTES the mod's code."""
    with tempfile.TemporaryDirectory(prefix="axiom_mod_game_", ignore_cleanup_errors=True) as tmp:
        work = Path(tmp)
        source = Path(mod_path).resolve()
        if source.is_file():
            from axiom.kernel.store import safe_extract_zip
            source = safe_extract_zip(source, work / "archive")
        from axiom.mod_data import check_mod
        problems = check_mod(source)
        if problems:
            return GameCheck(problems)
        env = {
            **os.environ,
            "AXIOM_CONFIG_DIR": str(work / "config"),
            "AXIOM_DATA_DIR": str(work / "data"),
            "PYTHONIOENCODING": "utf-8",
        }
        root = Path(__file__).resolve().parents[2]
        env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(root), env.get("PYTHONPATH", "")]))
        try:
            proc = subprocess.run(
                [sys.executable, "-m", "axiom.testing.mod_game", str(source), str(work)],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=_TIMEOUT_SECONDS, env=env, cwd=str(work),
            )
        except subprocess.TimeoutExpired:
            return GameCheck([f"The test game did not end within {_TIMEOUT_SECONDS} seconds."])
        for line in reversed(proc.stdout.splitlines()):
            if line.startswith(_MARK):
                return GameCheck(**json.loads(line[len(_MARK):]))
        tail = "\n".join((proc.stderr or proc.stdout).strip().splitlines()[-15:])
        return GameCheck([f"The test game stopped (code {proc.returncode}):\n{tail}"])


# ---------------------------------------------------------------------------
# In the separate process
# ---------------------------------------------------------------------------

def _tables(db: str) -> set[str]:
    from axiom.schema import get_connection

    with get_connection(db) as conn:
        return {r[0].lower() for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table';")}


def _web_panels(session: Any, mod_id: str) -> list[tuple[str, str]]:
    """(title, text) of the panels the mod adds to the web page, shown as the page does."""
    registry = session.kernel_registry
    web = registry.get_service("web_ui") if registry is not None else None
    if web is None:
        return []
    ours = {str(c.get("id")) for m, c in registry.get_slot_entries("axiom.ui.web:side_panel")
            if m == mod_id and isinstance(c, dict)}
    return [(p["title"], p["text"]) for p in web.render_side_panels(session) if p["id"] in ours]


#: What a narrator may put in a field instead of what was asked.
_ODD_ANSWERS: tuple[Any, ...] = (None, "", "yes", -3, 2.5, True, [], {}, ["a"], {"a": 1})


def _odd_answers(mod_id: str, db: str, save_id: str) -> list[str]:
    """Problems of the mod's output fields and buttons: odd values and a click must not crash them."""
    from axiom.kernel.registry import get_active_registry
    from axiom.testing.mod_fakes import fake_turn
    from axiom.turn_batch import TurnWriteBatch

    registry = get_active_registry()
    problems: list[str] = []
    for owner, contrib in registry.get_slot_entries("axiom.turn:output_fields"):
        if owner != mod_id:
            continue
        if isinstance(contrib, dict):
            pairs = [(contrib["name"], contrib.get("handler"))] if "name" in contrib else list(contrib.items())
        else:
            pairs = [contrib]
        for name, handler in pairs:
            if not callable(handler):
                continue
            for value in _ODD_ANSWERS:
                # A real turn of the test save that is never written.
                turn = fake_turn(db_path=db, save_id=save_id, turn_id=99, all_stats={},
                                 write_batch=TurnWriteBatch())
                try:
                    handler(value, turn)
                except (TypeError, ValueError, KeyError, AttributeError, IndexError) as err:
                    problems.append(
                        f"The handler of the field '{name}' crashes when the AI answers {value!r} "
                        f"({type(err).__name__}: {err}): the mod would be turned off in the middle of a game. "
                        "Accept any value and ignore what it cannot use."
                    )
                    break
                except Exception:
                    continue
    return problems


def _click_buttons(session: Any, mod_id: str) -> list[str]:
    registry = session.kernel_registry
    web = registry.get_service("web_ui") if registry is not None else None
    if web is None:
        return []
    problems = []
    for owner, contrib in registry.get_slot_entries("axiom.ui.web:action_button"):
        if owner != mod_id or not isinstance(contrib, dict):
            continue
        try:
            message = web.run_action(str(contrib.get("id")), session)
        except Exception:
            status = registry.get_faulted_mods().get(mod_id, "")
            return [f"Clicking the button '{contrib.get('label')}' crashed: {status}"]
        if "**" in message or _HTML_TAG.search(message):
            problems.append(f"The message of the button '{contrib.get('label')}' has Markdown or HTML, "
                            "shown as is to the player: return plain text.")
    return problems


def _others_turned_off(mod_id: str) -> str:
    from axiom.kernel.registry import get_active_registry

    registry = get_active_registry()
    faulted = registry.get_faulted_mods() if registry is not None else {}
    return "; ".join(f"the mod '{m}' was turned off ({why})" for m, why in faulted.items() if m != mod_id)


def _play(source: Path, work: Path) -> GameCheck:
    from axiom.compile import compile_universe
    from axiom.config import AppConfig
    from axiom.kernel.loader import (
        STATE_FAILED,
        discover_mods,
        get_kernel_registry,
        get_mod_status,
        get_official_mods_dir,
        get_user_mods_dir,
    )
    from axiom.kernel.manifest import parse_manifest_file
    from axiom.saves import fork_save
    from axiom.savestore import create_save
    from axiom.schema import create_universe_db
    from axiom.session import Session
    from axiom.storage_registry import get_runtime_tables
    from axiom.testing.golden_harness import (
        ScriptedLLMBackend,
        ScriptedTurnResponse,
        SessionStateCanonicalizer as State,
    )

    # A database made before any mod is loaded: its tables are the engine's.
    bare = str(work / "bare.db")
    create_universe_db(bare)
    engine_tables = _tables(bare) | {"save_meta"}  # the latter: only in save files

    manifest = parse_manifest_file(source / "mod.toml")
    official = get_official_mods_dir() / manifest.id
    if official.is_dir():
        if official.resolve() != source:
            return GameCheck(skipped=f"'{manifest.id}' is the id of an official mod, which would be loaded instead")
    else:
        shutil.copytree(
            source, get_user_mods_dir() / manifest.id,
            ignore=shutil.ignore_patterns("__pycache__", ".git", "tests"),
        )

    # The mod and what it depends on are on, whatever their default.
    installed = {m.id: m for m, _ in discover_mods()}
    config, todo = AppConfig(), [manifest.id]
    while todo:
        mod_id = todo.pop()
        if mod_id in installed and mod_id not in config.mod_settings:
            config.mod_settings[mod_id] = {"enabled": True}
            todo += [d.name for d in installed[mod_id].dependencies.values() if not d.optional]
    # Semantic memory loads (and may download) an embedding model: only for a mod that needs it.
    config.mod_settings.setdefault("axiom.rag", {"enabled": False})
    get_kernel_registry(config)
    status = get_mod_status(manifest.id)
    if status is None or not status.is_loaded:
        reason = status.reason if status else "not found"
        if status is not None and status.state == STATE_FAILED:
            return GameCheck([f"The mod does not load with the others: {reason}"])
        return GameCheck(skipped=f"the mod cannot be loaded here ({reason})")

    for name, text in _UNIVERSE.items():
        path = work / "world" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    save = create_save(compile_universe(work / "world", work / "world.db"), "Hero", "Normal")
    db, save_id = str(save["db_path"]), save["save_id"]
    # Mods may ask the storyteller for more answers than there are turns.
    llm = ScriptedLLMBackend([ScriptedTurnResponse([text], call) for text, call in _TURNS * 25])
    session = Session(db, save_id, llm=llm, time_llm=llm)

    problems: list[str] = []
    then: dict[str, Any] = {}
    for number, (text, call) in enumerate(_TURNS, 1):
        llm.responses[llm._index] = ScriptedTurnResponse([text], call)
        try:
            session.take_turn(f"I go on ({number}).")
        except Exception as err:
            return GameCheck([f"Turn {number} failed: {type(err).__name__}: {err}"])
        shown = _web_panels(session, manifest.id)
        status = get_mod_status(manifest.id)
        if status is None or not status.is_loaded:
            return GameCheck([f"The mod was turned off during turn {number}: {status.reason if status else ''}"])
        others = _others_turned_off(manifest.id)
        if others:
            return GameCheck([f"With this mod, {others} during turn {number}: it breaks what they share."])
        for title, text in shown:
            if _HTML_TAG.search(text) and not problems:
                problems.append(f"The web panel '{title}' returns HTML, shown as is to the player: return plain text.")
            elif "**" in text and not problems:
                problems.append(f"The web panel '{title}' returns Markdown (**), shown as is to the player: "
                                "return plain text.")
        if number == _BACK_TO:
            then = State.canonicalize(db, save_id)

    problems += _click_buttons(session, manifest.id)

    known = engine_tables | {t.lower() for t in get_runtime_tables()}
    unknown = sorted(t for t in _tables(db) - known if not t.startswith("sqlite_"))
    if unknown:
        problems.append(
            f"Table(s) {', '.join(unknown)} not declared in [storage]: "
            "their data would not follow a rewind or a copy of the game."
        )
    copy_id = fork_save(db, save_id, at_turn=_BACK_TO)
    for label, target in (("A copy of the game", copy_id), ("A rewind", save_id)):
        if target == save_id:
            session.rewind(_BACK_TO)
        drift = State.diff(then, State.canonicalize(db, target))
        if drift:
            problems.append(f"{label} at turn {_BACK_TO} differs from turn {_BACK_TO}:\n" + "\n".join(
                line.rstrip("\n") for line in drift[:20]
            ))
    try:
        session.take_turn("I try another way.")
    except Exception as err:
        problems.append(f"The turn after a rewind failed: {type(err).__name__}: {err}")
    status = get_mod_status(manifest.id)
    if status is None or not status.is_loaded:
        problems.append(f"The mod was turned off after the rewind: {status.reason if status else ''}")
    problems += _odd_answers(manifest.id, db, save_id)
    return GameCheck(problems)


def main() -> None:
    result = _play(Path(sys.argv[1]), Path(sys.argv[2]))
    print(_MARK + json.dumps({"problems": result.problems, "skipped": result.skipped}), flush=True)
    os._exit(0)  # background jobs of the mods must not hold the test


if __name__ == "__main__":
    main()
