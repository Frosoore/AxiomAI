"""mods/core.stat_dynamics/tables.py

SQL tables of core.stat_dynamics: created or upgraded by the kernel on every database
(`create` in mod.toml), even while the mod is disabled. Every function is
idempotent and runs on the caller's transaction.
"""

from __future__ import annotations

import sqlite3

_DDL_ACTIVE_MODIFIERS = """
CREATE TABLE IF NOT EXISTS Active_Modifiers (
    modifier_id     TEXT PRIMARY KEY,
    save_id         TEXT NOT NULL,
    entity_id       TEXT NOT NULL,
    stat_key        TEXT NOT NULL,
    delta           REAL NOT NULL,
    minutes_remaining INTEGER NOT NULL CHECK(minutes_remaining >= 0),
    FOREIGN KEY (save_id) REFERENCES Saves(save_id) ON DELETE CASCADE,
    FOREIGN KEY (entity_id) REFERENCES Entities(entity_id) ON DELETE CASCADE
);
"""

# Per-turn capture of the Active_Modifiers table so rewind can restore temporary
# buffs/debuffs to their end-of-turn-N state (TICKET-074). Active_Modifiers decays
# in *minutes* and is hard-deleted on expiry, so it can't be replayed from the
# turn-keyed Event_Log; a snapshot is the only faithful source. A row is written
# only on turns where the save has active modifiers (the common case is none → no
# rows), so absence of a row for a turn means "no modifiers then".
_DDL_MODIFIER_SNAPSHOTS = """
CREATE TABLE IF NOT EXISTS Modifier_Snapshots (
    save_id    TEXT NOT NULL,
    turn_id    INTEGER NOT NULL,
    state_json TEXT NOT NULL,
    PRIMARY KEY (save_id, turn_id),
    FOREIGN KEY (save_id) REFERENCES Saves(save_id) ON DELETE CASCADE
);
"""


def ensure_active_modifiers_table(conn: sqlite3.Connection) -> None:
    """Old tables had no save_id (TICKET-024): their rows get '' and are ignored."""
    conn.execute(_DDL_ACTIVE_MODIFIERS)
    if "save_id" not in {row[1] for row in conn.execute("PRAGMA table_info(Active_Modifiers);")}:
        conn.execute("ALTER TABLE Active_Modifiers ADD COLUMN save_id TEXT NOT NULL DEFAULT '';")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_active_modifiers_save ON Active_Modifiers(save_id);")


def ensure_modifier_snapshots_table(conn: sqlite3.Connection) -> None:
    conn.execute(_DDL_MODIFIER_SNAPSHOTS)
