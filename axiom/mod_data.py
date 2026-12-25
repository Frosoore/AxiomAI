"""axiom/mod_data.py — the content that mods bring without code (DOC §6, §11).

A mod may ship a `data/` folder, written like the text files of a universe:

    data/lore/**/*.md            lore entries
    data/stats/definitions.toml  stats (`parameters.start` = value at the start)
    data/rules/*.toml            rules
    data/prompts/*.md            instructions for the narrator
    data/entities/*.toml         characters
    data/locations/map.toml      places and the ways between them
    data/items/*.toml            objects
    data/events/*.toml           events that happen at a given time

The loader contributes the folder to the slot `axiom.kernel:data_folders`; the content of
the active mods is added to every game, whatever its universe. It is written in the save
database only: the universe itself never changes. On the same id (or stat name) the
universe wins, then the first mod of the order.

Lore, stats, rules and events get ids starting with ``mod:``. The narrator names characters,
places and objects by their id: theirs stays as written, and the save remembers which ones
come from mods (`Save_Meta`).

A mod does not know the map of the universe: ``start`` means "where the player begins".

The prompts are read by the turn (`axiom.turn`); nothing is stored for them.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from axiom.logger import logger
from axiom.universe_format import STAT_DYNAMICS_KEYS

DATA_FOLDERS_SLOT = "axiom.kernel:data_folders"
ID_PREFIX = "mod:"

_META_KEY = "mod_data"
START = "start"
_SCALES = ("universe", "galaxy", "world", "country", "zone", "city", "district", "building", "room", "poi")
_COMPARATORS = {"<=", ">=", "==", "!=", "<", ">"}


class ModDataError(ValueError):
    """The `data/` folder of a mod is malformed (the message names the file)."""


@dataclass
class ModData:
    """Content of one `data/` folder, as rows of the definition tables."""

    lore: list[tuple] = field(default_factory=list)
    stats: list[tuple] = field(default_factory=list)
    stat_links: list[tuple] = field(default_factory=list)
    rules: list[tuple] = field(default_factory=list)
    events: list[tuple] = field(default_factory=list)
    entities: list[tuple] = field(default_factory=list)
    entity_stats: list[tuple] = field(default_factory=list)  # (entity_id, key, value)
    places: list[tuple] = field(default_factory=list)
    ways: list[tuple] = field(default_factory=list)  # (source, target, km)
    items: list[tuple] = field(default_factory=list)

    def size(self) -> int:
        return sum(len(getattr(self, kind)) for kind in _KINDS)


# kind -> (what it is called in a message, table, id column)
_KINDS = {
    "lore": ("lore entry", "Lore_Book", "entry_id"),
    "stats": ("stat", "Stat_Definitions", "stat_id"),
    "rules": ("rule", "Rules", "rule_id"),
    "events": ("event", "Scheduled_Events", "event_id"),
    "entities": ("character", "Entities", "entity_id"),
    "places": ("location", "Locations", "location_id"),
    "items": ("item", "Item_Definitions", "item_id"),
}
_PREFIXED = ("lore", "stats", "rules", "events")
_NAMED = ("entities", "places", "items")  # keep their id: listed in the save


# ---------------------------------------------------------------------------
# Reading a folder
# ---------------------------------------------------------------------------

def _check_files(folder: Path) -> None:
    for path in sorted(folder.rglob("*")):
        rel = path.relative_to(folder)
        if not path.is_file() or any(part.startswith(".") for part in rel.parts):
            continue
        top, name = rel.parts[0], rel.as_posix()
        if (
            (top == "lore" and path.suffix == ".md")
            or name in ("stats/definitions.toml", "locations/map.toml")
            or (top in ("rules", "entities", "items", "events", "prompts") and len(rel.parts) == 2
                and path.suffix == (".md" if top == "prompts" else ".toml"))
        ):
            continue
        raise ModDataError(
            f"data/{name} is not read by Axiom. Expected: lore/*.md, stats/definitions.toml, "
            "rules/*.toml, entities/*.toml, locations/map.toml, items/*.toml, events/*.toml, prompts/*.md."
        )


#: Keys that Axiom reads in each file: a misspelt one would be ignored in silence.
_KEYS = {
    "stats/definitions.toml": {
        "definitions": {"stat_id", "name", "description", "value_type", "parameters", "applies_to", "temporary",
                        "dynamics", *STAT_DYNAMICS_KEYS},
    },
    "locations/map.toml": {
        "locations": {"location_id", "name", "scale", "parent_id", "description", "x", "y"},
        "connections": {"source_id", "target_id", "distance_km"},
    },
    "rules": {"rule_id", "priority", "conditions", "actions", "target_entity"},
    "entities": {"entity_id", "entity_type", "name", "description", "is_active", "stats"},
    "items": {"item_id", "name", "description", "category", "weight", "rarity", "is_container", "capacity"},
    "events": {"event_id", "trigger_minute", "title", "description"},
}


def _check_keys(folder: Path) -> None:
    import difflib

    from axiom.compile import _load_toml

    def check(table: Any, known: set[str], where: str) -> None:
        for key in table if isinstance(table, dict) else ():
            if key not in known:
                near = difflib.get_close_matches(key, sorted(known), n=1)
                hint = f"did you mean '{near[0]}'?" if near else f"known keys: {', '.join(sorted(known))}."
                raise ModDataError(f"data/{where}: '{key}' is not read by Axiom, {hint}")

    for path in sorted(folder.rglob("*.toml")):
        name = path.relative_to(folder).as_posix()
        if any(part.startswith(".") for part in path.relative_to(folder).parts):
            continue
        known, table = _KEYS.get(name) or _KEYS.get(name.split("/")[0]), _load_toml(path)
        if isinstance(known, set):
            check(table, known, name)
        elif known:
            check(table, set(known), name)
            for section, keys in known.items():
                for entry in table.get(section, []):
                    check(entry, keys, name)


def _check_conditions(cond: Any, where: str) -> None:
    if isinstance(cond, dict) and "operator" in cond:
        clauses = cond.get("clauses")
        if str(cond["operator"]).upper() not in ("AND", "OR") or not isinstance(clauses, list) or not clauses:
            raise ModDataError(f"{where}: a group of conditions needs operator = \"AND\" or \"OR\" and clauses.")
        for clause in clauses:
            _check_conditions(clause, where)
    elif not isinstance(cond, dict) or not cond.get("stat") or "value" not in cond \
            or cond.get("comparator") not in _COMPARATORS:
        raise ModDataError(
            f"{where}: a condition needs stat, comparator ({' '.join(sorted(_COMPARATORS))}) and value."
        )


def _check_rule(row: tuple) -> None:
    rule_id, _priority, conditions, actions, _target = row
    where = f"rule '{rule_id}'"
    _check_conditions(json.loads(conditions), where)
    actions = json.loads(actions)
    if not isinstance(actions, list) or not actions:
        raise ModDataError(f"{where}: at least one [[actions]] is needed.")
    for action in actions:
        kind = action.get("type") if isinstance(action, dict) else None
        if kind == "trigger_event":
            continue
        if kind == "stat_change":
            valid = isinstance(action.get("delta"), (int, float))
        else:
            valid = kind in ("stat_set", "set_status") and "value" in action
        if not valid or not action.get("stat"):
            raise ModDataError(
                f"{where}: an action is stat_change (stat, delta), stat_set or set_status (stat, value), "
                "or trigger_event."
            )


def _check_places(data: ModData) -> None:
    own = {row[0] for row in data.places}
    for location_id, _name, scale, parent_id, *_rest in data.places:
        if scale not in _SCALES:
            raise ModDataError(f"location '{location_id}': scale is one of {', '.join(_SCALES)}.")
        if parent_id and parent_id != START and parent_id not in own:
            raise ModDataError(f"location '{location_id}': parent_id '{parent_id}' is not a location of this mod "
                               f"(or \"{START}\", where the player begins).")
        if parent_id == location_id:
            raise ModDataError(f"location '{location_id}' cannot be inside itself.")
    for source, target, _km in data.ways:
        if not {source, target} & own:
            raise ModDataError(f"connection {source} - {target}: at least one end must be a location of this mod.")


def _both_ways(ways: list[tuple]) -> list[tuple]:
    known = {(source, target) for source, target, _km in ways}
    return ways + [(target, source, km) for source, target, km in ways if (target, source) not in known]


def read_folder(folder: str | Path) -> ModData:
    """Read and check the `data/` folder of a mod. Raises ModDataError."""
    from axiom.compile import (
        CompileError,
        _parse_entities,
        _parse_events,
        _parse_items,
        _parse_locations,
        _parse_lore,
        _parse_rules,
        _parse_stat_definitions,
    )

    folder = Path(folder)
    _check_files(folder)
    try:
        _check_keys(folder)
        stats, links = _parse_stat_definitions(folder)
        data = ModData(_parse_lore(folder, set()), stats, links, _parse_rules(folder), _parse_events(folder))
        for row, own_stats in _parse_entities(folder):
            data.entities.append(row)
            data.entity_stats += [(row[0], key, value) for key, value in own_stats.items()]
        data.places, ways = _parse_locations(folder)
        data.ways = _both_ways(ways)
        data.items = _parse_items(folder)
        for prompt in (folder / "prompts").glob("*.md"):
            prompt.read_text(encoding="utf-8")
    except ModDataError:
        raise
    except (CompileError, ValueError, TypeError, AttributeError, KeyError) as err:
        raise ModDataError(str(err)) from err
    for stat_id, _name, _description, value_type, _params in data.stats:
        if value_type not in ("numeric", "categorical"):
            raise ModDataError(f"stat '{stat_id}': value_type is \"numeric\" or \"categorical\".")
    for rule in data.rules:
        _check_rule(rule)
    for kind, (label, _table, _pk) in _KINDS.items():
        ids = [str(row[0]).lower() for row in getattr(data, kind)]
        twice = {i for i in ids if ids.count(i) > 1}
        if twice:
            raise ModDataError(f"{label} defined twice: {', '.join(sorted(twice))}.")
        if kind in _NAMED and START in ids:
            raise ModDataError(f"{label} '{START}': this word means where the player begins, choose another id.")
    for entity_id, entity_type, *_rest in data.entities:
        if "player" in (entity_type.lower(), entity_id.lower()):
            raise ModDataError(f"character '{entity_id}': a mod cannot bring a player character.")
    _check_places(data)
    import difflib
    places = [row[0] for row in data.places]
    for entity_id, key, value in data.entity_stats:
        near = difflib.get_close_matches(value, places, n=1) if key.lower() == "location" and value not in places else []
        if near:  # another place may be one of the universe the mod is made for
            raise ModDataError(f"character '{entity_id}': no location '{value}', did you mean '{near[0]}'?")
    return data


def read_prompts(folder: str | Path) -> list[str]:
    """Instructions for the narrator of a `data/` folder, one text per file."""
    texts = [p.read_text(encoding="utf-8").strip() for p in sorted((Path(folder) / "prompts").glob("*.md"))]
    return [text for text in texts if text]


def check_mod(mod_dir: str | Path) -> list[str]:
    """What is wrong with the data of an unpacked mod ([] = nothing). No code is run."""
    mod_dir = Path(mod_dir)
    folder = mod_dir / "data"
    has_files = folder.is_dir() and any(p.is_file() for p in folder.rglob("*"))
    if not has_files:
        if (mod_dir / "main.py").is_file() or (mod_dir / "locales").is_dir():
            return []
        return ["The mod does nothing: it has neither code (main.py) nor content (data/)."]
    try:
        read_folder(folder)
    except ModDataError as err:
        return [str(err)]
    return []


# ---------------------------------------------------------------------------
# Applying the content of the active mods to a game
# ---------------------------------------------------------------------------

def _taken(conn: sqlite3.Connection, kind: str, ours: list[str]) -> set[str]:
    """Ids (lower case) of this kind that the universe or the game itself defines."""
    _label, table, pk = _KINDS[kind]
    if kind in _PREFIXED:
        ids = {str(r[0]).lower() for r in conn.execute(f"SELECT {pk} FROM {table} WHERE {pk} NOT LIKE 'mod:%';")}
        if kind == "stats":
            ids |= {str(r[0]).lower() for r in conn.execute(
                "SELECT name FROM Stat_Definitions WHERE stat_id NOT LIKE 'mod:%';")}
        return ids
    # A universe edited since may define a character that a mod brought: it is no longer ours.
    ids = {str(r[0]) for r in conn.execute(f"SELECT {pk} FROM {table};")} - set(ours)
    if kind == "entities":
        ids |= {str(r[0]) for r in conn.execute("SELECT entity_id FROM Entities WHERE origin = 'definition';")}
    return {i.lower() for i in ids}


def _start_place(conn: sqlite3.Connection) -> str:
    row = conn.execute(
        "SELECT s.stat_value FROM Entity_Stats s JOIN Entities e ON e.entity_id = s.entity_id "
        "WHERE e.entity_role = 'player' AND LOWER(s.stat_key) = 'location' ORDER BY e.rowid LIMIT 1;"
    ).fetchone()
    return str(row[0]) if row else ""


def _gather(conn: sqlite3.Connection, registry: Any, before: dict[str, Any]) -> ModData:
    """Rows of all the active mods, without what the universe (or a mod before) defines."""
    taken = {kind: _taken(conn, kind, before.get(kind, [])) for kind in _KINDS}
    ours = {str(i).lower() for i in before.get("places", [])}
    universe_places = {str(r[0]) for r in conn.execute("SELECT location_id FROM Locations;")
                       if str(r[0]).lower() not in ours}
    start = _start_place(conn)

    out = ModData()
    for mod_id, folder in registry.get_slot_entries(DATA_FOLDERS_SLOT):
        try:
            data = read_folder(folder)
        except Exception as err:
            registry.report_fault(mod_id, "data/", err)
            continue
        kept: dict[str, set[str]] = {}
        for kind in _KINDS:
            prefix = f"{ID_PREFIX}{mod_id}:" if kind in _PREFIXED else ""
            rows, names = getattr(out, kind), taken[kind]
            kept[kind] = set()
            for row in getattr(data, kind):
                own = {str(row[0]).lower()} | ({str(row[1]).lower()} if kind == "stats" else set())
                if own & names:
                    continue
                names |= own
                rows.append((prefix + str(row[0]), *row[1:]))
                kept[kind].add(row[0])
        out.stat_links += [
            (f"{ID_PREFIX}{mod_id}:{sid}", tid) for sid, tid in data.stat_links if sid in kept["stats"]
        ]
        for entity_id, key, value in data.entity_stats:
            if key.lower() == "location" and value == START:
                value = start
            if entity_id in kept["entities"] and value != "":
                out.entity_stats.append((entity_id, key, value))
        out.ways += [
            (start if a == START else a, start if b == START else b, km)
            for a, b, km in data.ways
            if {a, b} & kept["places"]
        ]
    here = universe_places | {row[0] for row in out.places}
    if start and start.lower() not in {place.lower() for place in here} and (
        any(row[3] == START for row in out.places) or any(start in way[:2] for way in out.ways)
    ):  # this universe has no map: put the place where the player begins on one
        out.places.append((start, start.replace("_", " ").strip().capitalize(), "poi", None, "", 0.0, 0.0))
        here.add(start)
    out.places = [
        (*row[:3], start if row[3] == START and start in here else row[3] if row[3] in here else None, *row[4:])
        for row in out.places
    ]
    ways = {(a, b): km for a, b, km in reversed(out.ways) if a in here and b in here and a != b}
    out.ways = [(a, b, km) for (a, b), km in ways.items()]
    return out


def items_in_play(conn: sqlite3.Connection) -> set[str]:
    """Ids of the objects that a game holds (tables of the mods that name an ``item_id``)."""
    try:
        from axiom.storage_registry import get_runtime_tables
        tables = get_runtime_tables()
    except Exception:
        return set()
    held: set[str] = set()
    for table in tables:
        try:
            if "item_id" in {str(r[1]) for r in conn.execute(f"PRAGMA table_info({table});")}:
                held |= {str(r[0]) for r in conn.execute(
                    f"SELECT DISTINCT item_id FROM {table} WHERE item_id IS NOT NULL;")}
        except sqlite3.OperationalError:
            continue
    return held


def definition_replaced(conn: sqlite3.Connection, item_ids: set[str]) -> None:
    """The definition of a game was just rewritten from its universe: every place is the
    universe's again, and so are the objects it defines."""
    state = _read_state(conn)
    if not state:
        return
    state["places"] = []
    state["items"] = [i for i in state.get("items", []) if i not in item_ids]
    conn.execute("INSERT OR REPLACE INTO Save_Meta (key, value) VALUES (?, ?);", (_META_KEY, json.dumps(state)))


