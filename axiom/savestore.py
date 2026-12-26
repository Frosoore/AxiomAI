"""axiom.savestore — saves stored separately from the universe.

The source tree (and its compiled cache) is the universe **definition**;
play-throughs live in dedicated databases::

    ~/AxiomAI/
    |-- universes/<name>/...                   definition (source + cache)
    `-- saves/<universe key>/save_<uuid>.db    one game (runtime state)

Each save db is **self-contained** — full schema, with a **copy of the
definition tables** taken at creation. Benefits:

- `Session` and the whole engine work unchanged (a single DB path);
- patching the universe does not brick the games (they keep their own
  definition, resynchronised on open via `refresh_definition` — in-place,
  runtime entities and game state survive);
- one save = one portable file (trivial export/import).

Backward compatibility: historical saves embedded in the universe `.db`
remain listed and playable as-is (`storage='embedded'`). Only **new** saves
are created as separate files.

Zero Qt dependency: pure engine.
"""

from __future__ import annotations

import json
import re
import sqlite3
import uuid
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any

from axiom import paths
from axiom.compile import hash_directory
from axiom.fsutil import replace_with_retry, unlink_with_retry
from axiom.library import universe_root_for
from axiom.logger import logger
from axiom.schema import create_universe_db

from axiom.storage_registry import get_definition_copy_specs

# Tables de définition copiées de l'univers vers chaque save db (dérivées du registre central).
_DEFINITION_COPY: list[tuple[str, tuple[str, ...]]] = get_definition_copy_specs()


def __getattr__(name: str) -> Any:
    if name == "_RUNTIME_COPY":
        from axiom.storage_registry import get_runtime_copy_specs
        return get_runtime_copy_specs()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

_DDL_SAVE_META = """
CREATE TABLE IF NOT EXISTS Save_Meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


_SAVE_FILE_PREFIX = "save_"
# Since "2", the stats and their snapshots are computed from the universe's starting values.
_STATS_FORMAT = "2"
# Copies being made (or left by a killed process): never games. "pack_tmp_" is the
# name exports used before.
_TEMP_PREFIXES = ("save_tmp_", "pack_tmp_")

class SaveStoreError(Exception):
    """Error from the separate-save store."""


# ---------------------------------------------------------------------------
# Images générées (illustrations de tour) — TICKET-048
#
# Les illustrations vivent hors save db, sous `<data_root>/assets/<save_id>/
# turn_<n>.png`. Elles suivent la save : copiées à la duplication, purgées à
# la suppression, embarquées dans `.axiomsave`, tronquées au rewind. Décision
# assumée : seul le chemin `Session` en génère (pas la file multijoueur).
# ---------------------------------------------------------------------------

def assets_dir_for_save(save_id: str) -> Path:
    """A save's illustrations folder (not created if missing)."""
    from axiom.paths import get_assets_dir

    return get_assets_dir() / save_id


def copy_save_assets(src_save_id: str, dst_save_id: str) -> int:
    """Copy one save's illustrations to another. Returns the number copied."""
    import shutil

    src = assets_dir_for_save(src_save_id)
    if not src.is_dir():
        return 0
    dst = assets_dir_for_save(dst_save_id)
    dst.mkdir(parents=True, exist_ok=True)
    count = 0
    for f in src.glob("turn_*.png"):
        shutil.copyfile(f, dst / f.name)
        count += 1
    return count


def delete_save_assets(save_id: str) -> None:
    """Delete a save's illustrations folder (no-op if missing)."""
    import shutil

    d = assets_dir_for_save(save_id)
    if d.is_dir():
        shutil.rmtree(d, ignore_errors=True)


def truncate_save_assets(save_id: str, last_kept_turn_id: int) -> int:
    """Purge the `turn_<n>.png` files with n > `last_kept_turn_id` (rewind).

    Returns the number of deleted files. Non-conforming names are ignored.
    """
    return truncate_assets_in(assets_dir_for_save(save_id), last_kept_turn_id)


def truncate_assets_in(assets_dir: Path, last_kept_turn_id: int) -> int:
    """Variant of `truncate_save_assets` on an explicit folder (Session with an
    injected data_dir).
    """
    import re

    if not assets_dir.is_dir():
        return 0
    removed = 0
    for f in assets_dir.glob("turn_*.png"):
        m = re.fullmatch(r"turn_(\d+)\.png", f.name)
        if m and int(m.group(1)) > last_kept_turn_id:
            f.unlink(missing_ok=True)
            removed += 1
    return removed


# ---------------------------------------------------------------------------
# Identité univers → dossier de saves
# ---------------------------------------------------------------------------

def universe_key(universe_db: str | Path) -> str:
    """Stable key of a universe, used to file its saves.

    Folder universe: name of the source folder. Flat `.db`: file stem. Based
    on the **shape of the path** only (not on universe.toml existing): the key
    must stay identical even when the source is momentarily missing/broken,
    otherwise the saves become unreachable.
    """
    from axiom.compile import CACHE_DIRNAME

    p = Path(universe_db)
    if p.parent.name == CACHE_DIRNAME:
        return p.parent.parent.name
    return p.stem


def saves_dir_for(universe_db: str | Path) -> Path:
    """A universe's separate-saves folder (not created if missing)."""
    from axiom.paths import get_saves_dir

    return get_saves_dir() / universe_key(universe_db)


def is_separated_save_db(db_path: str | Path) -> bool:
    """True when `db_path` is a separate save (carries a Save_Meta table)."""
    db_path = Path(db_path)
    if not db_path.is_file():
        return False
    try:
        with closing(sqlite3.connect(str(db_path))) as conn:
            row = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='Save_Meta';"
            ).fetchone()
        return row is not None
    except sqlite3.Error:
        return False


# ---------------------------------------------------------------------------
# Création
# ---------------------------------------------------------------------------

