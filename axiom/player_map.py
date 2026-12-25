"""axiom/player_map.py

The map of `axiom.world_map`, in the shape the screens draw.
"""

from __future__ import annotations

from typing import Any

from axiom.world_map import HERE, world_map


def known_map(db_path: str, save_id: str, player_id: str, here: str = "") -> dict[str, Any]:
    """``{"here": id, "places": [...], "links": [...]}``.

    A place: ``id``, ``name``, ``scale``, ``area`` (the place around it), ``x``, ``y``, ``state``
    ("here", "visited" or "heard"), and ``distance_km`` and ``minutes`` from here when a path leads
    there directly, else None. A link: ``from``, ``to``, ``distance_km``, ``minutes``. ``here`` is
    used only when the game does not say where the player is.
    """
    told = world_map(db_path, save_id, player_id=player_id)
    now = told["here"] or here
    beside = {p["to"] if p["from"] == now else p["from"]: p for p in told["paths"] if now in (p["from"], p["to"])}
    names = {p["id"]: p["name"] for p in told["places"]}
    centre = next((p for p in told["places"] if p["state"] != HERE and p["x"] is not None), None) or {"x": 0, "y": 0}
    places = [{
        "id": p["id"], "name": p["name"], "scale": p["scale"], "area": names.get(p["parent"], ""),
        # A place that the story invented is nowhere on the author's map: beside another one.
        "x": float(centre["x"] if p["x"] is None else p["x"]), "y": float(centre["y"] if p["y"] is None else p["y"]),
        "state": p["state"], "distance_km": beside.get(p["id"], {}).get("distance_km"), "minutes": beside.get(p["id"], {}).get("minutes"),
    } for p in told["places"]]
    return {"here": now, "places": places, "links": told["paths"]}
