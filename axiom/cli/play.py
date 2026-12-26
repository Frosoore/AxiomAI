"""axiom.cli.play — commande `axiom play <univers.axiom>`.

Text-adventure dans le terminal, posé sur l'API publique `Session` (la même que
pilote le GUI). Aucune dépendance Qt : c'est la preuve d'embarquabilité du
moteur (Pilier 1, §5.4).

Découpage testable :
    add_play_arguments / run_play  — câblage CLI (args, choix de save, LLM, I/O réels).
    play_loop                      — la boucle de jeu (injectable : read/out/err, session).
    _handle_command                — parsing des commandes slash (/stats, /rewind…).
"""

from __future__ import annotations

import argparse
import json
import sys
from functools import partial
from pathlib import Path
from typing import Callable, TextIO

from axiom.backends.base import LLMConnectionError
from axiom.kernel.loader import take_stopped_mods
from axiom.logger import logger
from axiom.shortcuts import SHORTCUTS
from axiom.world_map import TravelError

_HELP_TEXT = """\
Commands:
  /help                this message
  /continue            the story goes on, you do nothing
  /evening, /morning   let the time go by until then
  /ending              ask for the end of the story
  /stats               show the characters and their state
  /changes             show what the last turn counted
  /undo <number>       do not count one of these changes (type it again to count it)
  /map                 show the places you know, and how far the next ones are
  /go <place>          go to one of them
  /retry               play the last action again (after an error, or for another story)
  /checkpoints         list the turns you can go back to
  /rewind <turn>       go back to that turn
  /quit                quit (the game is saved after each turn)
Any other input is played as a player action.
"""


_KEPT = "The game has not moved and your action is kept: type /retry to play it again.\n"


# ---------------------------------------------------------------------------
# Argument parsing
# ---------------------------------------------------------------------------

