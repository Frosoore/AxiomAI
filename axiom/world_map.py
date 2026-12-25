"""axiom/world_map.py

The map as the player knows it, and journeys on it (TICKET-171).

Nothing more is saved: the places visited come from the ``Location`` changes of ``Event_Log``,
so they follow a rewind, a copy and an export. How long a road takes comes from its length, or
from what the universe says in ``locations/map.toml``:

    [travel]
    speed_kmh = 4          # on foot
    fastest_kmh = 100      # the narrator may tell a horse or a train up to this speed
    min_minutes = 5        # between two places at 0 km

    [[connections]]        # a road may say its own duration
    source_id = "inn"
    target_id = "cellar"
    distance_km = 0
    minutes = 1

    [[encounters]]         # drawn when the player travels from the map
    place = "the_docks"    # or between = ["highport", "saltcombe"]
    chance = 0.2
    text = "A customs patrol asks for papers."
"""

from __future__ import annotations

import heapq
import json
import random
import re
import sqlite3
from dataclasses import dataclass, field
from typing import Any

from axiom.schema import get_connection

#: Universe_Meta key: JSON {"travel", "minutes": [[source, target, minutes]], "encounters"}.
META_MAP = "map_rules"
HERE, VISITED, HEARD = "here", "visited", "heard"
_TRAVEL = {"speed_kmh": 4.0, "fastest_kmh": 100.0, "min_minutes": 5.0}
_STAT_EVENTS = ("stat_change", "stat_set", "chronicler_update", "manual_edit")


