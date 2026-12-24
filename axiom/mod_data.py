"""axiom/mod_data.py — the content that mods bring without code (DOC §6, §11).

A mod may ship a `data/` folder, written like the text files of a universe:

    data/lore/**/*.md            lore entries
    data/stats/definitions.toml  stats (`parameters.start` = value at the start)
    data/rules/*.toml            rules
    data/prompts/*.md            instructions for the narrator

The loader contributes the folder to the slot `axiom.kernel:data_folders`; the content of
the active mods is added to every game, whatever its universe. It is written in the save
database only, under ids starting with ``mod:``: the universe itself never changes. On the
same id (or stat name) the universe wins, then the first mod of the order.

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

DATA_FOLDERS_SLOT = "axiom.kernel:data_folders"
ID_PREFIX = "mod:"

_META_KEY = "mod_data"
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
            or name == "stats/definitions.toml"
            or (top in ("rules", "prompts") and len(rel.parts) == 2
                and path.suffix == (".toml" if top == "rules" else ".md"))
        ):
            continue
        raise ModDataError(
            f"data/{name} is not read by Axiom. Expected: lore/*.md, stats/definitions.toml, "
            "rules/*.toml, prompts/*.md."
        )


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


def read_folder(folder: str | Path) -> ModData:
    """Read and check the `data/` folder of a mod. Raises ModDataError."""
    from axiom.compile import CompileError, _parse_lore, _parse_rules, _parse_stat_definitions

    folder = Path(folder)
    _check_files(folder)
    try:
        stats, links = _parse_stat_definitions(folder)
        data = ModData(_parse_lore(folder, set()), stats, links, _parse_rules(folder))
        for prompt in (folder / "prompts").glob("*.md"):
            prompt.read_text(encoding="utf-8")
    except (CompileError, ValueError, TypeError, AttributeError, KeyError) as err:
        raise ModDataError(str(err)) from err
    for stat_id, _name, _description, value_type, _params in data.stats:
        if value_type not in ("numeric", "categorical"):
            raise ModDataError(f"stat '{stat_id}': value_type is \"numeric\" or \"categorical\".")
    for rule in data.rules:
        _check_rule(rule)
    for kind, rows in (("lore entry", data.lore), ("stat", data.stats), ("rule", data.rules)):
        ids = [str(row[0]).lower() for row in rows]
        twice = {i for i in ids if ids.count(i) > 1}
        if twice:
            raise ModDataError(f"{kind} defined twice: {', '.join(sorted(twice))}.")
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

def _gather(conn: sqlite3.Connection, registry: Any) -> ModData:
    """Rows of all the active mods, without what the universe (or a mod before) defines."""
    taken: dict[str, set[str]] = {}
    for kind, sql in (
        ("lore", "SELECT entry_id FROM Lore_Book WHERE entry_id NOT LIKE 'mod:%'"),
        ("stats", "SELECT stat_id FROM Stat_Definitions WHERE stat_id NOT LIKE 'mod:%' "
                  "UNION SELECT name FROM Stat_Definitions WHERE stat_id NOT LIKE 'mod:%'"),
        ("rules", "SELECT rule_id FROM Rules WHERE rule_id NOT LIKE 'mod:%'"),
    ):
        taken[kind] = {str(row[0]).lower() for row in conn.execute(sql)}

    out = ModData()
    for mod_id, folder in registry.get_slot_entries(DATA_FOLDERS_SLOT):
        try:
            data = read_folder(folder)
        except Exception as err:
            registry.report_fault(mod_id, "data/", err)
            continue
        prefix = f"{ID_PREFIX}{mod_id}:"
        kept_stats = set()
        for kind in ("lore", "stats", "rules"):
            rows, names = getattr(out, kind), taken[kind]
            for row in getattr(data, kind):
                own = {str(row[0]).lower()} | ({str(row[1]).lower()} if kind == "stats" else set())
                if own & names:
                    continue
                names |= own
                rows.append((prefix + str(row[0]), *row[1:]))
                if kind == "stats":
                    kept_stats.add(row[0])
        out.stat_links += [(prefix + sid, tid) for sid, tid in data.stat_links if sid in kept_stats]
    return out


def apply_to_save(save_db: str | Path, registry: Any = None) -> bool:
    """Bring the mods' content of a game in line with the active mods.

    Nothing happens when it already is, when no modpack is loaded, or on a database that
    is not a separate save (a universe never receives the content of a mod). The gauges of
    a mod that is off are hidden, not lost: they come back with it. Returns True on change.
    """
    from axiom.savestore import is_separated_save_db

    if registry is None:
        from axiom.kernel.registry import get_active_registry
        registry = get_active_registry()
    if registry is None or not is_separated_save_db(save_db):
        return False

    with closing(sqlite3.connect(str(save_db))) as conn, conn:
        wanted = _gather(conn, registry)
        before = _read_state(conn)
        digest = hashlib.sha256(
            json.dumps([wanted.lore, wanted.stats, wanted.stat_links, wanted.rules]).encode("utf-8")
        ).hexdigest()
        present = conn.execute(
            "SELECT (SELECT COUNT(*) FROM Lore_Book WHERE entry_id LIKE 'mod:%')"
            " + (SELECT COUNT(*) FROM Stat_Definitions WHERE stat_id LIKE 'mod:%')"
            " + (SELECT COUNT(*) FROM Rules WHERE rule_id LIKE 'mod:%');"
        ).fetchone()[0]
        count = len(wanted.lore) + len(wanted.stats) + len(wanted.rules)
        if present == count and (before.get("digest") == digest or (count == 0 and not before)):
            return False
        _write_rows(conn, wanted)

        defined = {str(r[0]).lower() for r in conn.execute("SELECT name FROM Stat_Definitions;")}
        stats = {row[1]: row[4] for row in wanted.stats}
        hidden = {n.lower() for n in [*before.get("stats", {}), *before.get("hidden", [])]} - defined
        after = {"digest": digest, "stats": stats, "hidden": sorted(hidden)}
        conn.execute(
            "INSERT OR REPLACE INTO Save_Meta (key, value) VALUES (?, ?);", (_META_KEY, json.dumps(after))
        )
        gauges_changed = (stats, after["hidden"]) != (before.get("stats", {}), before.get("hidden", []))
        save_ids = [r[0] for r in conn.execute("SELECT save_id FROM Saves;")] if gauges_changed else []
        if gauges_changed:  # taken with other gauges; they only speed up a rebuild
            conn.execute("DELETE FROM Snapshots;")
    if save_ids:
        from axiom.events import EventSourcer
        for save_id in save_ids:
            EventSourcer(str(save_db)).rebuild_state_cache(save_id, force_full=True)
    logger.info("Content of the mods updated in %s (%d item(s)).", save_db, count)
    return True


def _write_rows(conn: sqlite3.Connection, data: ModData) -> None:
    from axiom.schema import ensure_entity_type

    conn.execute("DELETE FROM Stat_Type_Links WHERE stat_id LIKE 'mod:%';")
    conn.execute("DELETE FROM Stat_Definitions WHERE stat_id LIKE 'mod:%';")
    conn.execute("DELETE FROM Lore_Book WHERE entry_id LIKE 'mod:%';")
    conn.execute("DELETE FROM Rules WHERE rule_id LIKE 'mod:%';")
    conn.executemany(
        "INSERT INTO Lore_Book (entry_id, category, name, keywords, content) VALUES (?, ?, ?, ?, ?);", data.lore
    )
    conn.executemany(
        "INSERT INTO Stat_Definitions (stat_id, name, description, value_type, parameters) "
        "VALUES (?, ?, ?, ?, ?);", data.stats
    )
    for _stat_id, type_id in data.stat_links:
        ensure_entity_type(conn, type_id)
    conn.executemany("INSERT OR IGNORE INTO Stat_Type_Links (stat_id, type_id) VALUES (?, ?);", data.stat_links)
    conn.executemany(
        "INSERT INTO Rules (rule_id, priority, conditions, actions, target_entity) VALUES (?, ?, ?, ?, ?);",
        data.rules,
    )


def _read_state(conn: sqlite3.Connection) -> dict[str, Any]:
    try:
        row = conn.execute("SELECT value FROM Save_Meta WHERE key = ?;", (_META_KEY,)).fetchone()
        state = json.loads(row[0]) if row else {}
    except (sqlite3.Error, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def hide_gauges_of_absent_mods(
    conn: sqlite3.Connection,
    stats: dict[str, dict[str, str]],
    base: dict[str, dict[str, str]],
) -> None:
    """Remove from replayed ``stats`` the gauges of mods that are off, unless the universe
    gives the character that stat (``base``)."""
    hidden = set(_read_state(conn).get("hidden", []))
    if not hidden:
        return
    for entity_id, values in stats.items():
        own = {key.lower() for key in base.get(entity_id, {})}
        for key in [k for k in values if k.lower() in hidden and k.lower() not in own]:
            del values[key]