def add_play_arguments(parser: argparse.ArgumentParser) -> None:
    """Déclare les arguments de la sous-commande `play`."""
    parser.add_argument(
        "universe",
        nargs="?",
        help="Name of a universe of your library (~/AxiomAI/universes), or path to a source folder, "
             ".axiom or .db file. Left out: choose in a list.",
    )
    parser.add_argument("--save", metavar="SAVE_ID", help="Go on with this game (identifiers: axiom save-list).")
    parser.add_argument("--new", action="store_true", help="Force a new game.")
    parser.add_argument("--name", help="Name of your character (new game). Default: asked, or Hero.")
    parser.add_argument(
        "--difficulty",
        default="Normal",
        choices=["Normal", "Hardcore", "Companion"],
        help="Game mode (new game). Default: Normal.",
    )
    # None = use the settings (llm_temperature / llm_top_p), like the Qt and web UIs.
    parser.add_argument("--temperature", type=float, default=None)
    parser.add_argument("--top-p", type=float, default=None)
    parser.add_argument(
        "--verbosity",
        default="balanced",
        choices=["short", "balanced", "talkative"],
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _resolve_universe_path(raw: str) -> Path | None:
    """Résout le chemin d'univers (tel quel, sinon sous ~/AxiomAI/universes)."""
    direct = Path(raw)
    if direct.exists():
        return direct
    from axiom import paths

    universes_dir = paths.get_universes_dir()
    candidate = universes_dir / raw
    if candidate.exists():
        return candidate
    if universes_dir.is_dir():
        for entry in universes_dir.iterdir():
            if entry.name.lower() == raw.lower():
                return entry
    # Permettre d'omettre l'extension.
    for ext in (".axiom", ".db"):
        c = universes_dir / f"{raw}{ext}"
        if c.exists():
            return c
    return None


def _resolve_playable_db(raw: str) -> str | None:
    """Résout n'importe quelle forme d'univers vers un `.db` jouable.

    Accepte (Universe-as-Code) :
      - un `.db` compilé → utilisé tel quel ;
      - un **dossier source** (contient universe.toml) → compilé à la volée ;
      - une archive `.axiom` (v1 ou v2) → dépaquetée puis compilée.

    Retourne le chemin du `.db` runtime, ou None si l'univers est introuvable.
    """
    path = _resolve_universe_path(raw)
    if path is None:
        return None

    if path.is_dir():
        if (path / "universe.toml").exists():
            # ensure_compiled (pas compile_universe) : si la source a changé
            # depuis la dernière partie, refresh in-place de la définition —
            # un rebuild plein effacerait les saves du cache (§7.6 différé).
            from axiom.dev import ensure_compiled
            return str(ensure_compiled(path))
        return None

    if path.suffix == ".axiom":
        from axiom import paths
        from axiom.dev import ensure_compiled
        from axiom.package import installed_copy, unpack_universe

        root = paths.get_universes_dir()
        # Played before: its games are in the copy already installed.
        return str(ensure_compiled(installed_copy(path, root) or unpack_universe(path, root)))

    return str(path)  # .db direct


def _library_names() -> list[str]:
    """Names of the universes of the library, as `axiom play` accepts them."""
    from axiom import paths

    root = paths.get_universes_dir()
    if not root.is_dir():
        return []
    return sorted(
        p.name for p in root.iterdir()
        if (p.is_dir() and (p / "universe.toml").exists()) or p.suffix in (".db", ".axiom")
    )


def _choose_universe() -> str | None:
    """The universe to play when the command names none; None if none was chosen."""
    names = _library_names()
    if len(names) == 1:
        return names[0]
    if not names:
        print("Your library has no universe yet. Give the path of one: axiom play <universe>", file=sys.stderr)
        return None
    from axiom import paths
    from axiom.library import discover_universes

    about = {Path(u["source_dir"] or u["db_path"]).name: u["description"]
             for u in discover_universes(paths.get_universes_dir())}
    print("Your universes:")
    for n, name in enumerate(names, 1):
        print(f"  {n}. {name}" + (f"\n     {about[name]}" if about.get(name) else ""))
    if not sys.stdin.isatty():
        print("Choose one: axiom play <universe>", file=sys.stderr)
        return None
    try:
        answer = input("Which one? [1]: ").strip() or "1"
    except (EOFError, KeyboardInterrupt):
        print()
        return None
    return names[int(answer) - 1] if answer.isdigit() and 1 <= int(answer) <= len(names) else answer


def _read_first_message(db_path: str, save_id: str = "") -> str:
    """The opening recorded in the game (name and language of the player), else the authored one."""
    from axiom.schema import get_connection

    try:
        with get_connection(db_path) as conn:
            told = conn.execute(
                "SELECT payload FROM Event_Log WHERE save_id = ? AND turn_id = 0 AND event_type = 'narrative_text';",
                (save_id,),
            ).fetchone()
            if told:
                payload = json.loads(told[0])
                return payload["variants"][payload.get("active", 0)]
            row = conn.execute(
                "SELECT value FROM Universe_Meta WHERE key = 'first_message';"
            ).fetchone()
        return (row[0] if row and row[0] else "") or ""
    except Exception:
        return ""


def _resolve_player_id(db_path: str) -> str:
    """Choisit l'entité joueur (1re de type 'player'), repli 'player_1' (parité GUI)."""
    from axiom.db_helpers import load_active_entities

    try:
        for ent in load_active_entities(db_path):
            if ent.get("entity_type") == "player":
                return ent["entity_id"]
    except Exception:
        # Fall back to the conventional id; trace so a DB error stays visible.
        logger.debug("Player-entity resolution failed; defaulting to player_1.", exc_info=True)
    return "player_1"


# ---------------------------------------------------------------------------
# Commandes slash
# ---------------------------------------------------------------------------

def _entity_names(session) -> dict[str, str]:
    from axiom.db_helpers import load_active_entities

    try:
        return {e["entity_id"]: e["name"] for e in load_active_entities(session._db_path) if e.get("name")}
    except Exception:
        return {}


def _changes(session) -> list[dict]:
    """What the last turn counted; [] for a session that cannot say it."""
    return session.turn_changes() if hasattr(session, "turn_changes") else []


def _told(change: dict) -> str:
    """One change in a few words: "Ysa, Health: 80 -> 72", "Ysa: + 2 Plate"."""
    who = change.get("entity_name") or ""
    if change["kind"] == "stat":
        return f"{who}, {change['stat']}: {change['before'] or '-'} -> {change['after'] or '-'}"
    if change["kind"] == "item":
        item = (f"{change['quantity']} " if change["quantity"] != 1 else "") + str(change["item_name"])
        if change["action"] == "move":
            return f"{item}: {change['from_name']} -> {change['to_name']}"
        return f"{change['to_name']}: + {item}" if change["action"] == "add" else f"{change['from_name']}: - {item}"
    return ": ".join(filter(None, (who, str(change.get("text") or change["kind"]))))


def _map_text(told: dict) -> str:
    from axiom.world_map import told_duration

    ways = {p["to"] if p["from"] == told["here"] else p["from"]: p for p in told["paths"]
            if told["here"] in (p["from"], p["to"])}
    lines = []
    for place in told["places"]:
        way = ways.get(place["id"])
        about = "you are here" if place["state"] == "here" else place["state"]
        lines.append(f"  {place['name']} ({about}{', ' + told_duration(way['minutes']) + ' away' if way else ''})\n")
    return "".join(lines) or "(no map)\n"


def _place_named(told: dict, said: str) -> str:
    """Id of the place of the map that the player typed, else what they typed."""
    said = said.strip().lower()
    found = [p["id"] for p in told["places"] if said in (p["id"].lower(), p["name"].lower())]
    found = found or [p["id"] for p in told["places"] if said and said in p["name"].lower()]
    return found[0] if len(found) == 1 else said


def _handle_command(line: str, session, out: TextIO, err: TextIO) -> str:
    """Traite une commande slash. Retourne 'quit' pour sortir, sinon 'continue'."""
    parts = line[1:].split()
    cmd = parts[0].lower() if parts else ""

    if cmd in ("quit", "exit", "q"):
        return "quit"

    if cmd in ("help", "h", "?"):
        out.write(_HELP_TEXT)
        out.flush()
        return "continue"

    if cmd == "stats":
        stats = session.current_stats()
        if not stats:
            out.write("(no materialized stats)\n")
        names = _entity_names(session)
        from axiom.translations import translated_names
        words = translated_names(getattr(session, "_db_path", ""))
        player = _resolve_player_id(getattr(session, "_db_path", ""))
        from axiom.character_notes import character_notes
        notes = character_notes(session.db_path, session.save_id, player) if hasattr(session, "db_path") else {}
        for entity_id, kv in sorted(stats.items(), key=lambda item: item[0] != player):
            out.write(f"{names.get(entity_id, entity_id)}:\n")
            for key, value in kv.items():
                if not str(key).startswith("__"):
                    out.write(f"  {words.get(key, key)} = {words.get(str(value), value)}\n")
            for note in notes.get(entity_id, []):
                out.write(f"  {note['title']}: {note['text']}\n")
                out.write("".join(f"    {line}\n" for line in note["detail"].splitlines()))
        out.flush()
        return "continue"

    if cmd in ("changes", "undo"):
        changes = _changes(session)
        if cmd == "undo":
            number = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
            if not 1 <= number <= len(changes):
                err.write("Usage: /undo <number> (the numbers are shown by /changes)\n")
                err.flush()
                return "continue"
            change = changes[number - 1]
            try:
                session.set_change_counted(change["id"], not change["counted"])
            except Exception as exc:
                err.write(f"This change cannot be corrected: {exc}\n")
                err.flush()
                return "continue"
            changes = _changes(session)
        out.write("".join(f"  {i}. {_told(c)}{'' if c['counted'] else '  (not counted)'}\n" for i, c in enumerate(changes, 1))
                  or "The last turn counted nothing.\n")
        out.flush()
        return "continue"

    if cmd == "map":
        out.write(_map_text(session.world_map()))
        out.flush()
        return "continue"

    if cmd in ("checkpoints", "saves"):
        cps = session.list_checkpoints()
        out.write(f"Turns you can go back to: {cps}\n" if cps else "No turn to go back to yet.\n")
        out.flush()
        return "continue"

    if cmd == "rewind":
        if len(parts) < 2 or not parts[1].lstrip("-").isdigit():
            err.write("Usage: /rewind <turn> (the turns are listed by /checkpoints)\n")
            err.flush()
            return "continue"
        if not 0 <= int(parts[1]) <= session.turn_id:
            err.write(f"There is no turn {parts[1]} to go back to (the game is at turn {session.turn_id}).\n")
            err.flush()
            return "continue"
        try:
            summary = session.rewind(int(parts[1]))
        except Exception as exc:
            err.write(f"Rewind failed: {exc}\n")
            err.flush()
            return "continue"
        if summary.pop("backup_failed", 0):
            err.write("Warning: no backup copy could be made before this rewind.\n")
        out.write(f"The game is back at turn {session.turn_id}.\n")
        out.flush()
        return "continue"

    err.write(f"Unknown command: /{cmd} (see /help)\n")
    err.flush()
    return "continue"


# ---------------------------------------------------------------------------
# Boucle de jeu (injectable)
# ---------------------------------------------------------------------------

def play_loop(
    session,
    *,
    player_id: str = "player_1",
    first_message: str = "",
    read: Callable[[str], str] = input,
    out: TextIO | None = None,
    err: TextIO | None = None,
    temperature: float | None = None,
    top_p: float | None = None,
    verbosity: str = "balanced",
) -> None:
    """Boucle REPL d'une partie. S'arrête sur /quit ou EOF (Ctrl-D).

    `session` doit exposer l'API publique `Session` (take_turn, current_stats,
    list_checkpoints, rewind, turn_id). `read`/`out`/`err` sont injectables pour
    les tests.
    """
    out = out or sys.stdout
    err = err or sys.stderr

    if first_message and session.turn_id == 0:
        # Several openings may be offered: the game starts with the first one (as recorded).
        import re
        opening = re.split(r"\s*---VARIANT---\s*", first_message.strip(), flags=re.IGNORECASE)[0]
        out.write(opening + "\n")
        out.flush()
    out.write("\n(Type /help for commands, /quit to exit.)\n")
    out.flush()

    travel_to = ""
    last_action, told = "", False  # told: that action has its turn in the story
    while True:
        try:
            line = read("\n> ").strip()
        except (EOFError, KeyboardInterrupt):
            out.write("\n")
            break

        if not line:
            continue

        again = line.lower() == "/retry"
        if again and not last_action:
            err.write("There is no action to play again.\n")
            err.flush()
            continue
        if not again:
            travel_to = ""
        if line.lower().startswith("/go ") or line.lower() == "/go":
            told_map = session.world_map()
            travel_to = _place_named(told_map, line[3:])
            line = f"I go to {next((p['name'] for p in told_map['places'] if p['id'] == travel_to), travel_to)}."
        elif line.startswith("/") and not again and line[1:].lower() not in SHORTCUTS:
            if line.lower().startswith("/rewind"):
                last_action = ""
            if _handle_command(line, session, out, err) == "quit":
                break
            continue

        def on_token(token: str) -> None:
            out.write(token)
            out.flush()

        def on_status(status: str) -> None:
            if status != "Ready.":
                err.write(f"… {status}\n")
                err.flush()

        travel = {"travel_to": travel_to} if travel_to else {}
        play = partial(session.replace_player_message, session.turn_id) if again and told else session.take_turn
        if not again:
            last_action, told = line, False
        try:
            out.write("\n")
            play(
                last_action,
                player_id=player_id,
                on_token=on_token,
                on_status=on_status,
                temperature=temperature,
                top_p=top_p,
                verbosity_level=verbosity,
                **travel,
            )
            told = True
            out.write("\n")
            counted = [_told(c) for c in _changes(session) if c["counted"]]
            if counted:
                out.write(f"[{' | '.join(counted)}]  (wrong? /changes)\n")
            out.flush()
        except KeyboardInterrupt:
            err.write("\n(Stopped: this turn does not count. /retry plays it again, /quit leaves the game.)\n")
            err.flush()
        except TravelError as exc:
            err.write(f"{exc} (/map shows the places you know.)\n")
            err.flush()
        except LLMConnectionError as exc:
            err.write(f"\n{exc}\n\n{_KEPT}")
            err.flush()
        except Exception as exc:  # ne jamais casser la boucle sur une erreur de tour
            err.write(f"\n[Error during turn] {exc}\n{_KEPT}")
            err.flush()
        for name in take_stopped_mods():
            err.write(f"\n(The mod \"{name}\" had a problem and stopped. The game goes on without it.)\n")
            err.flush()


# ---------------------------------------------------------------------------
# Câblage CLI
# ---------------------------------------------------------------------------

def _ask_mods_on_first_launch() -> bool:
    """First launch in a terminal: everything, or the minimum (DOC §4.4). True if asked."""
    from axiom import paths

    if paths.get_settings_file().exists() or not (sys.stdin.isatty() and sys.stdout.isatty()):
        return False
    from axiom.config import load_config, save_config
    from axiom.kernel.loader import choose_mods

    print("First launch: which mods do you want?")
    print("  1. Everything (recommended): world, time, inventory, memory...")
    print("  2. The minimum: a chat and an AI, nothing else")
    try:
        answer = input("Your choice [1]: ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return False
    cfg = load_config()
    choose_mods(cfg, "minimal" if answer == "2" else "all")
    save_config(cfg)
    print("Change it at any time: axiom mods list / enable / disable / preset\n")
    return True


def _ready_ai(ask: bool):
    """The AI of the settings. When it cannot be used, say why and offer to choose one;
    None: there is no AI to play with."""
    from axiom.cli.setup_cmd import choose_ai
    from axiom.config import load_config
    from axiom.session import resolve_llm_backend

    interactive = sys.stdin.isatty() and sys.stdout.isatty()
    while True:
        llm, problem = None, ""
        try:
            llm = resolve_llm_backend(load_config())
            if not llm.is_available():
                problem = llm.problem() if hasattr(llm, "problem") else "The AI does not answer."
        except ValueError as exc:  # no key yet
            problem = str(exc)
        if not problem and not ask:
            return llm
        if problem and not ask:
            print(f"\n{problem}\n", file=sys.stderr)
        if not interactive:
            if llm is None:
                print("Choose an AI with: axiom setup", file=sys.stderr)
            return llm
        try:
            if not ask and not (input("Choose the AI now? [Y/n]: ").strip().lower() or "y").startswith("y"):
                return llm
            ask = False
            if not choose_ai():
                return llm
        except (EOFError, KeyboardInterrupt):
            print()
            return llm


def run_play(args: argparse.Namespace) -> int:
    """Résout univers + save + LLM, construit la Session, lance la boucle."""
    from axiom.config import load_config
    from axiom.kernel.loader import get_kernel_registry, get_load_state, interface_unavailable_message

    first_launch = _ask_mods_on_first_launch()
    cfg = load_config()
    # The process modpack, loaded before anything else (saves record it, D-4).
    registry = get_kernel_registry(cfg)
    err_msg = interface_unavailable_message("axiom.cli")
    if err_msg is not None:
        print(err_msg, file=sys.stderr)
        return 1

    for mod_id, st in get_load_state(registry).statuses.items():
        if st.state in ("failed", "faulted"):
            print(f"The mod '{mod_id}' is broken and was left out: {st.reason}", file=sys.stderr)

    llm = _ready_ai(ask=first_launch)
    if llm is None:
        return 1

    from axiom.universe import Universe
    from axiom.session import Session
    from axiom.savestore import create_save, list_saves, prepare_save_for_play
    from axiom.compile import CompileError
    from axiom.package import PackageError

    service = registry.get_service("cli_play")
    if service is not None:
        service.prepare_library()
    wanted = args.universe or _choose_universe()
    if wanted is None:
        return 2
    try:
        universe_db = _resolve_playable_db(wanted)
    except (CompileError, PackageError) as exc:
        print(f"Could not prepare the universe: {exc}", file=sys.stderr)
        return 2
    if universe_db is None:
        print(f"Universe not found: {wanted}", file=sys.stderr)
        if names := _library_names():
            print(f"In your library: {', '.join(names)}", file=sys.stderr)
        return 2

    universe = Universe.load(universe_db)
    print(f"Universe: {universe.name}")

    # --- Choix de la sauvegarde (§7.6 : séparées + legacy embarquées) ---
    saves = list_saves(universe_db)
    save_id: str
    db_path: str  # base de la PARTIE (save db séparée, ou l'univers en legacy)
    mode: str = args.difficulty

    if args.save:
        save_id = args.save
        match = next((s for s in saves if s["save_id"] == save_id), None)
        if not match:
            print(f"Save {save_id} not found in this universe.", file=sys.stderr)
            return 2
        mode = match["difficulty"] or mode
        # Resynchronise la définition de la save si la source a été patchée.
        db_path = prepare_save_for_play(universe_db, save_id)
    elif args.new or not saves:
        if args.difficulty == "Companion":
            from axiom.kernel.loader import get_kernel_registry, is_mod_usable
            get_kernel_registry(load_config())
            if not is_mod_usable("axiom.companion"):
                print("Companion mode needs the mod 'axiom.companion', which is not active.", file=sys.stderr)
                return 2
        name = args.name
        if not name and sys.stdin.isatty() and sys.stdout.isatty():
            try:
                name = input("Name of your character [Hero]: ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                return 0
        info = create_save(universe_db, name or "Hero", args.difficulty)
        save_id = info["save_id"]
        db_path = info["db_path"]
        print(f"New game ({args.difficulty}).")
    else:
        # Reprend la sauvegarde la plus récente (list_saves trie desc).
        save_id = saves[0]["save_id"]
        mode = saves[0]["difficulty"] or mode
        db_path = prepare_save_for_play(universe_db, save_id)
        print(f"Going on with your last game: {saves[0]['player_name']}. For another one: --new")

    try:
        import readline  # noqa: F401  (arrow keys: edit the line, find the last ones)
    except ImportError:
        pass
    session = Session(db_path, save_id, llm=llm, mode=mode)
    if session.recommended_mods_warning:
        print(
            "Note: this universe recommends mods that are not active:\n"
            f"{session.recommended_mods_warning}\n",
            file=sys.stderr,
        )
    if session.modpack_warning:
        print(
            "Warning: this save was created with a different modpack:\n"
            f"{session.modpack_warning}\n"
            "You can keep playing, at your own risk.\n",
            file=sys.stderr,
        )

    if session.turn_id > 0:  # where the story stopped
        told = [m["content"] for m in session._load_history() if m["role"] == "assistant"]
        if told:
            print(f"\n{told[-1]}")

    play_loop(
        session,
        player_id=_resolve_player_id(db_path),
        first_message=_read_first_message(db_path, save_id),
        temperature=args.temperature,
        top_p=args.top_p,
        verbosity=args.verbosity,
    )
    print("\nGame suspended. See you soon.")
    return 0
