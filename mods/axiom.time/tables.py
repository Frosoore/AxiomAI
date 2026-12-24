"""mods/axiom.time/tables.py

SQL tables of axiom.time: created or upgraded by the kernel on every database
(`create` in mod.toml), even while the mod is disabled. Every function is
idempotent and runs on the caller's transaction.
"""

from __future__ import annotations

import sqlite3

_DDL_TIMELINE = """
CREATE TABLE IF NOT EXISTS Timeline (
    event_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    save_id       TEXT NOT NULL,
    turn_id       INTEGER NOT NULL,
    in_game_time  INTEGER NOT NULL,
    description   TEXT NOT NULL,
    FOREIGN KEY (save_id) REFERENCES Saves(save_id) ON DELETE CASCADE
);
"""

_DDL_FIRED_SCHEDULED_EVENTS = """
CREATE TABLE IF NOT EXISTS Fired_Scheduled_Events (
    save_id  TEXT NOT NULL,
    event_id TEXT NOT NULL,
    fired_turn_id INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (save_id, event_id),
    FOREIGN KEY (save_id) REFERENCES Saves(save_id) ON DELETE CASCADE,
    FOREIGN KEY (event_id) REFERENCES Scheduled_Events(event_id) ON DELETE CASCADE
);
"""


def ensure_timeline_table(conn: sqlite3.Connection) -> None:
    conn.execute(_DDL_TIMELINE)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_timeline_save_turn ON Timeline(save_id, turn_id);")


def ensure_fired_events_table(conn: sqlite3.Connection) -> None:
    """Old tables had no fired_turn_id (TICKET-075): their events default to turn 0,
    so they stay fired across any rewind (their real turn is unknown)."""
    conn.execute(_DDL_FIRED_SCHEDULED_EVENTS)
    if "fired_turn_id" not in {row[1] for row in conn.execute("PRAGMA table_info(Fired_Scheduled_Events);")}:
        conn.execute(
            "ALTER TABLE Fired_Scheduled_Events ADD COLUMN fired_turn_id INTEGER NOT NULL DEFAULT 0;"
        )