def create_save(
    universe_db: str | Path,
    player_name: str,
    difficulty: str,
    player_persona: str = "",
    setup_answers: dict[str, Any] | None = None,
) -> dict:
    """Create a new game in its own `saves/<universe>/save_<uuid>.db` database.

    The universe definition is copied into the save db (self-contained). The
    link to the universe (db + optional source) is recorded in `Save_Meta` for
    resynchronisation on open.

    Turn 0 setup answers and opening narrative (first_message with @tag substitution)
    are written atomically to Event_Log.

    Returns:
        A dict with keys save_id and db_path — db_path is the database to
        hand to `Session` (and to the engine helpers) to play this game.
    """
    # La ligne Saves elle-même (et les migrations runtime habituelles).
    from axiom.db_helpers import create_new_save as _create_row

    container = new_save_container(universe_db)
    try:
        actual_id = _create_row(str(container), player_name, difficulty, player_persona)

        # Initialize Turn 0 atomically in the container before finalizing
        with closing(sqlite3.connect(str(container))) as conn:
            conn.row_factory = sqlite3.Row
            answers = setup_answers or {}
            for q_id, ans in answers.items():
                conn.execute(
                    "INSERT INTO Event_Log (save_id, turn_id, event_type, target_entity, payload) "
                    "VALUES (?, 0, 'setup_answer', ?, ?);",
                    (actual_id, str(q_id), json.dumps({"answer": ans}))
                )

            row = conn.execute(
                "SELECT value FROM Universe_Meta WHERE key = 'first_message';"
            ).fetchone()
            first_message = str(row["value"] if row and row["value"] else "").strip()
            if first_message:
                from axiom.translations import translated_text
                first_message = translated_text(conn, "first_message", first_message).strip()
                variants = [
                    v.strip() for v in
                    re.split(r"\s*---VARIANT---\s*", first_message, flags=re.IGNORECASE)
                    if v.strip()
                ]
                if not variants:
                    variants = [first_message]
                if answers:
                    for i, v in enumerate(variants):
                        for key, val in answers.items():
                            v = re.sub(rf"@{re.escape(str(key))}", str(val), v, flags=re.IGNORECASE)
                        variants[i] = v
                from axiom.prompts import substitute_macros
                variants = [substitute_macros(v, char_name=None, user_name=player_name) for v in variants]
                event_payload = {"active": 0, "variants": variants}
                conn.execute(
                    "INSERT INTO Event_Log (save_id, turn_id, event_type, target_entity, payload) "
                    "VALUES (?, 0, 'narrative_text', 'world', ?);",
                    (actual_id, json.dumps(event_payload))
                )
            conn.commit()

        _ensure_player(container)
        final_db = finalize_save_container(container, actual_id)
    except BaseException:
        _remove_db_files(container)
        raise
    # Materialise State_Cache at genesis (universe base stats + turn 0): the
    # per-turn update only rewrites the touched stats on top of it, so an empty
    # cache would turn a delta into an absolute value (e.g. -15 instead of 85).
    from axiom.events import EventSourcer
    EventSourcer(str(final_db)).rebuild_state_cache(actual_id)
    from axiom.mod_data import apply_to_save
    apply_to_save(final_db)
    from axiom.storage_registry import apply_registered_mod_migrations
    apply_registered_mod_migrations(str(final_db))
    record_save_modpack(final_db)
    return {"save_id": actual_id, "db_path": str(final_db)}


def new_save_container(universe_db: str | Path) -> Path:
    """Prepare a blank save db (definition copied + Save_Meta, no Saves row).

    Common building block of `create_save` and of the imports (`save-import`,
    `save-unpack`): the caller then creates/imports its Saves row(s) and calls
    `finalize_save_container`.
    """
    universe_db = Path(universe_db)
    if not universe_db.is_file():
        raise SaveStoreError(f"Universe database not found: {universe_db}")

    out_dir = saves_dir_for(universe_db)
    out_dir.mkdir(parents=True, exist_ok=True)
    save_db = out_dir / f"save_tmp_{uuid.uuid4().hex}.db"

    _copy_definition(universe_db, save_db)

    src_root = universe_root_for(universe_db)
    meta = {
        "format": "1",
        "stats_format": _STATS_FORMAT,
        "universe_key": universe_key(universe_db),
        "universe_db": str(universe_db),
        "universe_source": str(src_root) if src_root else "",
        "definition_hash": hash_directory(src_root) if src_root else "",
    }
    conn = sqlite3.connect(str(save_db))
    try:
        conn.execute(_DDL_SAVE_META)
        conn.executemany(
            "INSERT OR REPLACE INTO Save_Meta (key, value) VALUES (?, ?);",
            list(meta.items()),
        )
        conn.commit()
    finally:
        conn.close()
    return save_db


def finalize_save_container(container: Path, save_id: str) -> Path:
    """Rename a save container to its real save_id, definitively.

    Flushes the WAL into the main file BEFORE the rename (otherwise the
    -wal/-shm sidecars would stay attached to the old name and the last
    writes would be lost).
    """
    conn = sqlite3.connect(str(container))
    try:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
    finally:
        conn.close()
    final_db = container.parent / f"save_{save_id}.db"
    replace_with_retry(container, final_db)
    for suffix in ("-wal", "-shm"):
        unlink_with_retry(Path(str(container) + suffix), missing_ok=True)
    return final_db


def _copy_definition(universe_db: Path, save_db: Path) -> None:
    """Copie les tables de définition de l'univers vers une save db neuve."""
    # Aligne l'univers sur le schéma courant avant la copie par colonnes.
    from axiom.schema import (
        migrate_entities_table,
        migrate_location_tables,
        migrate_lore_book_table,
        migrate_scheduled_events_table,
        migrate_schema,
        migrate_stat_definitions_table,
    )

    migrate_lore_book_table(str(universe_db))
    migrate_stat_definitions_table(str(universe_db))
    migrate_entities_table(str(universe_db))
    migrate_scheduled_events_table(str(universe_db))
    migrate_location_tables(str(universe_db))
    migrate_schema(str(universe_db))

    if save_db.exists():
        raise SaveStoreError(f"Save db already exists: {save_db}")
    create_universe_db(str(save_db))

    conn = sqlite3.connect(str(save_db))
    try:
        conn.execute("ATTACH DATABASE ? AS universe;", (str(universe_db),))
        conn.execute("PRAGMA defer_foreign_keys=ON;")
        conn.execute("BEGIN;")
        for table, columns in _DEFINITION_COPY:
            cols = ", ".join(columns)
            # OR REPLACE: create_universe_db already seeds Entity_Types (and
            # any other catalog with a known PK), so a plain INSERT would
            # collide on the builtin rows.
            conn.execute(
                f"INSERT OR REPLACE INTO main.{table} ({cols}) "
                f"SELECT {cols} FROM universe.{table};"
            )
        conn.commit()
        conn.execute("DETACH DATABASE universe;")
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Listing / résolution (fusion séparées + legacy embarquées)
# ---------------------------------------------------------------------------

