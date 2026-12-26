"""axiom/kernel/journal.py

Per-mod typed events and reducers (DOC §10.2, policy ``events``), exposed as
``ctx.journal``. An event is a row ``mod.<mod_id>.<type>`` of the save's journal
(``Event_Log``); a state is what a **pure** reducer makes of these events, in order. Rewind
and fork follow the journal: no line of rewind code in the mod (D7).

::

    def init(ctx):
        ctx.journal.register_reducer("total", lambda total, e: total + e["payload"]["minutes"], 0)

    def on_after_step(turn_ctx):
        ctx.journal.emit(turn_ctx, "walk", {"minutes": 30})   # committed with the turn
        ctx.journal.state(turn_ctx, "total")                  # this turn's events included

Outside a turn (UI, background job): ``emit_at`` / ``state_at`` with an explicit save.
"""

from __future__ import annotations

import copy
import json
import re
from typing import Any, Callable

from axiom.kernel.kv_store import _check_open, _check_played, _past_step, _turn_fields

_TYPE_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_-]*")

#: (state, event) -> new state. ``event``: {"type", "payload", "step", "target"}.
Reducer = Callable[[Any, dict[str, Any]], Any]


def _check_target(target: Any) -> None:
    if not isinstance(target, str):
        raise TypeError(f"The target of an event is a text, not {target!r}.")
    target.encode("utf-8")


def _decode(payload: Any) -> Any:
    return json.loads(payload) if isinstance(payload, str) else payload


class ModJournal:
    """Typed events and reducers of one mod (``ctx.journal``)."""

    def __init__(self, mod_id: str) -> None:
        self.mod_id = mod_id
        self.closed = False  # True once the mod is turned off
        self._prefix = f"mod.{mod_id}."
        self._reducers: dict[str, tuple[Reducer, Any]] = {}

    def register_reducer(self, name: str, reducer: Reducer, initial: Any = None) -> None:
        """Declare the state ``name``: ``initial``, then ``reducer`` applied to every event of
        this mod. Pure: the result depends on its arguments only."""
        self._reducers[name] = (reducer, initial)

    # In a turn: staged in the turn's write batch -----------------------
    def emit(self, turn_ctx: Any, event_type: str, payload: Any = None, *, target: str = "system") -> None:
        """Stage an event of this mod, written with the turn. ``payload``: JSON values."""
        _check_target(target)
        _check_open(self)
        payload = json.loads(json.dumps({} if payload is None else payload))  # as it will be read back
        if isinstance(payload, str):
            payload = json.dumps(payload)  # the batch writes a string as it is
        _turn_fields(turn_ctx, writing=True)[3].stage_event(self._full_type(event_type), payload, target_entity=target)

    def state(self, turn_ctx: Any, name: str) -> Any:
        """State ``name`` for this turn (events staged this turn included)."""
        db_path, save_id, step, batch = _turn_fields(turn_ctx)
        state = self.state_at(db_path, save_id, name, at_step=_past_step(turn_ctx))
        if batch is None or batch.committed:  # its events are already in the journal
            return state
        staged = [
            self._event(e["event_type"], _decode(e["payload"]), step, e["target_entity"])
            for e in batch.events if isinstance(e, dict) and self._is_mine(e["event_type"])
        ]
        return self._fold(name, state, copy.deepcopy(staged))

    # Outside a turn: explicit save -------------------------------------
    def emit_at(
        self, db_path: str, save_id: str, event_type: str, payload: Any = None, *,
        step: int, target: str = "system",
    ) -> None:
        """Write an event at ``step`` (required) and commit."""
        from axiom.schema import get_connection

        _check_target(target)
        _check_open(self)
        with get_connection(db_path) as conn:
            conn.execute("BEGIN IMMEDIATE;")
            _check_played(conn, save_id, int(step))
            conn.execute(
                "INSERT INTO Event_Log (save_id, turn_id, event_type, target_entity, payload) "
                "VALUES (?, ?, ?, ?, ?);",
                (save_id, int(step), self._full_type(event_type), target,
                 json.dumps({} if payload is None else payload)),
            )

    def state_at(self, db_path: str, save_id: str, name: str, *, at_step: int | None = None) -> Any:
        """State ``name`` now (``at_step=None``) or as it was at the end of ``at_step``."""
        from axiom.schema import get_connection

        if name not in self._reducers:
            raise KeyError(f"No reducer '{name}' registered by mod '{self.mod_id}'.")
        limit = 2**62 if at_step is None else int(at_step)
        with get_connection(db_path) as conn:
            rows = conn.execute(
                "SELECT event_type, payload, turn_id, target_entity FROM Event_Log "
                "WHERE save_id = ? AND substr(event_type, 1, ?) = ? AND turn_id <= ? ORDER BY event_id;",
                (save_id, len(self._prefix), self._prefix, limit),
            ).fetchall()
        # Folded from the start every time: a rewind, an edit or a restored file is never missed.
        return self._fold(name, copy.deepcopy(self._reducers[name][1]), [
            self._event(r[0], _decode(r[1]), r[2], r[3]) for r in rows if self._is_mine(r[0])
        ])

    # --------------------------------------------------------------------
    def _fold(self, name: str, state: Any, events: list[dict[str, Any]]) -> Any:
        reducer = self._reducers[name][0]
        for event in events:
            state = reducer(state, event)
        return state

    def _full_type(self, event_type: str) -> str:
        if not _TYPE_RE.fullmatch(event_type):
            raise ValueError(f"Invalid event type {event_type!r}: a simple name, without the mod id.")
        return self._prefix + event_type

    def _is_mine(self, full_type: str) -> bool:
        # "mod.a.b.c.x" belongs to the mod "a.b.c", not to "a.b".
        return full_type.startswith(self._prefix) and "." not in full_type[len(self._prefix):]

    def _event(self, full_type: str, payload: Any, step: int, target: str) -> dict[str, Any]:
        return {"type": full_type[len(self._prefix):], "payload": payload, "step": step, "target": target}
