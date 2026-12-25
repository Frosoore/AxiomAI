"""axiom/player_map.py

The map as the player knows it: where they are, where they have been, what they have heard of.
Nothing else is told, for an unknown place may be a secret of the world.

It is read from the journal of the game, so it follows a rewind, a copy and an export.
"""

from __future__ import annotations

import json
import re
from typing import Any

from axiom.schema import get_connection

_MIN_NAME = 4  # letters; a shorter name is found by chance in the middle of the text


def known_map(db_path: str, save_id: str, player_id: str, here: str = "") -> dict[str, Any]:
    """``{"here": id, "places": [...], "links": [...]}`` for the place ``here`` of the player.

    A place: ``id``, ``name`` (in the player's language), ``scale``, ``area`` (the place around
    it), ``x``, ``y``, ``state`` ("here", "visited" or "heard") and ``distance_km`` from
    here when a path leads there directly, else None. Not its description: the author wrote it
    for the narrator, with what the player has yet to find. A link: ``from``, ``to``, ``distance_km``, once whatever its direction; only the paths
    that leave a place where the player has been.
    """
    from axiom.translations import translated_names

    with get_connection(db_path) as conn:
        places = {r["location_id"]: dict(r) for r in conn.execute(
            "SELECT location_id, name, scale, parent_id, x, y FROM Locations ORDER BY rowid;")}
        paths = conn.execute("SELECT source_id, target_id, distance_km FROM Location_Connections;").fetchall()
        start = conn.execute(
            "SELECT stat_value FROM Entity_Stats WHERE entity_id = ? AND stat_key = 'Location';", (player_id,)).fetchone()
        rows = conn.execute(
            "SELECT target_entity, event_type, payload FROM Event_Log WHERE save_id = ? AND (payload LIKE '%\"location\"%' "
            "OR event_type IN ('user_input', 'narrative_text')) ORDER BY event_id;", (save_id,)).fetchall()

    been = {here, start["stat_value"] if start else ""}
    told = []
    for row in rows:
        if row["event_type"] in ("user_input", "narrative_text"):
            told.append(row["payload"])
            continue
        try:
            change = json.loads(row["payload"])
        except (TypeError, ValueError):
            continue
        if (isinstance(change, dict) and not change.get("undone") and "value" in change
                and str(change.get("stat_key")).lower() == "location"
                and (change.get("entity_id") or row["target_entity"]) == player_id):
            been.add(str(change["value"]))
    been &= places.keys()

    links: dict[frozenset, dict[str, Any]] = {}
    heard: set[str] = set()
    beside: dict[str, int] = {}
    for source, target, distance in paths:
        if source == target or not {source, target} <= places.keys() or not {source, target} & been:
            continue
        heard |= {source, target}
        links.setdefault(frozenset((source, target)), {"from": source, "to": target, "distance_km": distance})
        if source == here:
            beside[target] = distance

    words = translated_names(db_path)
    text = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m[1], 16)), " ".join(told)).lower()  # stored as JSON
    for place_id, place in places.items():
        names = {str(place["name"]).lower(), str(words.get(place["name"], "")).lower()}
        if any(len(name) >= _MIN_NAME and name in text for name in names):
            heard.add(place_id)

    inside = {places[p]["parent_id"] for p in been}  # the area around a place is told with it
    heard -= {p for p in inside if p not in {end for pair in links for end in pair}}

    shown = []
    for place_id, place in places.items():
        if place_id not in been and place_id not in heard:
            continue
        around = places.get(place["parent_id"]) or {}
        shown.append({
            "id": place_id, "name": words.get(place["name"], place["name"]), "scale": place["scale"],
            "area": words.get(around.get("name"), around.get("name") or ""),
            "x": float(place["x"] or 0), "y": float(place["y"] or 0),
            "state": "here" if place_id == here else "visited" if place_id in been else "heard",
            "distance_km": beside.get(place_id),
        })
    return {"here": here, "places": shown, "links": list(links.values())}