def list_saves(universe_db: str | Path) -> list[dict]:
    """List all the games of a universe, separate **and** embedded (legacy).

    Returns:
        List of dicts in the `db_helpers.load_saves` format, enriched with
        `db_path` (the database to open for this save) and `storage`
        ('separated' | 'embedded'), sorted by `last_updated`, most recent
        first.
    """
    from axiom.db_helpers import load_saves as _load_rows

    universe_db = Path(universe_db)
    out: list[dict] = []

    sep_dir = saves_dir_for(universe_db)
    if sep_dir.is_dir():
        for db_file in sorted(sep_dir.glob("*.db")):
            if db_file.name.startswith(_TEMP_PREFIXES):
                continue  # a copy being made, or left by a crash
            try:
                rows = _load_rows(str(db_file))
            except sqlite3.Error:
                continue  # fichier corrompu : ignoré, pas bloquant
            for row in rows:
                row["db_path"] = str(db_file)
                row["storage"] = "separated"
                out.append(row)

    if universe_db.is_file():
        for row in _load_rows(str(universe_db)):
            row["db_path"] = str(universe_db)
            row["storage"] = "embedded"
            out.append(row)

    out.sort(key=lambda r: r.get("last_updated") or "", reverse=True)
    return out


def resolve_save_db(universe_db: str | Path, save_id: str) -> str | None:
    """Return the database containing `save_id` (separate, or the universe itself)."""
    for row in list_saves(universe_db):
        if row.get("save_id") == save_id:
            return row["db_path"]
    return find_save_db(save_id)


def find_save_db(save_id: str) -> str | None:
    """Find ``save_<id>.db`` under the saves root when listing missed it.

    Falls back to scanning separated ``*.db`` files in case an in-place
    ``fork_save`` created an additional save row inside an existing file.
    """
    sid = (save_id or "").strip()
    if not sid:
        return None
    from axiom.paths import get_saves_dir

    saves_dir = get_saves_dir()
    exact = saves_dir / f"save_{sid}.db"
    if exact.is_file():
        return str(exact)
    try:
        matches = list(saves_dir.glob(f"*/save_{sid}.db"))
    except OSError:
        return None
    if matches:
        return str(matches[0])

    # Fallback: scan separated save databases for a matching Saves row.
    try:
        candidates = list(saves_dir.glob("*.db")) + list(saves_dir.glob("*/*.db"))
    except OSError:
        return None
    for db_file in sorted(candidates):
        if not db_file.is_file() or db_file.name.startswith(_TEMP_PREFIXES):
            continue
        try:
            with closing(sqlite3.connect(str(db_file))) as conn:
                row = conn.execute(
                    "SELECT 1 FROM Saves WHERE save_id = ? LIMIT 1;", (sid,)
                ).fetchone()
                if row is not None:
                    return str(db_file)
        except sqlite3.Error:
            continue
    return None


def rename_save(universe_db: str | Path, save_id: str, new_name: str) -> bool:
    """Rename a save's player_name. Returns False if the save is missing."""
    from axiom.schema import get_connection

    db = resolve_save_db(universe_db, save_id)
    if not db:
        return False
    name = (new_name or "").strip()
    if not name:
        raise SaveStoreError("New name is empty")
    with get_connection(db) as conn:
        cur = conn.execute(
            "UPDATE Saves SET player_name = ? WHERE save_id = ?;",
            (name, save_id),
        )
        conn.commit()
        return cur.rowcount > 0


# ---------------------------------------------------------------------------
# Old message being changed: the later turns are set aside until the new one is written
# ---------------------------------------------------------------------------

@contextmanager
def set_aside_for_edit(db_path: str | Path, turn_id: int):
    """Keep a copy of the game while turn ``turn_id`` is played again. The copy is locked
    as long as this process works on it: if it is killed, the next opening puts it back
    (:func:`recover_interrupted_edit`)."""
    before = Path(f"{db_path}.edit{int(turn_id)}")
    partial = Path(f"{before}.tmp")
    _remove_db_files(partial)
    _sqlite_snapshot_copy(db_path, partial)
    replace_with_retry(partial, before)
    lock = sqlite3.connect(str(before))
    try:
        lock.execute("BEGIN IMMEDIATE;")
        yield before
    finally:
        lock.close()
        _remove_db_files(before)
        _remove_db_files(partial)


def recover_interrupted_edit(db_path: str | Path) -> bool:
    """Put back the game as it was when the application was closed while an old message
    was being played again. True when something was restored."""
    db_path = Path(db_path)
    restored = False
    if not db_path.is_file() or not is_separated_save_db(db_path):
        return restored
    for before in db_path.parent.glob(f"{db_path.name}.edit*"):
        match = re.fullmatch(re.escape(db_path.name) + r"\.edit(\d+)", before.name)
        if not match:
            continue
        lock = sqlite3.connect(str(before), timeout=0)
        try:
            lock.execute("BEGIN IMMEDIATE;")
        except sqlite3.OperationalError:
            lock.close()
            continue  # another window is playing that turn right now
        except sqlite3.DatabaseError:
            lock.close()
            logger.warning("Unreadable copy left by an interrupted edit: %s", before)
            continue
        with closing(sqlite3.connect(str(db_path))) as conn:
            written = conn.execute("SELECT COALESCE(MAX(turn_id), 0) FROM Event_Log;").fetchone()[0]
        lock.rollback()
        if written < int(match[1]):
            _sqlite_snapshot_copy(before, db_path)
            restored = True
            logger.warning("An interrupted change of turn %s was undone in %s.", match[1], db_path.name)
        lock.close()
        _remove_db_files(before)
    return restored


def prepare_save_for_play(universe_db: str | Path, save_id: str) -> str | None:
    """Resolve a save's database and resync its definition if the source changed.

    For a separate save linked to a folder universe: when the source hash
    differs from the recorded one, `refresh_definition` is applied **to the
    save db** (in-place: journal, runtime entities and game state intact) and
    the recorded hash is updated. A missing/broken source is not blocking:
    the save keeps its embedded definition (it is self-contained).

    Returns:
        The path of the database to hand to `Session`, or None for an unknown
        save.
    """
    db_path = resolve_save_db(universe_db, save_id)
    if db_path is None:
        return None
    from axiom.schema import migrate_schema
    try:
        recover_interrupted_edit(db_path)
    except Exception:
        logger.exception("Interrupted edit of %s not undone; opening save as-is", db_path)
    try:
        migrate_schema(db_path)
    except Exception:
        logger.exception("Schema migrate failed for %s; opening save as-is", db_path)
    try:
        refresh_save_definition(db_path)
    except Exception:
        logger.exception("Definition refresh failed for %s; opening save as-is", db_path)
    return db_path


