"""
database/modifier_processor.py

Active Modifiers management for Axiom AI.

Modifiers are temporary stat adjustments (buffs, debuffs, curses, blessings)
that automatically expire after a set amount of in-game time (minutes).
This module provides:

  - apply_modifiers: overlay active modifiers on top of a base stat snapshot
    for real-time display (read-only, no DB mutation).
  - tick_modifiers: decrement all modifier durations by elapsed minutes and
    purge expired ones from the database.
  - add_modifier: insert a new modifier row and return its ID.
  - snapshot_modifiers / rollback_modifiers: per-turn capture and rewind restore
    of the table (it decays in minutes and isn't event-sourced — TICKET-074).

Modifiers live in the Active_Modifiers table, which is keyed on
(modifier_id, entity_id, stat_key).  Every modifier carries a signed float
delta and a minutes_remaining countdown.  When minutes_remaining reaches 0
the modifier is considered expired and will be deleted on the next tick.
"""

import json
import sqlite3
import uuid

from axiom.schema import get_connection


class ModifierProcessor:
    """Manages temporary stat modifiers for entities in a universe database.

    Args:
        db_path: Filesystem path to an existing universe .db file created
                 by database.schema.create_universe_db().
    """

    def __init__(self, db_path: str) -> None:
        self._db_path = db_path

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def apply_modifiers(
        self,
        save_id: str,
        entity_id: str,
        base_stats: dict[str, str],
    ) -> dict[str, str]:
        """Overlay active modifiers on a base stat snapshot.

        Reads all active modifiers for the entity and adds their deltas to
        the corresponding numeric stats.  Non-numeric stats are left unchanged.
        This method is read-only: it does not write to the database.

        Args:
            save_id:    The active save (used to scope modifier lookup via
                        entity_id — modifiers are stored per entity, not per save,
                        but the entity must belong to this save's universe).
            entity_id:  The entity whose modifiers are applied.
            base_stats: The entity's current base stat snapshot from State_Cache
                        (stat_key -> string value).

        Returns:
            New dict with modifier deltas applied.  Keys not affected by any
            modifier are copied verbatim from base_stats.

        Raises:
            sqlite3.Error: On any database failure.
        """
        from axiom.events import resolve_stat_key

        modifiers = self._fetch_modifiers(save_id, entity_id)
        result: dict[str, str] = dict(base_stats)

        for mod in modifiers:
            stat_key: str = resolve_stat_key(str(mod["stat_key"]), result)
            delta: float = mod["delta"]
            current_raw = result.get(stat_key, "0")
            try:
                current = float(current_raw)
            except ValueError:
                # Non-numeric stat — skip this modifier
                continue
            new_val = current + delta
            from axiom.textfmt import fmt_num
            result[stat_key] = fmt_num(new_val)

        return result

    def tick_modifiers(self, save_id: str, elapsed_minutes: int = 1) -> list[str]:
        """Decrement minutes_remaining for all modifiers of this save's entities.

        For every active modifier associated with any entity in the database:
          1. Decrements minutes_remaining by elapsed_minutes.
          2. Deletes the modifier if minutes_remaining reaches 0 after decrement.

        The save_id parameter scopes the tick to entities relevant to the given
        save by joining through the State_Cache (entities that have cache entries
        for this save).  If no scoping information exists, all entity modifiers
        in Active_Modifiers are ticked.

        Args:
            save_id:         The save whose modifier timers are advanced.
            elapsed_minutes: Number of minutes that passed in-game.

        Returns:
            List of modifier_id strings that were deleted (expired) this tick.

        Raises:
            sqlite3.Error: On any database failure.
        """
        if elapsed_minutes <= 0:
            return []
        with get_connection(self._db_path) as conn:
            # Collect & delete modifiers that will expire this tick BEFORE decrementing,
            # otherwise subtracting elapsed_minutes > minutes_remaining violates
            # CHECK(minutes_remaining >= 0) in SQLite.
            expired_rows = conn.execute(
                """
                SELECT modifier_id FROM Active_Modifiers
                WHERE minutes_remaining <= ? AND save_id = ?;
                """,
                (elapsed_minutes, save_id),
            ).fetchall()
            expired_ids: list[str] = [row[0] for row in expired_rows]

            if expired_ids:
                placeholders = ",".join("?" * len(expired_ids))
                conn.execute(
                    f"DELETE FROM Active_Modifiers WHERE modifier_id IN ({placeholders});",
                    expired_ids,
                )

            # Decrement remaining active modifiers belonging to this save (TICKET-024).
            conn.execute(
                """
                UPDATE Active_Modifiers
                SET minutes_remaining = MAX(0, minutes_remaining - ?)
                WHERE save_id = ?;
                """,
                (elapsed_minutes, save_id),
            )

            conn.commit()

        return expired_ids

    def add_modifier(
        self,
        save_id: str,
        entity_id: str,
        stat_key: str,
        delta: float,
        minutes: int,
    ) -> str:
        """Insert a new modifier and return its generated modifier_id.

        Args:
            save_id:   The save this modifier is associated with.
            entity_id: The entity the modifier affects.
            stat_key:  The stat key the delta is applied to.
            delta:     Signed float adjustment (positive = buff, negative = debuff).
            minutes:   Number of in-game minutes the modifier lasts (must be >= 1).

        Returns:
            The newly generated modifier_id (UUID string).

        Raises:
            ValueError: If minutes < 1.
            sqlite3.Error: On any database failure.
        """
        if minutes < 1:
            raise ValueError(f"Modifier minutes must be >= 1, got {minutes}.")

        modifier_id = str(uuid.uuid4())
        with get_connection(self._db_path) as conn:
            conn.execute(
                """
                INSERT INTO Active_Modifiers
                    (modifier_id, save_id, entity_id, stat_key, delta, minutes_remaining)
                VALUES (?, ?, ?, ?, ?, ?);
                """,
                (modifier_id, save_id, entity_id, stat_key, delta, minutes),
            )
            conn.commit()

        return modifier_id

    def clear_modifiers(
        self,
        save_id: str,
        entity_id: str,
        stat_key: str | None = None,
    ) -> int:
        """Remove active modifiers for an entity, optionally limited to one stat.

        Matching on ``stat_key`` is case-insensitive so ``arousal`` clears
        ``Arousal``. Returns the number of rows deleted.
        """
        with get_connection(self._db_path) as conn:
            if stat_key:
                rows = conn.execute(
                    """
                    SELECT modifier_id, stat_key FROM Active_Modifiers
                    WHERE save_id = ? AND entity_id = ?;
                    """,
                    (save_id, entity_id),
                ).fetchall()
                want = stat_key.lower()
                ids = [r[0] for r in rows if str(r[1]).lower() == want]
                if not ids:
                    return 0
                placeholders = ",".join("?" * len(ids))
                conn.execute(
                    f"DELETE FROM Active_Modifiers WHERE modifier_id IN ({placeholders});",
                    ids,
                )
                conn.commit()
                return len(ids)
            cur = conn.execute(
                "DELETE FROM Active_Modifiers WHERE save_id = ? AND entity_id = ?;",
                (save_id, entity_id),
            )
            conn.commit()
            return int(cur.rowcount or 0)

    def snapshot_modifiers(self, save_id: str, turn_id: int) -> None:
        """Capture this save's post-tick Active_Modifiers state for the turn.

        Stores the buffs/debuffs (and their remaining minutes) so a later rewind
        to this turn can restore them (TICKET-074). Active_Modifiers decays in
        minutes and is hard-deleted on expiry, so it cannot be replayed from the
        turn-keyed Event_Log — this snapshot is the faithful source.

        No-op when the save has no active modifiers (the common case): the absence
        of a row for a turn is what rewind reads as "no modifiers then", so we
        never write empty rows. Call this once per turn, *after* tick_modifiers.

        Args:
            save_id: The save whose modifier state is captured.
            turn_id: The turn this state belongs to (end-of-turn, post-tick).

        Raises:
            sqlite3.Error: On any database failure.
        """
        from mods.core.stat_dynamics.tables import ensure_modifier_snapshots_table

        with get_connection(self._db_path) as conn:
            rows = conn.execute(
                """
                SELECT modifier_id, entity_id, stat_key, delta, minutes_remaining
                FROM Active_Modifiers
                WHERE save_id = ?;
                """,
                (save_id,),
            ).fetchall()
            if not rows:
                return
            state = [
                {
                    "modifier_id": row[0],
                    "entity_id": row[1],
                    "stat_key": row[2],
                    "delta": row[3],
                    "minutes_remaining": row[4],
                }
                for row in rows
            ]
            ensure_modifier_snapshots_table(conn)
            conn.execute(
                "INSERT OR REPLACE INTO Modifier_Snapshots (save_id, turn_id, state_json) "
                "VALUES (?, ?, ?);",
                (save_id, turn_id, json.dumps(state)),
            )
            conn.commit()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _fetch_modifiers(self, save_id: str, entity_id: str) -> list[dict[str, object]]:
        """Fetch all active modifiers for an entity in a given save.

        Args:
            save_id:   The save whose modifiers are retrieved (TICKET-024).
            entity_id: The entity whose modifiers are retrieved.

        Returns:
            List of dicts with keys: modifier_id, entity_id, stat_key, delta,
            minutes_remaining.
        """
        with get_connection(self._db_path) as conn:
            rows = conn.execute(
                """
                SELECT modifier_id, entity_id, stat_key, delta, minutes_remaining
                FROM Active_Modifiers
                WHERE save_id = ? AND entity_id = ?;
                """,
                (save_id, entity_id),
            ).fetchall()
        return [
            {
                "modifier_id": row[0],
                "entity_id": row[1],
                "stat_key": row[2],
                "delta": row[3],
                "minutes_remaining": row[4],
            }
            for row in rows
        ]