class TravelError(ValueError):
    """A journey that cannot start. ``code``: ``unknown_place``, ``already_here`` or ``no_way``."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def map_rules_from_toml(data: dict[str, Any]) -> dict[str, Any]:
    """What ``map.toml`` says besides the places and the distances; ValueError when it is wrong."""
    rules: dict[str, Any] = {}
    travel = {str(k): float(v) for k, v in (data.get("travel") or {}).items()}
    for key, value in travel.items():
        if key not in _TRAVEL:
            raise ValueError(f"[travel] {key}: unknown (known: {', '.join(_TRAVEL)})")
        if value < 0 or (value == 0 and key != "min_minutes"):
            raise ValueError(f"[travel] {key} must be more than 0")
    if travel:
        rules["travel"] = travel
    minutes = [[c["source_id"], c["target_id"], int(c["minutes"])] for c in data.get("connections", []) if "minutes" in c]
    if any(m[2] < 0 for m in minutes):
        raise ValueError("the minutes of a connection cannot be below 0")
    if minutes:
        rules["minutes"] = minutes
    encounters = []
    for entry in data.get("encounters", []):
        chance, text, between = float(entry.get("chance", 0.2)), str(entry.get("text", "")).strip(), entry.get("between")
        if not text or not 0 <= chance <= 1:
            raise ValueError("an encounter needs a 'text', and a 'chance' between 0 and 1")
        if bool(between) == bool(entry.get("place")) or (between and len(between) != 2):
            raise ValueError("an encounter has either 'place', or 'between' with two places")
        where = {"between": [str(b) for b in between]} if between else {"place": str(entry["place"])}
        encounters.append({**where, "chance": chance, "text": text})
    if encounters:
        rules["encounters"] = encounters
    return rules


def read_map_rules(conn: sqlite3.Connection) -> dict[str, Any]:
    try:
        row = conn.execute("SELECT value FROM Universe_Meta WHERE key = ?;", (META_MAP,)).fetchone()
        rules = json.loads(row[0]) if row else {}
    except (sqlite3.Error, ValueError):
        return {}
    return rules if isinstance(rules, dict) else {}


@dataclass
class Roads:
    """The roads of a world: ``links[place][next place] = (km, minutes)``."""

    links: dict[str, dict[str, tuple[int, int]]] = field(default_factory=dict)
    fastest_kmh: float = _TRAVEL["fastest_kmh"]
    encounters: list[dict[str, Any]] = field(default_factory=list)

    @classmethod
    def read(cls, conn: sqlite3.Connection) -> Roads:
        rules = read_map_rules(conn)
        travel = {**_TRAVEL, **(rules.get("travel") or {})}
        own = {(a, b): m for a, b, m in rules.get("minutes") or []}
        roads = cls(fastest_kmh=travel["fastest_kmh"], encounters=rules.get("encounters") or [])
        for a, b, km in conn.execute("SELECT source_id, target_id, distance_km FROM Location_Connections;"):
            told = own.get((a, b), own.get((b, a)))
            walk = max(travel["min_minutes"], km / travel["speed_kmh"] * 60)
            roads.links.setdefault(a, {})[b] = (km, round(walk) if told is None else told)
        return roads

    def route(self, start: str, goal: str, allowed: Any = lambda a, b: True) -> dict[str, Any] | None:
        """The quickest way: ``{"places": [start, ..., goal], "km", "minutes"}``."""
        queue: list[tuple[int, int, list[str]]] = [(0, 0, [start])]
        done: set[str] = set()
        while queue:
            minutes, km, places = heapq.heappop(queue)
            last = places[-1]
            if last == goal:
                return {"places": places, "km": km, "minutes": minutes}
            if last in done:
                continue
            done.add(last)
            for after, (more_km, more) in self.links.get(last, {}).items():
                if after not in done and allowed(last, after):
                    heapq.heappush(queue, (minutes + more, km + more_km, [*places, after]))
        return None


def told_duration(minutes: int) -> str:
    """"45 min", "5 h", "12 days": for the narrator."""
    if minutes < 90:
        return f"{minutes} min"
    return f"{round(minutes / 60)} h" if minutes < 48 * 60 else f"{round(minutes / 1440)} days"


def _player_of(conn: sqlite3.Connection, player_id: str) -> str:
    rows = [r[0] for r in conn.execute("SELECT entity_id FROM Entities WHERE entity_type = 'player' ORDER BY rowid;")]
    return player_id if player_id in rows or not rows else rows[0]


class _Known:
    """What the player has seen and heard of, at the end of a turn."""

    def __init__(self, conn: sqlite3.Connection, db_path: str, save_id: str, turn_id: int | None, player_id: str) -> None:
        from axiom.db_helpers import definition_stats, resolve_location_id
        from axiom.translations import translated_names

        self.places = {r["location_id"]: dict(r) for r in conn.execute("SELECT * FROM Locations ORDER BY rowid;")}
        self.words = translated_names(db_path)
        self.roads = Roads.read(conn)
        self.player = _player_of(conn, player_id)
        until = 1 << 60 if turn_id is None else turn_id

        def place(value: Any) -> str:
            value = str(value or "").strip()
            return value if value in self.places or not value else resolve_location_id(db_path, value)

        base = next(iter(definition_stats(conn, {self.player.lower()}).values()), {})
        self.trail = [place(v) for k, v in base.items() if k.lower() == "location" and v]
        marks = ", ".join("?" * len(_STAT_EVENTS))
        for (payload,) in conn.execute(
            f"SELECT payload FROM Event_Log WHERE save_id = ? AND turn_id <= ? AND event_type IN ({marks}) "
            "AND payload LIKE '%ocation%' ORDER BY turn_id, event_id;", (save_id, until, *_STAT_EVENTS),
        ):
            change = json.loads(payload)
            if (change.get("entity_id") == self.player and str(change.get("stat_key")).lower() == "location"
                    and change.get("value") and not change.get("undone")):
                self.trail.append(place(change["value"]))
        self.here = self.trail[-1] if self.trail else None
        self.visited = {p for seen in self.trail for p in self._with_parents(seen)}
        near = {b for a in self.visited for b in self.roads.links.get(a, {})}
        self.heard = {p for h in near | self._named(conn, save_id, until) for p in self._with_parents(h)} - self.visited

    def _with_parents(self, place: str) -> list[str]:
        found: list[str] = []
        while place and place not in found:
            found.append(place)
            place = (self.places.get(place) or {}).get("parent_id") or ""
        return found

    def _named(self, conn: sqlite3.Connection, save_id: str, until: int) -> set[str]:
        """The places that the story named."""
        texts = [r[0] for r in conn.execute("SELECT value FROM Universe_Meta WHERE key = 'first_message';")]
        for (payload,) in conn.execute(
            "SELECT payload FROM Event_Log WHERE save_id = ? AND turn_id <= ? AND event_type = 'narrative_text';", (save_id, until)
        ):
            told = json.loads(payload)
            variants = told.get("variants") or []
            texts += variants[int(told.get("active") or 0):][:1]
        story = "\n".join(str(t) for t in texts)
        found = set()
        for place_id, row in self.places.items():
            names = {row["name"], self.words.get(row["name"]) or row["name"]}
            for name in {re.sub(r"^(The|Le|La|Les|L['’]) ?", "", n) for n in names}:
                if len(name) > 3 and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", story):
                    found.add(place_id)
        return found

    def name(self, place: str) -> str:
        row = self.places.get(place)
        return self.words.get(row["name"], row["name"]) if row else place.replace("_", " ").strip().capitalize()

    def shown_road(self, a: str, b: str) -> bool:
        known = self.visited | self.heard
        return a in known and b in known and (a in self.visited or b in self.visited)


def world_map(db_path: str, save_id: str, turn_id: int | None = None, player_id: str = "player") -> dict[str, Any]:
    """The map as the player knows it, now or at the end of a turn.

    ``{"here", "places": [{"id", "name", "scale", "parent", "x", "y", "state", "description",
    "people": [{"id", "name"}]}], "paths": [{"from", "to", "distance_km", "minutes"}]}``.
    ``state``: ``here``, ``visited`` or ``heard`` (a place next to one visited, or named in the story:
    no description, it could tell a secret). A place invented by the story has no ``x`` nor ``y``.
    """
    from axiom.events import EventSourcer

    with get_connection(db_path) as conn:
        known = _Known(conn, db_path, save_id, turn_id, player_id)
        people = {r["entity_id"]: r["name"] for r in conn.execute(
            "SELECT entity_id, name FROM Entities WHERE is_active = 1 AND entity_type NOT IN ('faction', 'world');")}
    present = []
    if turn_id is None and known.here:
        stats = EventSourcer(db_path).read_all_stats(save_id)
        present = [{"id": e, "name": n} for e, n in people.items()
                   if e != known.player and (stats.get(e) or {}).get("Location") == known.here]
    places = []
    for place in [*known.places, *dict.fromkeys(p for p in known.trail if p not in known.places)]:
        if place not in known.visited and place not in known.heard:
            continue
        row = known.places.get(place) or {"scale": "poi", "parent_id": None, "x": None, "y": None, "description": ""}
        state = HERE if place == known.here else VISITED if place in known.visited else HEARD
        places.append({
            "id": place, "name": known.name(place), "scale": row["scale"], "parent": row["parent_id"], "x": row["x"], "y": row["y"],
            "state": state, "description": "" if state == HEARD else row["description"], "people": present if state == HERE else [],
        })
    paths, seen = [], set()
    for a, links in known.roads.links.items():
        for b, (km, minutes) in links.items():
            if frozenset((a, b)) not in seen and known.shown_road(a, b):
                seen.add(frozenset((a, b)))
                paths.append({"from": a, "to": b, "distance_km": km, "minutes": minutes})
    return {"here": known.here, "places": places, "paths": paths}


def plan_travel(db_path: str, save_id: str, turn_id: int, goal: str, player_id: str = "player") -> dict[str, Any]:
    """The journey of turn ``turn_id`` to a place the player knows: ``{"to", "name", "places", "km",
    "minutes", "encounter"}``. Raises :class:`TravelError`."""
    with get_connection(db_path) as conn:
        known = _Known(conn, db_path, save_id, None, player_id)
    if goal == known.here:
        raise TravelError("already_here", "You are already there.")
    if goal not in known.places or goal not in known.visited | known.heard:
        raise TravelError("unknown_place", "You do not know this place.")
    route = known.roads.route(known.here, goal, known.shown_road) if known.here else None
    if route is None:
        raise TravelError("no_way", f"You know no way to {known.name(goal)} from here.")
    return {"to": goal, "name": known.name(goal), **route, "encounter": _encounter(known, route["places"], turn_id)}


def _encounter(known: _Known, places: list[str], turn_id: int) -> str:
    """Drawn from the turn and the way: playing the same turn again gives the same one."""
    crossed = {p for place in places for p in known._with_parents(place)}
    steps = {frozenset(pair) for pair in zip(places, places[1:])}
    draw = random.Random(f"{turn_id}|{'|'.join(places)}")
    for entry in known.roads.encounters:
        there = frozenset(entry["between"]) in steps if entry.get("between") else entry.get("place") in crossed
        if there and draw.random() < entry["chance"]:
            return entry["text"]
    return ""