def refresh_save_definition(save_db: str | Path) -> bool:
    """Resynchronise a separate save's definition from its universe source.

    No-op (False) for an embedded save, a save with no linked source, or one
    already up to date. A malformed source is ignored (the save stays
    playable as-is). Also gives a player character to a save that has none.
    """
    save_db = Path(save_db)
    from axiom.schema import migrate_schema
    try:
        migrate_schema(str(save_db))
    except Exception:
        from axiom.logger import logger
        logger.exception("Schema migrate failed for %s", save_db)

    if not is_separated_save_db(save_db):
        return False
    refreshed = _refresh_from_source(save_db)
    _ensure_player(save_db)
    from axiom.mod_data import apply_to_save
    apply_to_save(save_db)
    with closing(sqlite3.connect(str(save_db))) as conn:
        current = conn.execute("SELECT value FROM Save_Meta WHERE key = 'stats_format';").fetchone()
    # A save of an older version has snapshots that would disagree with its own journal.
    if refreshed or current is None or current[0] != _STATS_FORMAT:
        rebuild_after_definition_change(save_db)
        with closing(sqlite3.connect(str(save_db))) as conn, conn:
            conn.execute(
                "INSERT OR REPLACE INTO Save_Meta (key, value) VALUES ('stats_format', ?);",
                (_STATS_FORMAT,),
            )
    return refreshed


def rebuild_after_definition_change(save_db: str | Path) -> None:
    """The stats shown come from the definition plus the journal: after the definition
    changed, drop the snapshots (they hold the former base values) and replay."""
    with closing(sqlite3.connect(str(save_db))) as conn, conn:
        conn.execute("DELETE FROM Snapshots;")
        save_ids = [row[0] for row in conn.execute("SELECT save_id FROM Saves;")]
    from axiom.events import EventSourcer
    for save_id in save_ids:
        EventSourcer(str(save_db)).rebuild_state_cache(save_id)


def _ensure_player(save_db: Path) -> None:
    """Make sure the save has a player character, under the name the player chose.

    Without one, everything the turn changes for the player is refused (unknown
    entity). A universe may define it, with its starting stats and without a name.
    """
    with closing(sqlite3.connect(str(save_db))) as conn, conn:
        save = conn.execute("SELECT save_id, player_name FROM Saves LIMIT 1;").fetchone()
        if save is None:
            return
        save_id, name = save[0], (save[1] or "").strip() or "Player"
        player = conn.execute(
            "SELECT entity_id, name FROM Entities "
            "WHERE COALESCE(entity_role, entity_type) = 'player' AND is_active = 1 LIMIT 1;"
        ).fetchone()
        if player is None:
            conn.execute(
                "INSERT OR IGNORE INTO Entities (entity_id, name, entity_type, entity_role, description, "
                "is_active, origin) VALUES ('player', ?, 'player', 'player', '', 1, 'runtime');",
                (name,),
            )
            return
        if player[1] == player[0]:  # not named by the universe
            conn.execute("UPDATE Entities SET name = ? WHERE entity_id = ?;", (name, player[0]))
        # A player that the universe received after this game started
        new_stats = conn.execute(
            "SELECT 1 FROM Entity_Stats WHERE entity_id = ? AND NOT EXISTS "
            "(SELECT 1 FROM State_Cache WHERE save_id = ? AND entity_id = ? "
            " AND stat_key = Entity_Stats.stat_key) LIMIT 1;",
            (player[0], save_id, player[0]),
        ).fetchone()
        started = conn.execute("SELECT 1 FROM State_Cache WHERE save_id = ? LIMIT 1;", (save_id,)).fetchone()
    if new_stats and started:
        from axiom.events import EventSourcer
        EventSourcer(str(save_db)).rebuild_state_cache(save_id)


def _refresh_from_source(save_db: Path) -> bool:
    with closing(sqlite3.connect(str(save_db))) as conn:
        meta = dict(conn.execute("SELECT key, value FROM Save_Meta;").fetchall())
    src = meta.get("universe_source") or ""
    if not src or not (Path(src) / "universe.toml").exists():
        return False

    src_dir = Path(src)
    current = hash_directory(src_dir)
    if current == meta.get("definition_hash"):
        return False

    from axiom.compile import CompileError
    from axiom.dev import refresh_definition

    try:
        refresh_definition(src_dir, save_db)
    except CompileError:
        return False  # source momentanément cassée : on joue avec la définition embarquée

    with closing(sqlite3.connect(str(save_db))) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO Save_Meta (key, value) VALUES ('definition_hash', ?);",
            (current,),
        )
        conn.commit()
    return True


def record_save_modpack(save_db: str | Path, modpack: list[dict[str, str]] | None = None) -> None:
    """Record in the save the modpack it is played with (DOC §10.3: ids + versions + hash).

    ``modpack=None`` = the modpack loaded in this process. Nothing is recorded when no
    modpack is loaded (an engine used without mods).
    """
    if modpack is None:
        from axiom.kernel.loader import get_active_modpack
        modpack = get_active_modpack()
    if not modpack:
        return
    with closing(sqlite3.connect(str(save_db))) as conn, conn:
        conn.execute(_DDL_SAVE_META)
        conn.execute(
            "INSERT OR REPLACE INTO Save_Meta (key, value) VALUES ('active_modpack', ?);",
            (json.dumps(modpack),),
        )


def get_save_modpack(save_db: str | Path) -> list[dict[str, str]]:
    """The modpack recorded in a save container ([] when none was recorded)."""
    try:
        with closing(sqlite3.connect(str(save_db))) as conn:
            row = conn.execute("SELECT value FROM Save_Meta WHERE key = 'active_modpack';").fetchone()
    except sqlite3.OperationalError:
        return []  # no Save_Meta: a save embedded in a universe db (legacy)
    if not row or not row[0]:
        return []
    try:
        modpack = json.loads(row[0])
    except ValueError:
        logger.warning("Unreadable modpack record in %s; ignored.", save_db)
        return []
    return modpack if isinstance(modpack, list) else []


def _comes_with_axiom(mod_id: str) -> bool:
    from axiom.kernel.loader import get_mod_status, get_official_mods_dir
    status = get_mod_status(mod_id)
    return bool(status and status.path and status.path.resolve().parent == get_official_mods_dir())


