"""
database/event_sourcing.py

Core Event Sourcing implementation for Axiom AI.

Every state change in the game is recorded as an immutable event in
Event_Log.  The State_Cache is a performance materialisation derived by
replaying those events.  This module is the authoritative bridge between
the two.

Supported event_type values (non-exhaustive; the engine is extensible):
    - 'entity_create'  payload: {"entity_id": str, "entity_type": str, "name": str}
    - 'stat_change'    payload: {"entity_id": str, "stat_key": str, "delta": float}
                                OR {"entity_id": str, "stat_key": str, "value": str}
    - 'stat_set'       payload: {"entity_id": str, "stat_key": str, "value": str}
    - 'dialogue'       payload: {"speaker": str, "text": str}   (no cache mutation)
    - 'combat_roll'    payload: {"entity_id": str, ...}         (no cache mutation)
"""

import json
import sqlite3
from typing import Any

from axiom.schema import get_connection


def resolve_stat_key(
    raw: str,
    existing_keys: Any = None,
    aliases: dict[str, str] | None = None,
) -> str:
    """Map an incoming stat name/id onto the key already stored on the entity.

    Authored stats often use the display name (``Arousal``) while
    ``Stat_Definitions.stat_id`` is lowercase (``arousal``). Replay, the
    save editor, and the LLM must write the existing key so ``State_Cache``
    and ``Entity_Stats`` stay a single row.
    """
    if not raw:
        return raw
    keys = list(existing_keys or [])
    if raw in keys:
        return raw
    lower = str(raw).lower()
    for key in keys:
        if str(key).lower() == lower:
            return str(key)
    if aliases:
        canon = aliases.get(lower)
        if canon:
            for key in keys:
                if str(key).lower() == str(canon).lower():
                    return str(key)
            return canon
    return raw


def stat_key_aliases_from_definitions(conn: sqlite3.Connection) -> dict[str, str]:
    """Prefer the authored display name as the canonical key for a definition."""
    aliases: dict[str, str] = {}
    try:
        for row in conn.execute("SELECT stat_id, name FROM Stat_Definitions;"):
            sid = str(row[0] or "").strip()
            name = str(row[1] or "").strip()
            canon = name or sid
            if sid:
                aliases[sid.lower()] = canon
            if name:
                aliases[name.lower()] = canon
    except sqlite3.Error:
        return {}
    return aliases


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    """Convert a sqlite3.Row into a plain dict."""
    return dict(zip(row.keys(), tuple(row)))


# ---------------------------------------------------------------------------
# EventSourcer
# ---------------------------------------------------------------------------

