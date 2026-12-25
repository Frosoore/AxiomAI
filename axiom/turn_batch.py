"""
axiom/turn_batch.py

Transactional turn write batch for Axiom AI.
Stages all turn mutations in memory (events, session lore, the mods' own
writes via ``stage_op``, mods' key-values) and commits them atomically to
SQLite at the very end of the turn, followed by the end-of-turn snapshots of
every declared storage.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
import json
import sqlite3
from typing import Any
import uuid

from axiom.logger import logger

_LISTS = ("events", "stat_changes", "lore_entries", "staged_ops", "post_commit_callbacks", "kv_writes")
_STAT_EVENTS = ("entity_create", "stat_change", "stat_set", "chronicler_update", "manual_edit")
#: The game itself reads these back as objects.
_OBJECT_EVENTS = (*_STAT_EVENTS, "narrative_text", "user_input", "hero_intent", "rule_trigger")
#: SQLite errors of the computer or of the file (busy, full, damaged...): no mod is to blame.
NOT_A_MOD = {5, 6, 7, 8, 10, 11, 13, 14, 23, 26}


@dataclass
class TurnWriteBatch:
    """In-memory staging buffer for all mutations produced during a turn.

    Guarantees all-or-nothing execution: if any error or cancellation occurs
    before or during execution, the database remains in its pre-turn state.
    """

    events: list[Any] = field(default_factory=list)
    stat_changes: list[dict[str, Any]] = field(default_factory=list)
    lore_entries: list[Any] = field(default_factory=list)
    # Writes of mods into their own tables: fn(conn, save_id, turn_id), run in order
    # inside the turn's transaction (all-or-nothing with the rest of the turn).
    staged_ops: list[Callable[[sqlite3.Connection, str, int], None]] = field(default_factory=list)
    post_commit_callbacks: list[Callable[[], None]] = field(default_factory=list)
    # Mods' versioned key-values (ctx.store): (mod_id, key, value_json | None, step).
    kv_writes: list[tuple[str, str, str | None, int]] = field(default_factory=list)
    committed: bool = False
    #: id(staged write) -> the mod that staged it (see `settle`).
    owners: dict[int, str] = field(default_factory=dict)

    # -- what a mod staged (called by the kernel around each hook) --------

    def savepoint(self) -> dict[str, list[Any]]:
        """What is staged now, for `rollback_to` and `settle`."""
        return {name: list(getattr(self, name)) for name in _LISTS}

    def rollback_to(self, saved: dict[str, list[Any]]) -> None:
        """Forget what was staged since ``saved``."""
        for name, before in saved.items():
            getattr(self, name)[:] = before

    def settle(self, saved: dict[str, list[Any]], mod_id: str) -> None:
        """Note that ``mod_id`` staged what was added since ``saved``."""
        for name, before in saved.items():
            known = {id(item) for item in before}
            for item in getattr(self, name):
                if id(item) not in known:
                    self.owners.setdefault(id(item), mod_id)

    def _blame(self, item: Any, what: str, err: BaseException) -> None:
        """Turn off the mod whose write failed, and drop its other writes: the turn is saved
        without them. Raises ``err`` again when nobody can be blamed."""
        from axiom.kernel.registry import get_active_registry

        mod_id, registry = self.owners.get(id(item)), get_active_registry()
        code = getattr(err, "sqlite_errorcode", None)
        if mod_id is None or registry is None or (code is not None and code & 0xFF in NOT_A_MOD):
            raise err
        registry.report_fault(mod_id, what, err)
        for name in _LISTS:
            kept = [i for i in getattr(self, name) if self.owners.get(id(i)) != mod_id]
            getattr(self, name)[:] = kept

    def stage_op(self, op: Callable[[sqlite3.Connection, str, int], None]) -> None:
        """Stage a write ``op(conn, save_id, turn_id)``, run inside the turn's transaction."""
        self.staged_ops.append(op)

    def stage_kv(self, mod_id: str, key: str, value_json: str | None, step: int) -> None:
        """Stage a ``Mod_KV`` write (``value_json=None`` deletes), committed with the turn."""
        self.kv_writes.append((mod_id, key, value_json, int(step)))

    def get_staged_kv(self, mod_id: str, key: str) -> Any:
        """Last value staged for (mod, key) in this batch: JSON text, the deletion
        marker of :mod:`axiom.kernel.kv_store`, or None when nothing is staged."""
        from axiom.kernel.kv_store import _DELETED
        for m, k, value_json, _step in reversed(self.kv_writes):
            if m == mod_id and k == key:
                return _DELETED if value_json is None else value_json
        return None

    def stage_event(
        self,
        event_type: str,
        payload: Any = None,
        target_entity: str = "system",
        *,
        save_id: str | None = None,
        turn_id: int | None = None,
    ) -> None:
        """Stage an event to be written into Event_Log at commit time."""
        self.events.append({
            "save_id": save_id,
            "turn_id": turn_id,
            "event_type": event_type,
            "target_entity": target_entity,
            "payload": payload if payload is not None else {},
        })

    def commit_all(self, conn: sqlite3.Connection, save_id: str, turn_id: int) -> None:
        """Atomically commit all staged mutations inside a single transaction."""
        if self.committed:
            return

        with conn:
            if not conn.in_transaction:  # or releasing the first savepoint would commit
                conn.execute("BEGIN;")
            # 2. Session_Lore entries
            for entry in self.lore_entries:
                if isinstance(entry, dict):
                    entry_id = entry.get("entry_id") or str(uuid.uuid4())
                    conn.execute(
                        "INSERT INTO Session_Lore "
                        "(entry_id, save_id, category, name, keywords, content, origin_turn) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?);",
                        (
                            entry_id,
                            entry.get("save_id", save_id),
                            entry.get("category", "General"),
                            entry.get("name", ""),
                            entry.get("keywords", ""),
                            entry.get("content", ""),
                            entry.get("origin_turn", turn_id),
                        ),
                    )
                elif isinstance(entry, (tuple, list)):
                    conn.execute(
                        "INSERT INTO Session_Lore "
                        "(entry_id, save_id, category, name, keywords, content, origin_turn) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?);",
                        entry,
                    )

            # 5. Mods' own tables (timeline, fired events...), in staging order
            for op in list(self.staged_ops):
                if op not in self.staged_ops:
                    continue  # its mod was turned off meanwhile
                written = len(self.events)
                try:
                    with savepoint(conn):
                        op(conn, save_id, turn_id)
                except (Exception, SystemExit) as err:
                    del self.events[written:]  # it told what it did not write
                    self._blame(op, "a write of the turn", err)

            # 6. Events batch into Event_Log & State_Cache update
            checked: list[tuple[Any, tuple[str, int, str, str, Any]]] = []
            for ev in list(self.events):
                try:
                    checked.append((ev, _event_row(ev, save_id, turn_id)))
                except (Exception, SystemExit) as err:
                    self._blame(ev, "an event of the turn", err)
            kept = {id(ev) for ev in self.events}
            event_tuples = [row for ev, row in checked if id(ev) in kept]

            if event_tuples:
                rows = [(s, t, e, tg, p if isinstance(p, str) else json.dumps(p, default=str))
                        for s, t, e, tg, p in event_tuples]
                conn.executemany(
                    "INSERT INTO Event_Log (save_id, turn_id, event_type, target_entity, payload) "
                    "VALUES (?, ?, ?, ?, ?);",
                    rows,
                )

                # Update State_Cache
                _apply_events_to_state_cache(conn, save_id, event_tuples)

            # 7. Mods' versioned key-values (ctx.store), same transaction as the turn
            if self.kv_writes:
                from axiom.kernel.kv_store import _kv_write
                from axiom.schema import ensure_mod_kv_table
                ensure_mod_kv_table(conn)
                for mod_id, key, value_json, step in self.kv_writes:
                    _kv_write(conn, save_id, mod_id, key, value_json, step)

            # 8. End-of-turn captures of every declared storage (snapshots), the
            # disabled mods' included: a later rewind to this turn finds its state.
            from axiom.storage_registry import execute_snapshots
            execute_snapshots(conn, save_id, turn_id)

        # Guarantee the SQLite write transaction is committed and its write lock
        # released BEFORE any post_commit_callbacks open their own connections
        # (e.g. Chronicler, RAG, Living Memory, Illustrations).
        if getattr(conn, "in_transaction", False):
            conn.commit()

        self.committed = True

        for cb in self.post_commit_callbacks:
            try:
                cb()
            except (Exception, SystemExit) as exc:
                logger.warning("[TurnWriteBatch] Post-commit callback error: %s", exc)


