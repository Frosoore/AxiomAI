"""axiom/turn_changes.py

What a turn recorded, for the player to see under the story and to correct in one click: the
narrator sometimes counts what did not happen.

A change that is no longer counted keeps its event, marked ``undone``: the stats are the sum
of the events that count, and a click by mistake is undone by another. Only the last turn can
be corrected this way; before that, there is the editor of the save (``axiom.saves``).

Stats are known here. A mod shows and corrects its own events through the slot
``axiom.turn:recorded_changes`` (see ``axiom.kernel.api``).
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from axiom.logger import logger
from axiom.saves import SaveError
from axiom.schema import get_connection

SLOT = "axiom.turn:recorded_changes"
_STATS = ("stat_change", "stat_set")


class ChangeError(SaveError):
    """The change cannot be corrected here. ``code``: "too_old" (not of the last turn),
    "unknown", or "moved_on" (the object is no longer where the turn had put it)."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code


def _contributions() -> list[tuple[str, dict[str, Any]]]:
    from axiom.kernel.registry import get_active_registry

    registry = get_active_registry()
    return registry.get_slot_entries(SLOT) if registry is not None else []


def _short(value: Any) -> str:
    """A number as it is read on a card: 80.01416458 is 80."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    return f"{round(number, 0 if abs(number) >= 10 else 2):g}" if abs(number) < 1e6 else str(value)


def _close(one: Any, other: Any) -> bool:
    try:
        return abs(float(one) - float(other)) < 1
    except (TypeError, ValueError):
        return one == other


def _last_turn(conn: sqlite3.Connection, save_id: str) -> int:
    return int(conn.execute(
        "SELECT COALESCE(MAX(turn_id), 0) FROM Event_Log WHERE save_id = ?;", (save_id,)).fetchone()[0])


def turn_changes(
    db_path: str, save_id: str, turn_id: int | None = None, player_id: str = "player"
) -> list[dict[str, Any]]:
    """The changes of a turn (the last one by default), in the order of the story.

    Each one: ``id``, ``kind`` ("stat", "item", or a mod's own), ``entity_id``, ``entity_name``,
    ``counted``, ``can_change``; for a stat ``stat``, ``before``, ``after``; for an object
    ``action`` ("add", "remove", "move"), ``item_id``, ``item_name``, ``quantity``, ``from_name``,
    ``to_name``, ``holder_id`` (who or where, before a "move"). Nothing about characters the player does not know.
    """
    from axiom.db_helpers import load_entity_meta, people_met
    from axiom.events import EventSourcer, stat_key_aliases_from_definitions

    db_path = str(db_path)
    mods = {event: (mod, entry) for mod, entry in _contributions() for event in entry["events"]}
    with get_connection(db_path) as conn:
        last = _last_turn(conn, save_id)
        turn_id = last if turn_id is None else turn_id
        kinds = [*_STATS, *mods]
        rows = conn.execute(
            f"SELECT event_id, event_type, target_entity, payload FROM Event_Log WHERE save_id = ? AND turn_id = ? "
            f"AND event_type IN ({','.join('?' * len(kinds))}) ORDER BY event_id;", (save_id, turn_id, *kinds),
        ).fetchall()
        aliases = stat_key_aliases_from_definitions(conn)
    if turn_id < 1 or not rows:
        return []
    names = {eid: info.get("name") or eid for eid, info in load_entity_meta(db_path).items()}
    sourcer = EventSourcer(db_path)
    state = sourcer.state_at(save_id, turn_id - 1)
    here = {(state.get(player_id) or {}).get("Location")}
    found: list[dict[str, Any]] = []
    for row in rows:
        try:
            payload = json.loads(row["payload"])
        except (TypeError, ValueError):
            continue
        counted = not payload.get("undone")
        shown: dict[str, Any] | None
        if row["event_type"] in _STATS:
            eid, stat = str(payload.get("entity_id") or row["target_entity"]), str(payload.get("stat_key"))
            event = {"event_type": row["event_type"], "target_entity": row["target_entity"],
                     "payload": {k: v for k, v in payload.items() if k != "undone"}}
            after = sourcer._apply_event(event, {k: dict(v) for k, v in state.items()}, aliases)
            stat = next((k for k in after.get(eid, {}) if k.lower() == stat.lower()), stat)
            shown = {"kind": "stat", "entity_id": eid, "stat": stat,
                     "before": state.get(eid, {}).get(stat, ""), "after": after.get(eid, {}).get(stat, "")}
            if counted:
                state = after
            if eid == player_id and stat == "Location":
                here.add(shown["after"])
            if stat.startswith("__"):
                continue
            if payload.get("source") not in (None, "dynamics"):  # settled by a mod with other things: alone, it lies
                shown["settled"] = True
            if payload.get("source") == "dynamics" and not counted:
                continue
            if payload.get("source") == "dynamics":  # time that passes, or a value put back within its limits
                if _close(shown["before"], shown["after"]):
                    continue
                told = next((c for c in reversed(found) if (c["kind"], c.get("entity_id"), c.get("stat")) == ("stat", eid, stat)
                             and c["counted"]), None)
                if told:
                    told["after"] = _short(shown["after"])
                    continue
            shown.update(before=_short(shown["before"]), after=_short(shown["after"]))
            if shown["before"] == shown["after"]:
                continue
        else:
            mod, entry = mods[row["event_type"]]
            try:
                with get_connection(db_path) as conn:
                    shown = entry["describe"](conn, save_id, row["event_type"], payload)
            except Exception as err:
                logger.warning("[%s] A recorded change could not be described: %s", mod, err)
                continue
            if not shown:
                continue
        found.append({"id": row["event_id"], **shown, "counted": counted,
                      "can_change": turn_id == last and not shown.pop("settled", False)})
    found = [c for c in found if c["kind"] != "stat" or c["before"] != c["after"]]
    known = people_met(db_path, save_id, state, player_id)
    out = []
    for change in found:
        eid = change.get("entity_id")
        away = change["kind"] == "stat" and change["stat"] == "Location" and not {change["before"], change["after"]} & here
        if eid and ((eid not in known and (eid in names or change["kind"] == "stat")) or (away and eid != player_id)):
            continue
        out.append({**change, "entity_name": names.get(eid, eid or "")})
    return out


def set_change_counted(db_path: str, save_id: str, change_id: int, counted: bool) -> None:
    """Count a change of the last turn, or not. Raises :class:`ChangeError`."""
    from axiom.edits import notify_state_edited
    from axiom.events import EventSourcer
    from axiom.storage_registry import execute_snapshots

    db_path = str(db_path)
    mods = {event: entry for _mod, entry in _contributions() for event in entry["events"]}
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT turn_id, event_type, payload FROM Event_Log WHERE save_id = ? AND event_id = ?;", (save_id, change_id)
        ).fetchone()
        if row is None or row["event_type"] not in (*_STATS, *mods):
            raise ChangeError("unknown")
        turn_id, kind, payload = row["turn_id"], row["event_type"], json.loads(row["payload"])
        if turn_id != _last_turn(conn, save_id) or (kind in _STATS and payload.get("source") not in (None, "dynamics")):
            raise ChangeError("too_old")
        if counted == (not payload.get("undone")):
            return
        entry = mods.get(kind)
        with conn:
            if entry is not None:
                entry["set_counted"](conn, save_id, kind, payload, counted)
            payload.pop("undone", None)
            if not counted:
                payload["undone"] = True
            conn.execute("UPDATE Event_Log SET payload = ? WHERE event_id = ?;", (json.dumps(payload, ensure_ascii=False), change_id))
            if kind in _STATS:
                _follow(conn, save_id, turn_id, payload)
            # The narrator reads its own last answer again: it must not count it a second time.
            note = _note(kind, payload)
            conn.execute(
                "DELETE FROM Event_Log WHERE save_id = ? AND turn_id = ? AND event_type = 'correction_hint' AND payload = ?;",
                (save_id, turn_id, note))
            if not counted:
                conn.execute(
                    "INSERT INTO Event_Log (save_id, turn_id, event_type, target_entity, payload) "
                    "VALUES (?, ?, 'correction_hint', 'system', ?);", (save_id, turn_id, note))
            conn.execute("DELETE FROM Snapshots WHERE save_id = ? AND turn_id >= ?;", (save_id, turn_id))
            if entry is not None:
                execute_snapshots(conn, save_id, turn_id)
    if kind in _STATS:
        EventSourcer(db_path).rebuild_state_cache(save_id, force_full=True)
    notify_state_edited(db_path, save_id, turn_id, ["entities" if entry is None else entry.get("part") or kind])


def _follow(conn: sqlite3.Connection, save_id: str, turn_id: int, changed: dict[str, Any]) -> None:
    """The time that heals and the limits write the value they found, after the changes of the turn: it stands
    only while these all count."""
    def same(told: dict[str, Any]) -> bool:
        return all(str(told.get(k)).lower() == str(changed.get(k)).lower() for k in ("entity_id", "stat_key"))

    rows = [(row["event_id"], json.loads(row["payload"])) for row in conn.execute(
        "SELECT event_id, payload FROM Event_Log WHERE save_id = ? AND turn_id = ? AND event_type IN ('stat_change', 'stat_set');",
        (save_id, turn_id))]
    rows = [(event_id, told) for event_id, told in rows if same(told)]
    whole = not any(told.get("undone") for _id, told in rows if told.get("source") != "dynamics")
    for event_id, told in rows:
        if told.get("source") == "dynamics" and whole == bool(told.get("undone")):
            told.pop("undone", None)
            if not whole:
                told["undone"] = True
            conn.execute("UPDATE Event_Log SET payload = ? WHERE event_id = ?;", (json.dumps(told, ensure_ascii=False), event_id))


def _note(kind: str, payload: dict[str, Any]) -> str:
    said = json.dumps({k: v for k, v in payload.items() if k != "undone"}, ensure_ascii=False, sort_keys=True)
    return json.dumps({"hint": (
        f"[DATA NOTE: the player corrected the records of your last answer: this was wrongly counted and no longer is: {kind} {said}. "
        "The state of the game given to you is right. Go on from it, do not record this again unless it happens anew in "
        "your story, and do not mention this note.]"
    )}, ensure_ascii=False)
