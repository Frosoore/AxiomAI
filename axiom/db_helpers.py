"""
workers/db_helpers.py

Synchronous database helper functions for one-time UI bootstrap reads.

These are small, fast, lightweight operations that are acceptable to run
on the main thread during view construction or session initialisation
(e.g. reading 1–2 rows of metadata at session start).

All SQL strings in the project are concentrated in database/ and workers/
modules — never in ui/ files — to satisfy the MVC separation mandate.
"""

from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
import uuid
from datetime import datetime, timezone
from pathlib import Path

from axiom.logger import logger
from axiom.schema import get_connection
from axiom.kernel.patcher import patchable

def apply_stat_preset(db_path: str, preset_name: str) -> int:
    """Apply a stat preset to a universe database.

    Args:
        db_path: Path to the universe .db file.
        preset_name: Key in STAT_PRESETS.

    Returns:
        Number of stats successfully added.
    """
    from axiom.presets import STAT_PRESETS, generate_stat_id
    from axiom.schema import migrate_stat_definitions_table

    if preset_name not in STAT_PRESETS:
        return 0

    migrate_stat_definitions_table(db_path)
    stats_to_add = STAT_PRESETS[preset_name]
    added_count = 0

    with get_connection(db_path) as conn:
        for s in stats_to_add:
            try:
                # Check if a stat with the same name already exists
                existing = conn.execute(
                    "SELECT 1 FROM Stat_Definitions WHERE name = ?;",
                    (s["name"],)
                ).fetchone()
                if existing:
                    continue

                stat_id = generate_stat_id(s["name"])
                conn.execute(
                    "INSERT INTO Stat_Definitions (stat_id, name, description, value_type, parameters) "
                    "VALUES (?, ?, ?, ?, ?);",
                    (stat_id, s["name"], s["description"], s["value_type"], json.dumps(s["parameters"]))
                )
                added_count += 1
            except sqlite3.Error:
                continue
        conn.commit()

    return added_count

def read_universe_card_metadata(db_path: str) -> tuple[str, str, str, str]:
    """Read display metadata for a universe card widget.

    Args:
        db_path: Path to the universe .db file.

    Returns:
        Tuple of (universe_name, last_updated_str, difficulty_str, description_str).
        Returns sensible defaults on any error.
    """
    name = Path(db_path).stem.replace("_", " ").title()
    last_updated = "Never"
    difficulty = "Normal"
    description = ""
    try:
        with get_connection(db_path) as conn:
            row = conn.execute(
                "SELECT value FROM Universe_Meta WHERE key = 'universe_name';"
            ).fetchone()
            if row:
                name = str(row["value"]).strip()
            row = conn.execute(
                "SELECT value FROM Universe_Meta WHERE key = 'universe_description';"
            ).fetchone()
            if row:
                from axiom.translations import translated_text
                description = translated_text(conn, "description", str(row["value"]).strip())
            row = conn.execute(
                "SELECT player_name, difficulty, last_updated FROM Saves "
                "ORDER BY last_updated DESC LIMIT 1;"
            ).fetchone()
            if row:
                last_updated = str(row["last_updated"])[:10].strip()
                difficulty = str(row["difficulty"]).strip()
    except (sqlite3.Error, FileNotFoundError):
        pass
    return name, last_updated, difficulty, description


def provision_blank_universe(db_path: str, name: str) -> None:
    """Insert default Universe_Meta rows into a freshly provisioned database.

    Args:
        db_path: Path to the universe .db file (already schema-provisioned).
        name:    Human-readable universe name.
    """
    with get_connection(db_path) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO Universe_Meta (key, value) VALUES (?, ?);",
            ("universe_name", name),
        )
        conn.execute(
            "INSERT OR REPLACE INTO Universe_Meta (key, value) VALUES (?, ?);",
            ("universe_description", ""),
        )
        conn.execute(
            "INSERT OR REPLACE INTO Universe_Meta (key, value) VALUES (?, ?);",
            ("world_tension_level", "0.3"),
        )
        conn.execute(
            "INSERT OR REPLACE INTO Universe_Meta (key, value) VALUES (?, ?);",
            ("system_prompt", f"You are the narrator of '{name}'."),
        )
        conn.commit()