def check_save_modpack_compatibility(
    save_db: str | Path,
    current_modpack: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Compare a save's recorded modpack with the loaded one (DOC §10.3, D15: warn, never block).

    Returns a dict:
      'compatible': bool (same modpack: nothing missing, added or changed),
      'missing_mods': ids recorded in the save but not loaded now,
      'version_mismatches': [{id, save_version, current_version}],
      'changed_mods': ids with the same version but a different content (hash),
      'extra_mods': ids loaded now but not recorded in the save.

    A save without record (older save, engine without mods) is compatible.
    """
    result: dict[str, Any] = {
        "compatible": True,
        "missing_mods": [],
        "version_mismatches": [],
        "changed_mods": [],
        "extra_mods": [],
    }
    save_modpack = get_save_modpack(save_db)
    if not save_modpack:
        return result
    if current_modpack is None:
        from axiom.kernel.loader import get_active_modpack
        current_modpack = get_active_modpack()

    curr = {m["id"]: m for m in current_modpack}
    saved = {m["id"]: m for m in save_modpack if isinstance(m, dict) and "id" in m}
    result["missing_mods"] = [mid for mid in saved if mid not in curr]
    result["extra_mods"] = [mid for mid in curr if mid not in saved]
    for mid, rec in saved.items():
        if mid not in curr or _comes_with_axiom(mid):  # these change with every version of Axiom AI
            continue
        if rec.get("version", "") != curr[mid].get("version", ""):
            result["version_mismatches"].append({
                "id": mid,
                "save_version": rec.get("version", ""),
                "current_version": curr[mid].get("version", ""),
            })
        elif rec.get("hash") and curr[mid].get("hash") and rec["hash"] != curr[mid]["hash"]:
            result["changed_mods"].append(mid)
    # DOC §10.3: warn on a missing, changed or ADDED mod.
    result["compatible"] = not (
        result["missing_mods"] or result["version_mismatches"]
        or result["changed_mods"] or result["extra_mods"]
    )
    return result


def describe_missing_recommended_mods(save_db: str | Path, save_id: str, registry: Any = None) -> str:
    """The mods the universe recommends (`[mods]` of universe.toml) that are not active, one
    per line. Advice for a game that starts (DOC §14, D-9): "" once a turn was played."""
    from axiom.kernel.loader import describe_missing_mods
    from axiom.schema import get_connection
    from axiom.universe_format import recommended_mods_from_meta

    with get_connection(str(save_db)) as conn:
        row = conn.execute("SELECT value FROM Universe_Meta WHERE key = 'recommended_mods';").fetchone()
        wanted = recommended_mods_from_meta(row[0] if row else None)
        if not wanted or conn.execute(
            "SELECT 1 FROM Event_Log WHERE save_id = ? AND turn_id > 0 LIMIT 1;", (save_id,)
        ).fetchone():
            return ""
    return describe_missing_mods(wanted, registry)


def describe_modpack_differences(compat: dict[str, Any]) -> str:
    """One line per difference of :func:`check_save_modpack_compatibility` (empty if none)."""
    from axiom.kernel.loader import describe_missing_mods
    missing = compat.get("missing_mods", [])
    told = describe_missing_mods({mid: "*" for mid in missing}).splitlines()  # not installed, turned off...
    lines = told or [f"- {mid}: not installed" for mid in missing]
    lines += [
        f"- {m['id']}: version {m['save_version']} in the save, {m['current_version']} now"
        for m in compat.get("version_mismatches", [])
    ]
    lines += [f"- {mid}: same version, modified content" for mid in compat.get("changed_mods", [])]
    lines += [f"- added: {mid}" for mid in compat.get("extra_mods", [])]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Export / import d'une save (.axiomsave) — §7.6 « les deux exportables »
# ---------------------------------------------------------------------------

def _shared_columns(conn: sqlite3.Connection, table: str, other_schema: str) -> list[str]:
    """Columns of ``table`` present in both ``main`` and ``other_schema`` (same order)."""
    main_cols = [r[1] for r in conn.execute(f"PRAGMA main.table_info({table});").fetchall()]
    other = {r[1] for r in conn.execute(f"PRAGMA {other_schema}.table_info({table});").fetchall()}
    return [c for c in main_cols if c in other]

_MANIFEST_NAME = "manifest.toml"
_ARCHIVE_DB_NAME = "save.db"
_ARCHIVE_ASSETS_PREFIX = "assets/"


def extract_save(universe_db: str | Path, save_id: str) -> Path:
    """Extract an **embedded** (legacy) save to its own separate file.

    Copies the universe's current definition + all this save's runtime rows.
    The original save stays intact in the universe `.db` (it is a copy, not a
    move).

    Returns:
        The path of the new `saves/<universe>/save_<id>.db` file.
    """
    universe_db = Path(universe_db)
    container = new_save_container(universe_db)
    try:
        conn = sqlite3.connect(str(container))
        try:
            conn.execute("ATTACH DATABASE ? AS universe;", (str(universe_db),))
            conn.execute("PRAGMA defer_foreign_keys=ON;")
            conn.execute("BEGIN;")
            # Lazily-created tables (Facts/Observations) may be absent from an older
            # source DB — copy only what the source actually has.
            source_tables = {
                r[0] for r in conn.execute(
                    "SELECT name FROM universe.sqlite_master WHERE type = 'table';"
                ).fetchall()
            }
            # Every per-save table of the registry (mods' tables included), read now.
            from axiom.storage_registry import get_runtime_tables
            lowered = {t.lower(): t for t in source_tables}
            for wanted in reversed(get_runtime_tables()):  # parents first (Saves)
                table = lowered.get(wanted.lower())
                if table is None:
                    continue
                columns = _shared_columns(conn, table, "universe")
                if "save_id" not in columns:
                    continue
                cols = ", ".join(columns)
                conn.execute(
                    f"INSERT INTO main.{table} ({cols}) "
                    f"SELECT {cols} FROM universe.{table} WHERE save_id = ?;",
                    (save_id,),
                )
            copied = conn.execute(
                "SELECT COUNT(*) FROM main.Saves WHERE save_id = ?;", (save_id,)
            ).fetchone()[0]
            if not copied:
                conn.rollback()
                raise SaveStoreError(f"Save not found in universe: {save_id}")
            conn.commit()
            conn.execute("DETACH DATABASE universe;")
        finally:
            conn.close()
        return finalize_save_container(container, save_id)
    except BaseException:
        _remove_db_files(container)
        raise


def _sqlite_snapshot_copy(src: str | Path, dst: str | Path) -> None:
    """Copy a SQLite database safely (including active WAL frames) via sqlite3.backup."""
    with closing(sqlite3.connect(str(src))) as s_conn, closing(sqlite3.connect(str(dst))) as d_conn:
        s_conn.backup(d_conn)


def pack_save(universe_db: str | Path, save_id: str, output_path: str | Path) -> Path:
    """Export a save to a `.axiomsave` archive (zip: self-contained save.db + manifest).

    A separate save is zipped as-is; an embedded (legacy) save is first
    extracted to a self-contained file (a copy — the original stays). The
    vector memory does not travel (empty on import).
    """
    import tempfile
    import zipfile

    universe_db = Path(universe_db)
    db_path = resolve_save_db(universe_db, save_id)
    if db_path is None:
        raise SaveStoreError(f"Save not found: {save_id}")

    cleanup: Path | None = None
    if not is_separated_save_db(db_path):
        cleanup = extract_save(universe_db, save_id)
        db_path = str(cleanup)

    snap_tmp: Path | None = None
    try:
        # Copie cohérente WAL-safe via sqlite3.backup (aucune perte si un lecteur tient le WAL).
        snap_tmp = Path(db_path).parent / f"save_tmp_{uuid.uuid4().hex}.db"
        _sqlite_snapshot_copy(db_path, snap_tmp)

        def _toml_str(value: str) -> str:
            # Chaîne TOML basique échappée (un nom d'univers peut porter " ou \).
            return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'

        manifest = (
            f'format = "axiomsave-1"\n'
            f"save_id = {_toml_str(save_id)}\n"
            f"universe_key = {_toml_str(universe_key(universe_db))}\n"
        )
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(str(output_path), "w", zipfile.ZIP_DEFLATED) as zf:
            zf.write(snap_tmp, _ARCHIVE_DB_NAME)
            zf.writestr(_MANIFEST_NAME, manifest)
            # Embed modpack manifest if present (K10)
            modpack = get_save_modpack(db_path)
            if modpack:
                zf.writestr("modpack.json", json.dumps(modpack, indent=2))
            # Illustrations de tour (TICKET-048). Entrées supplémentaires ignorées
            # par les anciens lecteurs : le format reste compatible dans les deux sens.
            assets = assets_dir_for_save(save_id)
            if assets.is_dir():
                for f in sorted(assets.glob("turn_*.png")):
                    zf.write(f, f"{_ARCHIVE_ASSETS_PREFIX}{f.name}")
    finally:
        if snap_tmp is not None:
            _remove_db_files(snap_tmp)
        if cleanup is not None:
            # L'extraction n'était qu'un intermédiaire d'export : on ne laisse pas
            # une copie séparée concurrente de la save embarquée d'origine.
            _remove_db_files(cleanup)
    return output_path


def unpack_save(
    archive_path: str | Path,
    universe_db: str | Path,
    force: bool = False,
) -> dict:
    """Import a `.axiomsave` archive into a universe's save store.

    By default, refuses an archive coming from another universe (different
    `universe_key`) — pass `force=True` to override. When the `save_id`
    already exists here, the imported save is **re-identified** (new uuid) so
    an existing game is never overwritten.

    Returns:
        A dict with keys save_id and db_path.
    """
    import tomllib
    import zipfile

    archive_path = Path(archive_path)
    universe_db = Path(universe_db)
    try:
        with zipfile.ZipFile(str(archive_path), "r") as zf:
            names = set(zf.namelist())
            if _ARCHIVE_DB_NAME not in names or _MANIFEST_NAME not in names:
                raise SaveStoreError("Invalid .axiomsave archive (missing save.db/manifest).")
            manifest = tomllib.loads(zf.read(_MANIFEST_NAME).decode("utf-8"))
            db_bytes = zf.read(_ARCHIVE_DB_NAME)
            # Modpack the save was played with (K10): restored in Save_Meta.
            modpack_json = (
                zf.read("modpack.json").decode("utf-8", errors="replace") if "modpack.json" in names else None
            )
            # Illustrations embarquées (TICKET-048) ; absentes des archives
            # antérieures, et seuls les noms `turn_<n>.png` plats sont acceptés.
            asset_bytes: dict[str, bytes] = {
                Path(n).name: zf.read(n)
                for n in names
                if n.startswith(_ARCHIVE_ASSETS_PREFIX)
                and "/" not in n[len(_ARCHIVE_ASSETS_PREFIX):]
                and Path(n).name.startswith("turn_")
                and n.endswith(".png")
            }
    except SaveStoreError:
        raise
    except Exception as exc:  # a damaged zip fails in many ways (zlib, encoding, compression...)
        raise SaveStoreError(f"Unreadable .axiomsave archive: {exc}") from exc

    src_key = str(manifest.get("universe_key", ""))
    dst_key = universe_key(universe_db)
    if src_key and src_key != dst_key and not force:
        raise SaveStoreError(
            f"This save comes from universe '{src_key}', not '{dst_key}'. "
            "Use force to import anyway."
        )

    import re
    save_id = str(manifest.get("save_id", "")).strip()
    if save_id and (
        not re.fullmatch(r"[A-Za-z0-9._-]+", save_id)
        or ".." in save_id
        or save_id in (".", "..")
    ):
        raise SaveStoreError(f"Unsafe save_id in archive manifest: {save_id!r}")

    out_dir = saves_dir_for(universe_db)
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp = out_dir / f"save_tmp_{uuid.uuid4().hex}.db"
    tmp.write_bytes(db_bytes)

    try:
        # Verify the SQLite archive contains a coherent save_id in Saves.
        conn_check = sqlite3.connect(str(tmp))
        try:
            db_save_rows = [
                str(r[0]) for r in conn_check.execute("SELECT save_id FROM Saves;").fetchall()
            ]
            # A damaged or partial file would be listed as a game and fail when played.
            if conn_check.execute("PRAGMA quick_check;").fetchone()[0] != "ok":
                raise SaveStoreError("Invalid save database in archive: it is damaged.")
            tables = {r[0] for r in conn_check.execute("SELECT name FROM sqlite_master WHERE type = 'table';")}
            missing = {"Universe_Meta", "Entities", "Entity_Stats", "Event_Log"} - tables
            if missing:
                raise SaveStoreError(f"Invalid save database in archive: missing {', '.join(sorted(missing))}.")
        except sqlite3.Error as exc:
            raise SaveStoreError(f"Invalid save database in archive: {exc}") from exc
        finally:
            conn_check.close()

        if not db_save_rows:
            raise SaveStoreError("Archive save.db contains no Saves rows.")
        db_source_id = db_save_rows[0]
        if save_id and save_id not in db_save_rows:
            raise SaveStoreError(
                f"Archive manifest save_id {save_id!r} does not match Saves table ({db_save_rows})."
            )

        existing_ids = {r["save_id"] for r in list_saves(universe_db)}
        if not save_id or save_id in existing_ids:
            new_id = str(uuid.uuid4())
            _reassign_save_id(tmp, save_id or db_source_id, new_id)
            save_id = new_id

        # Re-lie la save à l'univers de DESTINATION : l'archive porte les chemins
        # de la machine/univers de l'exportateur — sans cette réécriture, la save
        # importée ne se resynchroniserait jamais avec la source locale (§7.6) et
        # la canonisation la croirait orpheline (TICKET-036).
        src_root = universe_root_for(universe_db)
        meta = {
            "universe_key": dst_key,
            "universe_db": str(universe_db),
            "universe_source": str(src_root) if src_root else "",
            # Hash volontairement vide : la définition embarquée vient d'un autre
            # export — le premier prepare_save_for_play resynchronisera depuis la
            # source locale si elle existe.
            "definition_hash": "",
        }
        if modpack_json is not None:
            meta["active_modpack"] = modpack_json
        conn = sqlite3.connect(str(tmp))
        try:
            conn.execute(_DDL_SAVE_META)
            conn.executemany(
                "INSERT OR REPLACE INTO Save_Meta (key, value) VALUES (?, ?);",
                list(meta.items()),
            )
            conn.commit()
        finally:
            conn.close()

        resolved_out = out_dir.resolve()
        candidate_final = (out_dir / f"{_SAVE_FILE_PREFIX}{save_id}.db").resolve()
        if not candidate_final.is_relative_to(resolved_out):
            raise SaveStoreError(f"Unsafe target save path for save_id {save_id!r}")

        assets_dir: Path | None = None
        if asset_bytes:
            assets_root = paths.get_assets_dir().resolve()
            assets_dir = assets_dir_for_save(save_id).resolve()
            if not assets_dir.is_relative_to(assets_root):
                raise SaveStoreError(f"Unsafe assets directory for save_id {save_id!r}")
            for name in asset_bytes:
                if Path(name).name != name or name in (".", "..") or "\\" in name or "/" in name:
                    raise SaveStoreError(f"Unsafe asset filename in archive: {name!r}")
                target_asset = (assets_dir / name).resolve()
                if not target_asset.is_relative_to(assets_dir):
                    raise SaveStoreError(f"Unsafe asset path in archive: {name!r}")

        final_db = finalize_save_container(tmp, save_id)

        if asset_bytes and assets_dir is not None:
            try:
                assets_dir.mkdir(parents=True, exist_ok=True)
                for name, data in asset_bytes.items():
                    (assets_dir / name).resolve().write_bytes(data)
            except BaseException:
                unlink_with_retry(final_db, missing_ok=True)
                raise

        return {"save_id": save_id, "db_path": str(final_db)}
    except BaseException:
        tmp.unlink(missing_ok=True)
        for suffix in ("-wal", "-shm"):
            Path(f"{tmp}{suffix}").unlink(missing_ok=True)
        raise


def _reassign_save_id(db: Path, old_id: str, new_id: str) -> None:
    """Change le save_id dans toutes les tables runtime d'une save db."""
    conn = sqlite3.connect(str(db))
    try:
        conn.execute("PRAGMA defer_foreign_keys=ON;")
        conn.execute("BEGIN;")
        from axiom.storage_registry import get_runtime_tables
        existing = {
            r[0].lower() for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table';")
        }
        for table in get_runtime_tables(conn):
            if table.lower() not in existing:
                continue
            if old_id:
                conn.execute(
                    f"UPDATE {table} SET save_id = ? WHERE save_id = ?;",
                    (new_id, old_id),
                )
            else:
                conn.execute(f"UPDATE {table} SET save_id = ?;", (new_id,))
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Duplication (« save manuelle » : point de branche au présent)
# ---------------------------------------------------------------------------

def _purge_mod_kv_for_save(conn: sqlite3.Connection, save_id: str, *, keep_only: bool = False) -> None:
    """Delete Mod_KV rows for deleted save(s) (Mod_KV has no FK CASCADE on Saves)."""
    try:
        if keep_only:
            conn.execute("DELETE FROM Mod_KV WHERE save_id != ?;", (save_id,))
        else:
            conn.execute("DELETE FROM Mod_KV WHERE save_id = ?;", (save_id,))
    except sqlite3.OperationalError:
        pass  # Mod_KV table may not exist yet on older saves
    # Also purge any save-scoped mod runtime tables that do not declare ON DELETE CASCADE.
    try:
        from axiom.storage_registry import get_runtime_tables
        op = "!=" if keep_only else "="
        for table in get_runtime_tables(conn):
            if table.lower() in ("saves", "mod_kv", "mod_schema_versions", "save_meta"):
                continue
            try:
                conn.execute(f"DELETE FROM {table} WHERE save_id {op} ?;", (save_id,))
            except sqlite3.OperationalError:
                pass
    except Exception:
        pass


def fork_save_separated(
    db_path: str | Path,
    save_id: str,
    *,
    at_turn: int | None = None,
    at_minute: int | None = None,
    player_name: str | None = None,
    external: bool = True,
) -> dict:
    """Fork a separated save into its own ``save_<new_id>.db`` file ("one save = one file").

    Copies the source database to a temporary sibling container, performs the
    registry-driven fork inside that container (so the source DB is never mutated),
    removes the source save rows (including ``Mod_KV``) from the new file, and
    finalizes it as ``save_<new_id>.db``.

    For legacy embedded databases, delegates to ``fork_save`` in place.

    Returns:
        A dict with keys ``save_id`` and ``db_path``.
    """
    import shutil
    from axiom.saves import fork_save

    src_path = Path(db_path)
    if not is_separated_save_db(src_path):
        new_id = fork_save(
            str(src_path),
            save_id,
            at_turn=at_turn,
            at_minute=at_minute,
            player_name=player_name,
            external=external,
        )
        return {"save_id": new_id, "db_path": str(src_path)}

    # WAL-safe snapshot copy via sqlite3.backup (immune to concurrent WAL readers).
    tmp = src_path.parent / f"save_tmp_{uuid.uuid4().hex}.db"
    _sqlite_snapshot_copy(src_path, tmp)
    try:
        from axiom.saves import resolve_point
        resolved_turn = resolve_point(str(tmp), save_id, at_turn=at_turn, at_minute=at_minute)
        new_id = fork_save(
            str(tmp),
            save_id,
            at_turn=resolved_turn,
            player_name=player_name,
            external=False,
        )
        from axiom.storage_registry import forget_canon_after
        with closing(sqlite3.connect(str(tmp))) as conn:
            conn.execute("PRAGMA foreign_keys=ON;")
            forget_canon_after(conn, save_id, resolved_turn)
            conn.execute("DELETE FROM Saves WHERE save_id != ?;", (new_id,))
            _purge_mod_kv_for_save(conn, new_id, keep_only=True)
            conn.commit()
        final_db = finalize_save_container(tmp, new_id)
        record_save_modpack(final_db)
    except BaseException:
        _remove_db_files(tmp)
        raise
    if external:
        from axiom.storage_registry import execute_external_fork
        execute_external_fork(save_id, new_id, resolved_turn)
    return {"save_id": new_id, "db_path": str(final_db)}


def duplicate_save(
    universe_db: str | Path,
    save_id: str,
    player_name: str | None = None,
) -> dict:
    """Duplicate a game as-is (full journal preserved).

    Separate save: re-identified file copy (new uuid) — the "one save = one
    file" model is preserved, unlike a `fork_save` within the same file.
    Embedded (legacy) save: fork at the last turn in the same database, as
    before.

    Returns:
        A dict with keys save_id and db_path.
    """
    import shutil
    from datetime import datetime

    db_path = resolve_save_db(universe_db, save_id)
    if db_path is None:
        raise SaveStoreError(f"Save not found: {save_id}")

    if not is_separated_save_db(db_path):
        from axiom.saves import fork_save
        from axiom.storage_registry import find_storage_spec

        new_id = fork_save(db_path, save_id, player_name=player_name)
        copy_save_assets(save_id, new_id)
        return {"save_id": new_id, "db_path": db_path}

    out_dir = saves_dir_for(universe_db)
    tmp = out_dir / f"save_tmp_{uuid.uuid4().hex}.db"
    _sqlite_snapshot_copy(db_path, tmp)

    new_id = str(uuid.uuid4())
    try:
        _reassign_save_id(tmp, save_id, new_id)
        conn = sqlite3.connect(str(tmp))
        try:
            conn.execute("PRAGMA foreign_keys=ON;")
            # Si le fichier portait d'autres saves (forks CLI dans le même fichier),
            # la copie ne garde que la partie dupliquée.
            conn.execute("DELETE FROM Saves WHERE save_id != ?;", (new_id,))
            _purge_mod_kv_for_save(conn, new_id, keep_only=True)
            from datetime import timezone
            now_str = datetime.now(timezone.utc).isoformat()
            conn.execute(
                "UPDATE Saves SET player_name = COALESCE(?, player_name), last_updated = ?, created_at = ? "
                "WHERE save_id = ?;",
                (player_name, now_str, now_str, new_id),
            )
            conn.commit()
        finally:
            conn.close()
        final_db = finalize_save_container(tmp, new_id)
    except BaseException:
        _remove_db_files(tmp)
        raise
    cur_turn = 0
    try:
        with closing(sqlite3.connect(str(final_db))) as c:
            row = c.execute(
                "SELECT COALESCE(MAX(turn_id), 0) FROM Event_Log WHERE save_id = ?;",
                (new_id,),
            ).fetchone()
            if row and row[0] is not None:
                cur_turn = int(row[0])
    except Exception as exc:
        from axiom.logger import logger
        logger.warning("duplicate_save: failed to read max turn_id for %s: %s", new_id, exc)
    from axiom.storage_registry import execute_external_fork
    execute_external_fork(save_id, new_id, cur_turn)
    # Full duplication copies all turn illustrations even when Event_Log is empty or behind.
    copy_save_assets(save_id, new_id)
    return {"save_id": new_id, "db_path": str(final_db)}


# ---------------------------------------------------------------------------
# Suppression
# ---------------------------------------------------------------------------

def delete_save(universe_db: str | Path, save_id: str) -> bool:
    """Delete a game. A separate save whose database becomes empty is removed from disk.

    Returns:
        True when a save was deleted.
    """
    db_path = resolve_save_db(universe_db, save_id)
    if db_path is None:
        return False
    from axiom.epoch import get_session_epoch_manager
    get_session_epoch_manager(save_id).bump()
    with closing(sqlite3.connect(db_path)) as conn:
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.execute("DELETE FROM Saves WHERE save_id = ?;", (save_id,))
        _purge_mod_kv_for_save(conn, save_id, keep_only=False)
        conn.commit()
        remaining = conn.execute("SELECT COUNT(*) FROM Saves;").fetchone()[0]
    if remaining == 0 and is_separated_save_db(db_path):
        _remove_db_files(Path(db_path))
        for copy in Path(db_path).parent.glob(f"{Path(db_path).name}.edit*"):
            copy.unlink(missing_ok=True)
    delete_save_assets(save_id)
    _evict_rag_save(save_id)
    try:
        import shutil as _shutil
        from axiom import paths
        vec_dir = paths.get_vector_dir() / save_id
        if vec_dir.is_dir():
            _shutil.rmtree(vec_dir, ignore_errors=True)
    except Exception:
        pass
    return True


def _evict_rag_save(save_id: str) -> None:
    """Release any cached ChromaDB handles for ``save_id`` before deleting its folder."""
    try:
        from axiom.kernel.registry import get_active_registry
        reg = get_active_registry()
        rag = reg.get_service("rag") if reg is not None else None
        if rag is not None and hasattr(rag, "evict"):
            rag.evict(save_id)
    except Exception:
        pass


def delete_universe_saves(universe_db: str | Path) -> None:
    """Delete a universe's separate-saves folder (along with the universe),
    illustrations, vector stores, and active session epochs included.
    """
    import shutil
    from axiom.epoch import get_session_epoch_manager

    for row in list_saves(universe_db):
        sid = row.get("save_id")
        if sid:
            get_session_epoch_manager(sid).bump()
            delete_save_assets(sid)
            _evict_rag_save(sid)
            try:
                vec_dir = paths.get_vector_dir() / sid
                if vec_dir.is_dir():
                    shutil.rmtree(vec_dir, ignore_errors=True)
            except Exception:
                pass
    sep_dir = saves_dir_for(universe_db)
    if sep_dir.is_dir():
        shutil.rmtree(sep_dir)


def _remove_db_files(db: Path) -> None:
    for suffix in ("", "-wal", "-shm"):
        unlink_with_retry(Path(str(db) + suffix), missing_ok=True)