def apply_to_save(save_db: str | Path, registry: Any = None) -> bool:
    """Bring the mods' content of a game in line with the active mods.

    Nothing happens when it already is, when no modpack is loaded, or on a database that
    is not a separate save (a universe never receives the content of a mod). The gauges and
    characters of a mod that is off are hidden, not lost: they come back with it, as they
    were. An object that someone holds stays. Returns True on change.
    """
    from axiom.savestore import is_separated_save_db

    if registry is None:
        from axiom.kernel.registry import get_active_registry
        registry = get_active_registry()
    if registry is None or not is_separated_save_db(save_db):
        return False

    with closing(sqlite3.connect(str(save_db))) as conn, conn:
        before = _read_state(conn)
        wanted = _gather(conn, registry, before)
        digest = hashlib.sha256(json.dumps(vars(wanted)).encode("utf-8")).hexdigest()
        count = wanted.size()
        if _present(conn, before) == count + len(before.get("kept_items", [])) and (
            before.get("digest") == digest or (count == 0 and not before)
        ):
            return False
        kept_items = _write_rows(conn, wanted, before)

        defined = {str(r[0]).lower() for r in conn.execute("SELECT name FROM Stat_Definitions;")}
        stats = {row[1]: row[4] for row in wanted.stats}
        hidden = {n.lower() for n in [*before.get("stats", {}), *before.get("hidden", [])]} - defined
        known = {str(r[0]) for r in conn.execute("SELECT entity_id FROM Entities;")}
        after = {
            "digest": digest,
            "stats": stats,
            "hidden": sorted(hidden),
            "entities": [row[0] for row in wanted.entities],
            "entity_stats": [list(row) for row in wanted.entity_stats],
            "hidden_entities": sorted({*before.get("entities", []), *before.get("hidden_entities", [])} - known),
            "places": [row[0] for row in wanted.places],
            # Remembered once gone: a rewind may bring one back, without its description.
            "items": sorted({row[0] for row in wanted.items} | {*kept_items, *before.get("items", [])}),
            "kept_items": kept_items,
        }
        conn.execute(
            "INSERT OR REPLACE INTO Save_Meta (key, value) VALUES (?, ?);", (_META_KEY, json.dumps(after))
        )
        state_changed = any(
            after[key] != before.get(key, type(after[key])())
            for key in ("stats", "hidden", "entities", "entity_stats", "hidden_entities")
        )
        save_ids = [r[0] for r in conn.execute("SELECT save_id FROM Saves;")] if state_changed else []
        if state_changed:  # taken with other gauges; they only speed up a rebuild
            conn.execute("DELETE FROM Snapshots;")
    if save_ids:
        from axiom.events import EventSourcer
        for save_id in save_ids:
            EventSourcer(str(save_db)).rebuild_state_cache(save_id, force_full=True)
    logger.info("Content of the mods updated in %s (%d item(s)).", save_db, count)
    return True