def create_new_save(
    db_path: str,
    player_name: str,
    difficulty: str,
    player_persona: str = "",
) -> str:
    """Insert a new save row and return its save_id.

    Args:
        db_path:        Path to the universe .db file.
        player_name:    Player's chosen name.
        difficulty:     "Normal" or "Hardcore".
        player_persona: Optional background / persona text for the player.

    Returns:
        The newly created UUID save_id string.
    """
    from axiom.schema import (
        migrate_saves_table,
        migrate_lore_book_table,
        migrate_saves_difficulty_constraint,
        migrate_indexes,
        migrate_schema,
    )

    migrate_saves_table(db_path)
    migrate_saves_difficulty_constraint(db_path)
    migrate_lore_book_table(db_path)
    migrate_indexes(db_path)
    migrate_schema(db_path)
    save_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    with get_connection(db_path) as conn:
        conn.execute(
            "INSERT INTO Saves (save_id, player_name, difficulty, last_updated, player_persona, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?);",
            (save_id, player_name, difficulty, now, player_persona, now),
        )
        conn.commit()
    return save_id


def load_saves(db_path: str) -> list[dict]:
    """Read all saves for a universe, sorted most-recent first.

    Runs the player_persona migration automatically so older databases
    remain compatible.

    Args:
        db_path: Path to the universe .db file.

    Returns:
        List of save dicts with keys: save_id, player_name, difficulty,
        last_updated, player_persona.
    """
    from axiom.schema import (
        migrate_saves_table,
        migrate_lore_book_table,
        migrate_saves_difficulty_constraint,
        migrate_indexes,
        migrate_schema,
    )

    try:
        migrate_saves_table(db_path)
        migrate_saves_difficulty_constraint(db_path)
        migrate_lore_book_table(db_path)
        migrate_indexes(db_path)
    except sqlite3.Error:
        logger.exception("Pre-list save migrations failed for %s", db_path)
    try:
        migrate_schema(db_path)
    except sqlite3.Error:
        # A failed upgrade must not hide the playthrough on the Hub.
        logger.exception("Schema migrate failed while listing %s", db_path)
    try:
        with get_connection(db_path) as conn:
            rows = conn.execute(
                "SELECT save_id, player_name, difficulty, last_updated, player_persona, created_at "
                "FROM Saves ORDER BY last_updated DESC;"
            ).fetchall()
        return [
            {
                "save_id": r["save_id"],
                "player_name": r["player_name"],
                "difficulty": r["difficulty"],
                "last_updated": r["last_updated"],
                "player_persona": r["player_persona"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]
    except (sqlite3.Error, FileNotFoundError):
        return []


def load_rules_for_session(db_path: str) -> list[dict]:
    """Read all rules from a universe database for session initialisation.

    Args:
        db_path: Path to the universe .db file.

    Returns:
        List of rule dicts in canonical Rules Engine schema.
        Empty list if the database cannot be read.
    """
    try:
        with get_connection(db_path) as conn:
            rows = conn.execute(
                "SELECT rule_id, priority, conditions, actions, target_entity "
                "FROM Rules;"
            ).fetchall()
        return [
            {
                "rule_id": r["rule_id"],
                "priority": r["priority"],
                "conditions": json.loads(r["conditions"]) if r["conditions"] else {},
                "actions": json.loads(r["actions"]) if r["actions"] else [],
                "target_entity": r["target_entity"],
            }
            for r in rows
        ]
    except (sqlite3.Error, FileNotFoundError):
        return []


def load_active_entities(db_path: str) -> list[dict]:
    """Read all active entities (with their stats) for session initialisation.

    Mirrors the shape produced by `workers/db_worker.load_entities_and_rules`
    (the list the GUI feeds to `NarrativeWorker`), so a headless `Session` can
    resolve the Companion Hero entity itself instead of relying on the UI.

    Args:
        db_path: Path to the universe .db file.

    Returns:
        List of entity dicts: `{entity_id, entity_type, name, description, stats}`.
        Empty list if the database cannot be read.
    """
    try:
        with get_connection(db_path) as conn:
            e_rows = conn.execute(
                "SELECT entity_id, entity_type, name, description "
                "FROM Entities WHERE is_active = 1;"
            ).fetchall()
            entities = []
            for r in e_rows:
                eid = r["entity_id"]
                stats = {
                    s["stat_key"]: s["stat_value"]
                    for s in conn.execute(
                        "SELECT stat_key, stat_value FROM Entity_Stats "
                        "WHERE entity_id = ?;",
                        (eid,),
                    )
                }
                entities.append(
                    {
                        "entity_id": eid,
                        "entity_type": r["entity_type"],
                        "name": r["name"],
                        "description": r["description"],
                        "stats": stats,
                    }
                )
        return entities
    except (sqlite3.Error, FileNotFoundError):
        return []


def load_definition_stats(db_path: str) -> dict[str, dict[str, str]]:
    """Initial stats from the universe definition (Entity_Stats).

    State_Cache only holds *changes* after play starts. The sidebar and
    ``rebuild_state_cache`` must overlay those changes on this base, or a
    player entity with six authored stats shows as empty / one random key.
    """
    try:
        with get_connection(db_path) as conn:
            return definition_stats(conn)
    except (sqlite3.Error, FileNotFoundError):
        return {}


def definition_stats(conn: sqlite3.Connection, entity_ids: Any = None) -> dict[str, dict[str, str]]:
    """Initial stats of the active entities: `Entity_Stats`, completed by the ``start``
    parameter of the stat definitions. ``entity_ids`` (lower case) limits the entities."""
    wanted, args = "", ()
    if entity_ids is not None:
        args = tuple(entity_ids)
        wanted = f" AND LOWER(entity_id) IN ({','.join('?' * len(args))})"
    out: dict[str, dict[str, str]] = {}
    try:
        types = dict(conn.execute(f"SELECT entity_id, entity_type FROM Entities WHERE is_active = 1{wanted};", args).fetchall())
    except sqlite3.OperationalError:  # minimal database: no Entities table
        types = None
    try:
        rows = conn.execute(
            f"SELECT entity_id, stat_key, stat_value FROM Entity_Stats WHERE 1 = 1{wanted};", args
        ).fetchall()
    except sqlite3.OperationalError:
        rows = []
    for entity_id, key, value in rows:
        if types is None or entity_id in types:
            out.setdefault(entity_id, {})[key] = str(value)
    if types:
        try:
            for stat_id, name, params in conn.execute(
                "SELECT stat_id, name, parameters FROM Stat_Definitions WHERE parameters LIKE '%\"start\"%';"
            ).fetchall():
                start = json.loads(params).get("start")
                if start is None:
                    continue
                allowed = {r[0] for r in conn.execute(
                    "SELECT type_id FROM Stat_Type_Links WHERE stat_id = ?;", (stat_id,)
                )}
                for entity_id, entity_type in types.items():
                    stats = out.get(entity_id, {})
                    if (allowed and entity_type not in allowed) or name.lower() in {k.lower() for k in stats}:
                        continue
                    out.setdefault(entity_id, {})[name] = str(start)
        except (sqlite3.OperationalError, ValueError, AttributeError):
            pass
    return out


def get_max_turn_id(db_path: str, save_id: str) -> int:
    """Read the highest turn_id from Event_Log for a save (session resume).

    Args:
        db_path:  Path to the universe .db file.
        save_id:  The save to query.

    Returns:
        The maximum turn_id, or 0 if no events exist.
    """
    try:
        with get_connection(db_path) as conn:
            row = conn.execute(
                "SELECT MAX(turn_id) FROM Event_Log WHERE save_id = ?;",
                (save_id,),
            ).fetchone()
        if row and row[0] is not None:
            return int(row[0])
    except (sqlite3.Error, FileNotFoundError):
        pass
    return 0


def get_current_time(db_path: str, save_id: str) -> int:
    """Read the highest in_game_time for a save via the registered storage provider.

    Args:
        db_path:  Path to the universe .db file.
        save_id:  The save to query.

    Returns:
        The maximum in_game_time in minutes, or 0 if no timeline exists.
    """
    from axiom.storage_registry import get_current_time as _get_time
    return _get_time(db_path, save_id)


def _place_words(text: str) -> frozenset[str]:
    plain = "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c))
    words = re.findall(r"[^\W_]+", plain.replace("'s", ""))
    return frozenset(w for w in words if w not in {"the", "of", "a", "le", "la", "les", "l", "de", "du", "des", "d", "s"})


# Words that name a part of a place, not another place.
_PLACE_DETAILS = frozenset(
    "street streets city town village inside interior entrance center centre area main rue rues ville centre interieur "
    "entree quartier".split()
)


def resolve_location_id(db_path: str, value: str) -> str:
    """The id of the place that ``value`` names. An AI often writes the name of a place, or an
    id made from it ("bunker_hunters_guild_hall" for "The Bunker-Hunters' Guild Hall").
    An unknown or ambiguous place is returned as it is: the story may invent some."""
    with get_connection(db_path) as conn:
        places = [(str(r[0]), str(r[1])) for r in conn.execute("SELECT location_id, name FROM Locations;")]
    if any(value == place_id for place_id, _name in places):
        return value
    words = _place_words(value)
    if not words:
        return value
    tests = (
        lambda place: words in place,
        lambda place: any(words < known or (known and known < words and words - known <= _PLACE_DETAILS) for known in place),
    )
    for test in tests:
        found = [place_id for place_id, name in places if test((_place_words(place_id), _place_words(name)))]
        if len(found) == 1:
            return found[0]
        if found:
            break
    return value


@patchable("axiom.db_helpers:get_spatial_context")
def get_spatial_context(db_path: str, location_id: str) -> dict:
    """Fetch the breadcrumb path and immediate neighbors for a location.

    Args:
        db_path: Path to the universe .db file.
        location_id: The ID of the current location.

    Returns:
        Dict with 'breadcrumb' (str), 'description' (str), and 'neighbors' (list of dicts).
    """
    breadcrumb = []
    description = ""
    neighbors = []
    known_places: list[dict] = []

    try:
        with get_connection(db_path) as conn:
            # 1. Trace breadcrumbs up to the root
            curr_id = location_id
            visited = set()
            while curr_id and curr_id not in visited:
                visited.add(curr_id)
                row = conn.execute(
                    "SELECT name, parent_id, description FROM Locations WHERE location_id = ?;",
                    (curr_id,)
                ).fetchone()
                if not row:
                    break
                
                if curr_id == location_id:
                    description = row["description"]
                
                breadcrumb.append(row["name"])
                curr_id = row["parent_id"]
            
            breadcrumb.reverse()
            
            # 2. Fetch direct neighbors
            n_rows = conn.execute(
                """
                SELECT l.location_id, l.name, c.distance_km 
                FROM Location_Connections c
                JOIN Locations l ON c.target_id = l.location_id
                WHERE c.source_id = ?;
                """,
                (location_id,)
            ).fetchall()
            from axiom.world_map import Roads
            roads = Roads.read(conn).links.get(location_id, {})
            neighbors = [{**dict(r), "minutes": roads[r["location_id"]][1]} for r in n_rows]
            near = {location_id, *(n["location_id"] for n in neighbors)}
            if location_id:  # the routes are rarely all drawn: the narrator must know every ID
                known_places = [dict(r) for r in conn.execute(
                    "SELECT location_id, name FROM Locations ORDER BY rowid LIMIT 40;"
                ) if r["location_id"] not in near]

    except Exception as e:
        logger.error(f"[DB_HELPERS] Error fetching spatial context for {location_id}: {e}")

    return {
        "breadcrumb": " > ".join(breadcrumb) if breadcrumb else str(location_id or "").replace("_", " ") or "Unknown",
        "description": description,
        "neighbors": neighbors,
        "known_places": known_places,
    }


def create_player_entity(db_path: str, name: str, description: str = "") -> str:
    """Create a player entity (origin='runtime') with its default stats.

    Returns:
        The created entity_id (derived from the name, disambiguated on
        collision).
    """
    import re

    from axiom.schema import migrate_entities_origin_column

    migrate_entities_origin_column(db_path)

    eid = re.sub(r"[^a-z0-9]", "_", name.lower()).strip("_")
    if not eid:
        eid = f"player_{int(datetime.now().timestamp())}"

    with get_connection(db_path) as conn:
        if conn.execute("SELECT 1 FROM Entities WHERE entity_id = ?;", (eid,)).fetchone():
            eid = f"{eid}_{int(datetime.now().timestamp() % 1000)}"

        # origin='runtime' : le joueur n'appartient pas à la définition de
        # l'univers — le hot reload / refresh ne doit jamais y toucher (§7.6).
        conn.execute(
            "INSERT INTO Entities (entity_id, name, entity_type, description, is_active, origin) "
            "VALUES (?, ?, 'player', ?, 1, 'runtime');",
            (eid, name, description),
        )

        # Stats par défaut : 10 pour chaque définition existante (la version
        # avancée lirait `parameters` pour typer la valeur).
        for row in conn.execute("SELECT name FROM Stat_Definitions;").fetchall():
            conn.execute(
                "INSERT INTO Entity_Stats (entity_id, stat_key, stat_value) VALUES (?, ?, ?);",
                (eid, row[0], "10"),
            )
        conn.commit()
    return eid


# ---------------------------------------------------------------------------
# Entity / stat resolution shared by the turn and the mods (LLM aliases)
# ---------------------------------------------------------------------------

def load_entity_meta(db_path: str) -> dict[str, dict[str, str]]:
    """entity_id -> {name, entity_type, entity_role} of the active entities."""
    if not db_path:
        return {}
    try:
        with get_connection(db_path) as conn:
            cols = {c[1] for c in conn.execute("PRAGMA table_info(Entities);")}
            role_sel = "entity_role" if "entity_role" in cols else "entity_type"
            rows = conn.execute(
                f"SELECT entity_id, name, entity_type, {role_sel} AS entity_role "
                "FROM Entities WHERE is_active = 1;"
            ).fetchall()
    except sqlite3.Error:
        return {}
    return {
        r["entity_id"]: {
            "name": r["name"] or "",
            "entity_type": r["entity_type"] or "",
            "entity_role": r["entity_role"] or r["entity_type"] or "",
        }
        for r in rows
    }


def resolve_entity_id(
    raw: str,
    all_stats: dict[str, dict[str, str]],
    meta: dict[str, dict[str, str]] | None = None,
) -> str:
    """Map an LLM alias (any case, the entity's name, 'player') onto the real entity_id."""
    raw = str(raw or "").strip()
    meta = meta or {}
    if not raw:
        return raw
    if raw in all_stats or raw in meta:
        return raw
    lower = raw.lower()
    for eid in list(all_stats) + [k for k in meta if k not in all_stats]:
        if eid.lower() == lower:
            return eid
    for eid, info in meta.items():
        if (info.get("name") or "").lower() == lower:
            return eid
    if lower == "player":
        players = [
            eid for eid, info in meta.items()
            if info.get("entity_role") == "player" or info.get("entity_type") == "player"
        ]
        if len(players) == 1:
            return players[0]
        if "player" in all_stats or "player" in meta:
            return "player"
    # "docteur_voss" for "Doctor Sereth Voss": every word but the title is in one single name.
    words = _place_words(raw) - _TITLES
    named = [eid for eid, info in meta.items() if words and words <= _place_words(f"{eid} {info.get('name') or ''}")]
    return named[0] if len(named) == 1 else raw


_TITLES = frozenset(
    "npc doctor docteur dr captain capitaine sir lord lady king queen roi reine emperor empereur mister mr mrs miss "
    "monsieur madame mademoiselle maitre master sergeant sergent father mother pere mere".split()
)


def load_defined_stat_names(db_path: str) -> set[str]:
    """Lowercased names and ids of the universe's stat definitions."""
    if not db_path:
        return set()
    try:
        with get_connection(db_path) as conn:
            rows = conn.execute("SELECT name, stat_id FROM Stat_Definitions;").fetchall()
    except sqlite3.Error:
        return set()
    return {str(r[0]).lower() for r in rows if r[0]} | {str(r[1]).lower() for r in rows if r[1]}


def replace_map(conn: sqlite3.Connection, locations: list[dict], connections: list[dict]) -> None:
    """Replace the universe map with what an editor sends, in any order.

    Parents are written before their children; a location whose parent is gone (or which is
    its own ancestor) becomes a root; connections to missing locations are dropped and a
    repeated pair keeps its last distance.
    """
    conn.execute("DELETE FROM Location_Connections;")
    conn.execute("DELETE FROM Locations;")
    waiting = {str(loc["location_id"]): loc for loc in locations}
    written: set[str] = set()
    while waiting:
        ready = [i for i, loc in waiting.items() if (loc.get("parent_id") or None) not in waiting]
        for loc_id in ready or list(waiting)[:1]:
            loc = waiting.pop(loc_id)
            parent = loc.get("parent_id")
            conn.execute(
                "INSERT INTO Locations (location_id, name, scale, parent_id, description, x, y) "
                "VALUES (?, ?, ?, ?, ?, ?, ?);",
                (loc_id, loc["name"], loc["scale"], parent if parent in written else None,
                 loc.get("description") or "", loc.get("x") or 0, loc.get("y") or 0),
            )
            written.add(loc_id)
    for link in connections:
        if link["source_id"] in written and link["target_id"] in written:
            conn.execute(
                "INSERT OR REPLACE INTO Location_Connections (source_id, target_id, distance_km) "
                "VALUES (?, ?, ?);",
                (link["source_id"], link["target_id"], int(link.get("distance_km") or 0)),
            )


_TITLES = frozenset(
    "the old young mr mrs miss ms dr sir lady lord captain doctor father mother brother sister uncle aunt king queen prince "
    "princess big little le la les un une vieux vieille jeune monsieur madame der die das alte alter herr frau el los las viejo "
    "vieja don doña il lo vecchio vecchia signor signora o a os as velho velha of de du des von van and et".split()
)


def name_words(name: str) -> set[str]:
    """The words by which a text can name somebody: "Mr Ansel" and "Benedikt" are "Benedikt Ansel"."""
    import re
    words = re.findall(r"\w+", str(name or "").lower())
    own = {w for w in words if len(w) > 2 and w not in _TITLES}
    # No space between words in Japanese or Chinese: the whole name, found by the callers as it is.
    return own or set(words)


def people_met(db_path: str, save_id: str, stats: dict[str, dict], player_id: str = "player") -> set[str]:
    """Who the player knows of: here now, or named in the story. The interfaces show nobody
    else, nor where they are: it would tell the secrets of the world."""
    import re

    place = (stats.get(player_id) or {}).get("Location")
    met = {player_id, "player", *(eid for eid, own in stats.items() if place and own.get("Location") == place)}
    with get_connection(db_path) as conn:
        told = " ".join(r[0] for r in conn.execute(
            "SELECT payload FROM Event_Log WHERE save_id = ? AND event_type IN ('user_input', 'narrative_text');", (save_id,)))
    told = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m[1], 16)), told).replace("\\n", " ").lower()  # stored as JSON
    words = set(re.findall(r"\w+", told))
    everyone = load_active_entities(db_path)
    few = len(everyone) <= 2  # a card about one character: the player came for them
    for entity in everyone:
        name = str(entity["name"] or "").lower()
        if few or entity["entity_type"] in ("world", "faction", "player") or name_words(name) & words or (
            not name.isascii() and name and name in told
        ):
            met.add(entity["entity_id"])
    return met