class EventSourcer:
    """Manages event appending, querying, and State_Cache reconstruction
    for a single Axiom AI universe database.

    Args:
        db_path: Filesystem path to an existing universe .db file created
                 by database.schema.create_universe_db().
    """

    def __init__(self, db_path: str) -> None:
        self._db_path = db_path

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def append_event(
        self,
        save_id: str,
        turn_id: int,
        event_type: str,
        target_entity: str,
        payload: dict[str, Any],
    ) -> int:
        """Insert a new event into Event_Log and return its auto-generated event_id.
        """
        payload_json = json.dumps(payload)
        with get_connection(self._db_path) as conn:
            cursor = conn.execute(
                """
                INSERT INTO Event_Log (save_id, turn_id, event_type, target_entity, payload)
                VALUES (?, ?, ?, ?, ?);
                """,
                (save_id, turn_id, event_type, target_entity, payload_json),
            )
            event_id = cursor.lastrowid
            conn.commit()

        return event_id  # type: ignore[return-value]

    def update_event_payload(
        self,
        save_id: str,
        turn_id: int,
        event_type: str,
        new_payload: dict[str, Any],
    ) -> bool:
        """Update the payload of an event identified by save_id, turn_id, and event_type.

        A narration changed this way is announced to the mods (`axiom.edits`)."""
        payload_json = json.dumps(new_payload)
        with get_connection(self._db_path) as conn:
            cursor = conn.execute(
                """
                UPDATE Event_Log
                SET payload = ?
                WHERE save_id = ? AND turn_id = ? AND event_type = ?;
                """,
                (payload_json, save_id, turn_id, event_type),
            )
            updated = cursor.rowcount > 0
            conn.commit()
        if updated and event_type == "narrative_text":
            from axiom.edits import notify_narrative_edited
            notify_narrative_edited(self._db_path, save_id, turn_id, new_payload)
        return updated

    def append_events_batch(

        self,
        events: list[tuple[str, int, str, str, dict[str, Any]]],
    ) -> None:
        """Insert multiple events in a single transaction.

        Args:
            events: List of (save_id, turn_id, event_type, target_entity, payload) tuples.
        """
        if not events:
            return
        rows = [(s, t, e, tg, json.dumps(p)) for s, t, e, tg, p in events]
        with get_connection(self._db_path) as conn:
            conn.executemany(
                "INSERT INTO Event_Log (save_id, turn_id, event_type, target_entity, payload) "
                "VALUES (?, ?, ?, ?, ?);",
                rows,
            )
            conn.commit()

    def get_events(
        self,
        save_id: str,
        start_turn_id: int = 0,
        up_to_turn_id: int | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch events for a save, ordered chronologically.

        Args:
            save_id:        The save whose events are requested.
            start_turn_id:  Only events with turn_id > this value are returned.
            up_to_turn_id:  If provided, only events with turn_id <= this value
                            are returned.  None means all future events.
        """
        with get_connection(self._db_path) as conn:
            query = "SELECT * FROM Event_Log WHERE save_id = ? AND turn_id > ?"
            params: list[Any] = [save_id, start_turn_id]

            if up_to_turn_id is not None:
                query += " AND turn_id <= ?"
                params.append(up_to_turn_id)

            query += " ORDER BY event_id ASC;"
            rows = conn.execute(query, params).fetchall()

        events: list[dict[str, Any]] = []
        for row in rows:
            event = _row_to_dict(row)
            event["payload"] = json.loads(event["payload"])
            events.append(event)
        return events

    def rebuild_state_cache(
        self,
        save_id: str,
        up_to_turn_id: int | None = None,
        force_full: bool = False,
    ) -> None:
        """Flush and rebuild State_Cache for a save by replaying Event_Log.

        Args:
            save_id:        The save whose cache is being rebuilt.
            up_to_turn_id:  If provided, only events up to this turn are
                            replayed.  None means the full history.
            force_full:     If True, ignores all snapshots and replays the
                            entire history from turn 0.  Use this to fix
                            cache corruption.

        Optimized to start from the nearest previous snapshot if one exists,
        unless force_full=True.
        """
        target_turn = up_to_turn_id if up_to_turn_id is not None else 9999999

        # 0. Seed from authored Entity_Stats so the cache is never "only the
        # stats the LLM happened to mention". Snapshots / events overlay this.
        from axiom.db_helpers import load_definition_stats
        cache: dict[str, dict[str, str]] = {
            eid: dict(stats) for eid, stats in load_definition_stats(self._db_path).items()
        }
        start_turn = -1 # Start from turn 0 if no snapshot
        
        with get_connection(self._db_path) as conn:
            aliases = stat_key_aliases_from_definitions(conn)

        if not force_full:
            with get_connection(self._db_path) as conn:
                row = conn.execute(
                    """
                    SELECT turn_id, state_json FROM Snapshots
                    WHERE save_id = ? AND turn_id <= ?
                    ORDER BY turn_id DESC LIMIT 1;
                    """,
                    (save_id, target_turn),
                ).fetchone()
                
                if row:
                    start_turn = row["turn_id"]
                    snap = json.loads(row["state_json"]) or {}
                    for eid, stats in snap.items():
                        ent_cache = cache.setdefault(eid, {})
                        for raw_k, raw_v in (stats or {}).items():
                            canon_k = resolve_stat_key(str(raw_k), ent_cache, aliases)
                            ent_cache[canon_k] = str(raw_v)

        # 2. Replay events from after the snapshot (or turn 0 if force_full)
        events = self.get_events(save_id, start_turn_id=start_turn, up_to_turn_id=up_to_turn_id)
        for event in events:
            cache = self._apply_event(event, cache, aliases=aliases)

        # 3. Atomic bulk update of State_Cache
        with get_connection(self._db_path) as conn:
            conn.execute("DELETE FROM State_Cache WHERE save_id = ?;", (save_id,))
            
            insert_data = []
            for entity_id, stats in cache.items():
                for stat_key, stat_value in stats.items():
                    insert_data.append((save_id, entity_id, stat_key, stat_value))
            
            if insert_data:
                conn.executemany(
                    """
                    INSERT INTO State_Cache (save_id, entity_id, stat_key, stat_value)
                    VALUES (?, ?, ?, ?);
                    """,
                    insert_data,
                )
            conn.commit()

    def update_state_cache(
        self,
        save_id: str,
        events: list[tuple[str, int, str, str, dict[str, Any]]],
    ) -> None:
        """Incrementally apply a just-appended batch of events to State_Cache.

        State_Cache is a materialised view of the base stats derived from
        Event_Log.  rebuild_state_cache() replays the entire history (or from
        the nearest snapshot); this method instead applies *only* the given
        batch on top of the affected entities' current cached values, keeping
        the cache fresh after each turn without an O(history) replay.

        This is what keeps DB reads (the sidebar's load_full_game_state /
        load_stats tasks, which read State_Cache) in sync with the changes a
        turn just produced — see TICKET-002.

        Args:
            save_id: The save whose cache is being updated.
            events:  List of (save_id, turn_id, event_type, target_entity,
                     payload) tuples, in the same shape as
                     append_events_batch().  Only entity_create / stat_change /
                     stat_set events mutate the cache; all others are ignored.
        """
        # Normalise to the dict shape _apply_event expects, keeping only the
        # cache-relevant events.
        relevant = [
            {"event_type": etype, "target_entity": target, "payload": payload}
            for (_sid, _tid, etype, target, payload) in events
            if etype in ("entity_create", "stat_change", "stat_set", "chronicler_update", "manual_edit")
        ]
        if not relevant:
            return

        entity_ids = {
            e["payload"].get("entity_id", e["target_entity"]) for e in relevant
        }
        entity_ids.discard("")
        if not entity_ids:
            return

        # Seed an in-memory cache with the affected entities' current base
        # stats, then replay the batch on top (handles intra-batch chained
        # deltas, e.g. rule-engine cascades touching the same stat twice).
        cache: dict[str, dict[str, str]] = {}
        lower_ids = {str(eid).lower() for eid in entity_ids}
        placeholders = ",".join("?" * len(lower_ids))
        aliases: dict[str, str] = {}
        with get_connection(self._db_path) as conn:
            aliases = stat_key_aliases_from_definitions(conn)
            rows = conn.execute(
                f"SELECT entity_id, stat_key, stat_value FROM State_Cache "
                f"WHERE save_id = ? AND LOWER(entity_id) IN ({placeholders});",
                (save_id, *lower_ids),
            ).fetchall()
            for r in rows:
                cache.setdefault(r[0], {})[r[1]] = r[2]

            lower_to_eid: dict[str, str] = {k.lower(): k for k in cache}
            try:
                try:
                    base_rows = conn.execute(
                        f"SELECT es.entity_id, es.stat_key, es.stat_value "
                        f"FROM Entity_Stats es "
                        f"JOIN Entities e ON e.entity_id = es.entity_id "
                        f"WHERE e.is_active = 1 AND LOWER(es.entity_id) IN ({placeholders});",
                        (*lower_ids,),
                    ).fetchall()
                except sqlite3.OperationalError:
                    base_rows = conn.execute(
                        f"SELECT entity_id, stat_key, stat_value FROM Entity_Stats "
                        f"WHERE LOWER(entity_id) IN ({placeholders});",
                        (*lower_ids,),
                    ).fetchall()
                for r in base_rows:
                    eid_raw, sk, sv = r[0], r[1], r[2]
                    eid = lower_to_eid.setdefault(str(eid_raw).lower(), eid_raw)
                    ent_stats = cache.setdefault(eid, {})
                    canon_key = resolve_stat_key(sk, ent_stats.keys())
                    if canon_key not in ent_stats:
                        ent_stats[canon_key] = str(sv)
            except sqlite3.OperationalError:
                pass

        for event in relevant:
            cache = self._apply_event(event, cache, aliases=aliases)

        upsert_data = [
            (save_id, eid, sk, sv)
            for eid, stats in cache.items()
            for sk, sv in stats.items()
        ]
        if not upsert_data:
            return

        with get_connection(self._db_path) as conn:
            conn.executemany(
                """
                INSERT INTO State_Cache (save_id, entity_id, stat_key, stat_value)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(save_id, entity_id, stat_key)
                DO UPDATE SET stat_value = excluded.stat_value;
                """,
                upsert_data,
            )
            conn.commit()

    def validate_integrity(self, save_id: str) -> tuple[bool, dict[str, Any]]:
        """Verify that the current State_Cache matches a fresh replay of history.

        This is a diagnostic tool to detect corruption in the materialised cache.
        It does NOT use snapshots.

        Returns:
            A (passed, mismatches) tuple — mismatches maps entity_id to a
            dict of stat_key to (cached_val, actual_val) pairs.
        """
        # 1. Get current cache from DB
        with get_connection(self._db_path) as conn:
            rows = conn.execute(
                "SELECT entity_id, stat_key, stat_value FROM State_Cache WHERE save_id = ?;",
                (save_id,),
            ).fetchall()
        db_cache: dict[str, dict[str, str]] = {}
        for r in rows:
            db_cache.setdefault(r["entity_id"], {})[r["stat_key"]] = r["stat_value"]

        # 2. Freshly replay all events (including turn 0 genesis) on top of universe base stats
        events = self.get_events(save_id, start_turn_id=-1)
        replayed_cache: dict[str, dict[str, str]] = {}
        aliases: dict[str, str] = {}
        with get_connection(self._db_path) as conn:
            aliases = stat_key_aliases_from_definitions(conn)
            try:
                rows_es = conn.execute(
                    "SELECT es.entity_id, es.stat_key, es.stat_value "
                    "FROM Entity_Stats es "
                    "JOIN Entities e ON e.entity_id = es.entity_id "
                    "WHERE e.is_active = 1;"
                ).fetchall()
            except sqlite3.OperationalError:
                try:
                    rows_es = conn.execute(
                        "SELECT entity_id, stat_key, stat_value FROM Entity_Stats;"
                    ).fetchall()
                except sqlite3.OperationalError:
                    rows_es = []
            for r in rows_es:
                replayed_cache.setdefault(r[0], {})[r[1]] = str(r[2])
        for event in events:
            replayed_cache = self._apply_event(event, replayed_cache, aliases=aliases)

        # 3. Compare
        mismatches: dict[str, Any] = {}
        all_entity_ids = set(db_cache.keys()) | set(replayed_cache.keys())

        for eid in all_entity_ids:
            db_stats = db_cache.get(eid, {})
            re_stats = replayed_cache.get(eid, {})
            
            all_stat_keys = set(db_stats.keys()) | set(re_stats.keys())
            for sk in all_stat_keys:
                dv = db_stats.get(sk)
                rv = re_stats.get(sk)
                if dv != rv:
                    mismatches.setdefault(eid, {})[sk] = (dv, rv)

        return (len(mismatches) == 0, mismatches)

    def state_at(
        self,
        save_id: str,
        up_to_turn_id: int | None = None,
    ) -> dict[str, dict[str, str]]:
        """Compute the materialised state by replaying events, without touching the DB.

        Pure read: seeds from authored Entity_Stats, replays Event_Log (optionally
        up to a turn) with canonical stat aliases, and returns the resulting
        `entity_id -> {stat_key: stat_value}` map. Used by snapshotting and by
        the save editor (`axiom.saves`) to materialise state at any point.
        """
        from axiom.db_helpers import load_definition_stats

        # start_turn_id=-1 : rejoue depuis le tout début, **tour 0 inclus** (le
        # défaut start_turn_id=0 de get_events exclut le tour 0, réservé aux events
        # « genesis » d'une save importée — cf. axiom.saves).
        cache: dict[str, dict[str, str]] = {
            eid: dict(stats) for eid, stats in load_definition_stats(self._db_path).items()
        }
        with get_connection(self._db_path) as conn:
            stat_aliases = stat_key_aliases_from_definitions(conn)
        for event in self.get_events(save_id, start_turn_id=-1, up_to_turn_id=up_to_turn_id):
            cache = self._apply_event(event, cache, aliases=stat_aliases)
        return cache

    def take_snapshot(self, save_id: str, turn_id: int) -> None:
        """Capture the current materialised state and store it in Snapshots.

        This is an expensive operation (JSON-serialising the full state) and
        should be called sparingly.
        """
        state_json = json.dumps(self.state_at(save_id, up_to_turn_id=turn_id))
        
        with get_connection(self._db_path) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO Snapshots (save_id, turn_id, state_json) VALUES (?, ?, ?);",
                (save_id, turn_id, state_json),
            )
            conn.commit()

    def get_current_stats(
        self,
        save_id: str,
        entity_id: str,
    ) -> dict[str, str]:
        """Read the current materialised stats for one entity from State_Cache.

        Args:
            save_id:   The active save identifier.
            entity_id: The entity whose stats are requested.

        Returns:
            Dict mapping stat_key -> stat_value strings.  Empty dict if the
            entity has no cached stats or does not exist.

        Raises:
            sqlite3.Error: On any database failure.
        """
        with get_connection(self._db_path) as conn:
            rows = conn.execute(
                """
                SELECT stat_key, stat_value FROM State_Cache
                WHERE save_id = ? AND entity_id = ?;
                """,
                (save_id, entity_id),
            ).fetchall()
        return {row[0]: row[1] for row in rows}

    def read_all_stats(self, save_id: str) -> dict[str, dict[str, str]]:
        """Materialised stats of every entity, read from State_Cache.

        An empty cache (freshly seeded save) is first rebuilt from the Event_Log."""
        def _read() -> dict[str, dict[str, str]]:
            with get_connection(self._db_path) as conn:
                rows = conn.execute(
                    "SELECT entity_id, stat_key, stat_value FROM State_Cache WHERE save_id = ?;",
                    (save_id,),
                ).fetchall()
            out: dict[str, dict[str, str]] = {}
            for entity_id, key, value in rows:
                out.setdefault(entity_id, {})[key] = value
            return out

        stats = _read()
        if not stats:
            self.rebuild_state_cache(save_id)
            stats = _read()
        return stats

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _apply_event(
        event: dict[str, Any],
        cache: dict[str, dict[str, str]],
        aliases: dict[str, str] | None = None,
    ) -> dict[str, dict[str, str]]:
        """Apply a single event to an in-memory stats cache and return the result.

        This is a pure function: it does not mutate the database.  A new
        copy of the cache is returned when modifications are made.

        Handled event types:
            entity_create     — registers the entity in the cache with no stats.
            stat_change       — adjusts a numeric stat by delta, or sets a string
                                value when a 'value' key is present instead of 'delta'.
            stat_set          — unconditionally sets a stat to a string value.
            chronicler_update — world-simulation stat change (TICKET-006) : même payload
                                (delta|value) ; matérialisé comme un stat_change/stat_set tout
                                en conservant sa provenance « chronicler » dans le journal.
            manual_edit       — correction manuelle (humain/LLM via l'éditeur de saves) : même
                                payload (delta|value), provenance « édition » conservée.

        All other event types (e.g. 'dialogue', 'combat_roll') are ignored
        because they carry no cache-relevant state.

        Args:
            event: A single event dict (as returned by get_events).
            cache: The current in-memory stats dict (entity_id -> stats).

        Returns:
            Updated cache dict (may be the same object if no mutation needed).
        """
        event_type: str = event["event_type"]
        payload: dict[str, Any] = event["payload"]

        if event_type == "entity_create":
            entity_id: str = payload["entity_id"]
            if entity_id not in cache:
                cache[entity_id] = {}

        elif event_type in ("stat_change", "stat_set", "chronicler_update", "manual_edit"):
            entity_id = payload.get("entity_id", event.get("target_entity", ""))
            stat_key: str = payload["stat_key"]

            if entity_id not in cache:
                # Case-insensitive entity alias (e.g. Ysolde Brask → ysolde_brask).
                for eid in cache:
                    if eid.lower() == str(entity_id).lower():
                        entity_id = eid
                        break
                else:
                    cache[entity_id] = {}

            stat_key = resolve_stat_key(stat_key, cache.get(entity_id, {}), aliases=aliases)

            if event_type == "stat_set" or "value" in payload:
                # Unconditional string assignment
                cache[entity_id][stat_key] = str(payload["value"])
            else:
                # Numeric delta
                delta: float = float(payload["delta"])
                current_raw = cache[entity_id].get(stat_key, "0")
                try:
                    current = float(current_raw)
                except ValueError:
                    current = 0.0
                new_val = current + delta
                # Preserve integer display when the result is whole
                if new_val == int(new_val):
                    cache[entity_id][stat_key] = str(int(new_val))
                else:
                    cache[entity_id][stat_key] = str(new_val)

        # All other event types (dialogue, combat_roll, …) produce no cache change
        return cache