def _present(conn: sqlite3.Connection, before: dict[str, Any]) -> int:
    """How many rows of mods the game holds now."""
    total = 0
    for kind, (_label, table, pk) in _KINDS.items():
        if kind in _PREFIXED:
            total += conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {pk} LIKE 'mod:%';").fetchone()[0]
        else:
            ours = set(before.get(kind, []))
            extra = " WHERE origin = 'runtime'" if kind == "entities" else ""
            total += len(ours & {str(r[0]) for r in conn.execute(f"SELECT {pk} FROM {table}{extra};")})
    return total


def _write_rows(conn: sqlite3.Connection, data: ModData, before: dict[str, Any]) -> list[str]:
    """Replace the rows of the mods. Returns the objects kept because someone holds them."""
    from axiom.schema import ensure_entity_type

    def ids(kind: str) -> list[tuple[str]]:
        return [(i,) for i in before.get(kind, [])]

    # Foreign keys are off on this connection: nothing else goes with a deleted row.
    conn.execute("DELETE FROM Stat_Type_Links WHERE stat_id LIKE 'mod:%';")
    for kind in _PREFIXED:
        _label, table, pk = _KINDS[kind]
        conn.execute(f"DELETE FROM {table} WHERE {pk} LIKE 'mod:%';")
    conn.executemany(
        "DELETE FROM Entity_Stats WHERE entity_id = ? AND entity_id IN "
        "(SELECT entity_id FROM Entities WHERE origin = 'runtime');", ids("entities")
    )
    conn.executemany("DELETE FROM Entities WHERE entity_id = ? AND origin = 'runtime';", ids("entities"))
    conn.executemany("DELETE FROM Location_Connections WHERE ? IN (source_id, target_id);", ids("places"))
    conn.executemany("DELETE FROM Locations WHERE location_id = ?;", ids("places"))
    wanted_items = {row[0] for row in data.items}
    held = items_in_play(conn)
    kept = [i for i in before.get("items", []) if i in held and i not in wanted_items]
    conn.executemany("DELETE FROM Item_Definitions WHERE item_id = ?;",
                     [row for row in ids("items") if row[0] not in kept])

    conn.executemany(
        "INSERT INTO Lore_Book (entry_id, category, name, keywords, content) VALUES (?, ?, ?, ?, ?);", data.lore
    )
    conn.executemany(
        "INSERT INTO Stat_Definitions (stat_id, name, description, value_type, parameters) "
        "VALUES (?, ?, ?, ?, ?);", data.stats
    )
    for type_id in [link[1] for link in data.stat_links] + [row[1] for row in data.entities]:
        ensure_entity_type(conn, type_id)
    conn.executemany("INSERT OR IGNORE INTO Stat_Type_Links (stat_id, type_id) VALUES (?, ?);", data.stat_links)
    conn.executemany(
        "INSERT INTO Rules (rule_id, priority, conditions, actions, target_entity) VALUES (?, ?, ?, ?, ?);",
        data.rules,
    )
    conn.executemany(
        "INSERT INTO Scheduled_Events (event_id, trigger_minute, title, description) VALUES (?, ?, ?, ?);",
        data.events,
    )
    # 'runtime': never exported with the universe, kept when the universe is edited.
    conn.executemany(
        "INSERT INTO Entities (entity_id, entity_type, name, description, is_active, origin) "
        "VALUES (?, ?, ?, ?, ?, 'runtime');", data.entities
    )
    conn.executemany(
        "INSERT OR REPLACE INTO Entity_Stats (entity_id, stat_key, stat_value) VALUES (?, ?, ?);", data.entity_stats
    )
    conn.executemany(
        "INSERT INTO Locations (location_id, name, scale, parent_id, description, x, y) "
        "VALUES (?, ?, ?, ?, ?, ?, ?);", data.places
    )
    conn.executemany(
        "INSERT OR IGNORE INTO Location_Connections (source_id, target_id, distance_km) VALUES (?, ?, ?);", data.ways
    )
    conn.executemany(
        "INSERT INTO Item_Definitions "
        "(item_id, name, description, category, weight, rarity, is_container, capacity) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?);", data.items
    )
    return kept


def _read_state(conn: sqlite3.Connection) -> dict[str, Any]:
    try:
        row = conn.execute("SELECT value FROM Save_Meta WHERE key = ?;", (_META_KEY,)).fetchone()
        state = json.loads(row[0]) if row else {}
    except (sqlite3.Error, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def ids_from_mods(conn: sqlite3.Connection, kind: str) -> list[str]:
    """Ids of the ``entities``, ``places`` or ``items`` that mods brought to this game."""
    return [str(i) for i in _read_state(conn).get(kind, [])]


def hide_gauges_of_absent_mods(
    conn: sqlite3.Connection,
    stats: dict[str, dict[str, str]],
    base: dict[str, dict[str, str]],
) -> None:
    """Remove from replayed ``stats`` the characters and gauges of mods that are off, unless
    the universe gives the character that stat (``base``)."""
    state = _read_state(conn)
    for entity_id in state.get("hidden_entities", []):
        stats.pop(entity_id, None)
    hidden = set(state.get("hidden", []))
    if not hidden:
        return
    for entity_id, values in stats.items():
        own = {key.lower() for key in base.get(entity_id, {})}
        for key in [k for k in values if k.lower() in hidden and k.lower() not in own]:
            del values[key]