def rollback_modifiers(
    conn: "sqlite3.Connection", save_id: str, target_turn_id: int
) -> None:
    """Restore a save's Active_Modifiers to its end-of-turn-N state on rewind.

    Operates on the caller's open connection/transaction (like
    ``observations.rollback_observations``) so modifiers roll back atomically with
    events, facts and beliefs. Two steps (TICKET-074):

      1. Drop Modifier_Snapshots rows for turns after the target (future state).
      2. Replace the current Active_Modifiers for this save with the snapshot
         captured at the target turn. If no snapshot exists for that turn — i.e.
         the save had no active modifiers then (no row was written) — the save is
         left with no modifiers, which is the correct empty state.

    Note: a save loaded with modifiers but rewound to turn 0 (before any turn was
    played/snapshotted) is cleared, consistent with rewind-to-0 wiping the cache.
    """
    from mods.core.stat_dynamics.tables import ensure_modifier_snapshots_table

    ensure_modifier_snapshots_table(conn)
    conn.execute(
        "DELETE FROM Modifier_Snapshots WHERE save_id = ? AND turn_id > ?;",
        (save_id, target_turn_id),
    )
    row = conn.execute(
        "SELECT state_json FROM Modifier_Snapshots WHERE save_id = ? AND turn_id = ?;",
        (save_id, target_turn_id),
    ).fetchone()

    # Clear the live table, then re-materialise the target turn's captured state.
    conn.execute("DELETE FROM Active_Modifiers WHERE save_id = ?;", (save_id,))
    if row and row[0]:
        for mod in json.loads(row[0]):
            conn.execute(
                """
                INSERT INTO Active_Modifiers
                    (modifier_id, save_id, entity_id, stat_key, delta, minutes_remaining)
                VALUES (?, ?, ?, ?, ?, ?);
                """,
                (
                    mod["modifier_id"],
                    save_id,
                    mod["entity_id"],
                    mod["stat_key"],
                    mod["delta"],
                    mod["minutes_remaining"],
                ),
            )