@contextmanager
def savepoint(conn: sqlite3.Connection) -> Iterator[None]:
    """Undo what the block wrote when it fails, and nothing else of the transaction."""
    conn.execute("SAVEPOINT mod_write;")
    try:
        yield
    except BaseException:
        try:
            conn.execute("ROLLBACK TO mod_write;")
            conn.execute("RELEASE mod_write;")
        except sqlite3.OperationalError:
            pass  # it committed before failing: nothing left to undo
        raise
    try:
        conn.execute("RELEASE mod_write;")
    except sqlite3.OperationalError:
        logger.warning("A mod's write committed by itself (executescript does): it cannot be undone with the turn.")


def _event_row(event: Any, save_id: str, turn_id: int) -> tuple[str, int, str, str, Any]:
    """The row of a staged event; raises on one that the game could not read back."""
    if isinstance(event, dict):
        turn = event.get("turn_id")
        event = (event.get("save_id") or save_id, turn_id if turn is None else turn, event["event_type"],
                 event.get("target_entity", "system"), event.get("payload", {}))
    save, turn, kind, target, payload = event
    for value, what in ((save, "save_id"), (kind, "event_type"), (target, "target_entity")):
        if not isinstance(value, str):
            raise ValueError(f"{what} of an event must be a text, not {value!r}")
        value.encode("utf-8")
    if isinstance(payload, str):
        try:
            read = json.loads(payload)
        except ValueError:
            read, payload = payload, json.dumps(payload)  # plain text
    else:
        read = json.loads(json.dumps(payload, default=str))
    if kind in _OBJECT_EVENTS and not isinstance(read, dict):
        raise ValueError(f"the payload of a '{kind}' event must be a dict, not {read!r}")
    if kind in _STAT_EVENTS:
        from axiom.events import EventSourcer
        EventSourcer._apply_event({"event_type": kind, "target_entity": target, "payload": read}, {})
    return save, int(turn), kind, target, payload