def is_gauge(db_path: str, stat_key: str) -> bool:
    """True for a stat with a maximum (health, stamina): it stops at zero. Without one
    (money, ammunition) it is something the character may not have enough of."""
    try:
        with get_connection(db_path) as conn:
            row = conn.execute(
                "SELECT parameters FROM Stat_Definitions WHERE LOWER(name) = LOWER(?) OR LOWER(stat_id) = LOWER(?);",
                (stat_key, stat_key),
            ).fetchone()
        return bool(row and row[0]) and json.loads(row[0]).get("max") is not None
    except (sqlite3.Error, ValueError, AttributeError):
        return False


def gains_first(changes: Any) -> list[Any]:
    """The changes of a turn, what goes down last: the money of a sale pays for what is bought next,
    whatever the order in which the narrator writes them."""
    def goes_down(change: Any) -> bool:
        return isinstance(change, dict) and str(change.get("delta") or "").strip().startswith("-")
    return sorted(changes, key=goes_down)


def unpaid_amounts(
    db_path: str, changes: list[Any], all_stats: dict[str, dict[str, str]]
) -> tuple[dict[str, list[tuple[str, float]]], set[str]]:
    """Among the stat changes of a turn, what each character spends and does not have
    ({entity_id: [(stat, amount)]}), and those who could pay something else."""
    if not any(isinstance(c, dict) and str(c.get("delta") or "").strip().startswith("-") for c in changes):
        return {}, set()
    from axiom.events import resolve_stat_key, stat_key_aliases_from_definitions

    with get_connection(db_path) as conn:
        aliases = stat_key_aliases_from_definitions(conn)
    meta = load_entity_meta(db_path)
    left: dict[tuple[str, str], float] = {}
    unpaid: dict[str, list[tuple[str, float]]] = {}
    paid: set[str] = set()
    for change in gains_first(changes):
        if not isinstance(change, dict):
            continue
        who = resolve_entity_id(str(change.get("entity_id") or ""), all_stats, meta)
        own = all_stats.get(who, {})
        stat = resolve_stat_key(str(change.get("stat_key") or "").strip(), own, aliases).lower()
        try:
            delta = float(change.get("delta") or 0)
            if (who, stat) not in left:
                left[who, stat] = float(next((v for k, v in own.items() if k.lower() == stat), "x"))
        except (TypeError, ValueError):
            continue
        if left[who, stat] >= 0 and left[who, stat] + delta < 0:
            if not is_gauge(db_path, stat):
                unpaid.setdefault(who, []).append((stat, -delta))
            continue
        left[who, stat] += delta
        if delta < 0 and not is_gauge(db_path, stat):
            paid.add(who)
    return unpaid, paid