def modifiers_at(
    conn: "sqlite3.Connection", save_id: str, turn_id: int
) -> list[dict[str, object]]:
    """Read-only reconstruction of Active_Modifiers as of end-of-turn ``turn_id``.

    Same snapshot lookup as :func:`rollback_modifiers` (TICKET-095: used by
    ``axiom.saves.materialize_state`` so a past point shows the buffs/debuffs
    active *then* rather than the save's current ones) but never mutates the
    database: no DELETE, no rewrite of ``Active_Modifiers``. Looks up the
    ``Modifier_Snapshots`` row for the exact ``turn_id`` — a row is written
    every turn the save has active modifiers (see the table's DDL comment in
    ``axiom.schema``), so absence of a row for that turn means "no modifiers
    then", exactly as ``rollback_modifiers`` interprets it.
    """
    from mods.core.stat_dynamics.tables import ensure_modifier_snapshots_table

    ensure_modifier_snapshots_table(conn)
    row = conn.execute(
        "SELECT state_json FROM Modifier_Snapshots WHERE save_id = ? AND turn_id = ?;",
        (save_id, turn_id),
    ).fetchone()
    if not row or not row[0]:
        return []
    return [
        {
            "entity_id": mod["entity_id"],
            "stat_key": mod["stat_key"],
            "delta": mod["delta"],
            "minutes_remaining": mod["minutes_remaining"],
        }
        for mod in json.loads(row[0])
    ]