def _apply_events_to_state_cache(
    conn: sqlite3.Connection,
    save_id: str,
    events: list[tuple[str, int, str, str, Any]],
) -> None:
    """Materialise event-sourced stat updates into State_Cache using connection conn."""
    from axiom.events import EventSourcer

    relevant = [
        {
            "event_type": etype,
            "target_entity": target,
            "payload": payload if isinstance(payload, dict) else json.loads(payload),
        }
        for (_sid, _tid, etype, target, payload) in events
        if etype in _STAT_EVENTS
    ]
    if not relevant:
        return

    entity_ids = {
        e["payload"].get("entity_id", e["target_entity"]) for e in relevant
    }
    entity_ids.discard("")
    if not entity_ids:
        return

    cache: dict[str, dict[str, str]] = {}
    lower_ids = {str(eid).lower() for eid in entity_ids}
    placeholders = ",".join("?" * len(lower_ids))
    from axiom.db_helpers import definition_stats
    from axiom.events import resolve_stat_key, stat_key_aliases_from_definitions

    aliases = stat_key_aliases_from_definitions(conn)
    rows = conn.execute(
        f"SELECT entity_id, stat_key, stat_value FROM State_Cache "
        f"WHERE save_id = ? AND LOWER(entity_id) IN ({placeholders});",
        (save_id, *lower_ids),
    ).fetchall()
    for r in rows:
        cache.setdefault(r[0], {})[r[1]] = r[2]

    # When a stat has not been materialized in State_Cache yet, seed it from
    # the universe base stats (Entity_Stats) so a delta starts from the base value.
    # Match rebuild_state_cache/load_definition_stats: active entities only,
    # case-insensitive entity/stat matching without rewriting raw base stat keys.
    lower_to_eid: dict[str, str] = {k.lower(): k for k in cache}
    for eid_raw, base in definition_stats(conn, lower_ids).items():
        eid = lower_to_eid.setdefault(str(eid_raw).lower(), eid_raw)
        ent_stats = cache.setdefault(eid, {})
        for sk, sv in base.items():
            canon_key = resolve_stat_key(sk, ent_stats.keys())
            if canon_key not in ent_stats:
                ent_stats[canon_key] = str(sv)

    for event in relevant:
        cache = EventSourcer._apply_event(event, cache, aliases=aliases)

    upsert_data = [
        (save_id, eid, sk, sv)
        for eid, stats in cache.items()
        for sk, sv in stats.items()
    ]
    if not upsert_data:
        return

    conn.executemany(
        """
        INSERT INTO State_Cache (save_id, entity_id, stat_key, stat_value)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(save_id, entity_id, stat_key)
        DO UPDATE SET stat_value = excluded.stat_value;
        """,
        upsert_data,
    )
