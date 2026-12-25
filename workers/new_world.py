"""workers/new_world.py — what the first questions of the studio put in a new world (desktop and web).

Every answer may be missing. The ids are fixed: the player finds the same things in the studio.
"""

from __future__ import annotations

import json
from contextlib import closing
from typing import Any

from core.localization import tr

#: The answers, in the order they are asked. "health" and "money" are yes or no.
TEXTS = ("description", "world", "place", "opening", "person", "who")
_PLACE, _PERSON = "start", "first_person"


def write_start(db_path: str, answers: dict[str, Any]) -> None:
    """Write ``answers`` in the blank universe ``db_path``."""
    from axiom.schema import get_connection

    said = {key: str(answers.get(key) or "").strip() for key in TEXTS}
    player: dict[str, str] = {}
    with closing(get_connection(db_path)) as conn, conn:
        name = conn.execute("SELECT value FROM Universe_Meta WHERE key = 'universe_name';").fetchone()[0]
        for key, text in (("system_prompt", tr("new_world_narrator", name=name)), ("universe_description", said["description"]), ("global_lore", said["world"]),
                          ("first_message", said["opening"])):
            if text:
                conn.execute("INSERT OR REPLACE INTO Universe_Meta (key, value) VALUES (?, ?);", (key, text))
        if said["place"]:
            conn.execute("INSERT INTO Locations (location_id, name, scale) VALUES (?, ?, 'zone');", (_PLACE, said["place"]))
            player["Location"] = _PLACE

        def counted(name: str, description: str, start: int, parameters: dict[str, int]) -> None:
            conn.execute(
                "INSERT INTO Stat_Definitions (stat_id, name, description, value_type, parameters) VALUES (?, ?, ?, 'numeric', ?);",
                (name, name, description, json.dumps(parameters)))
            player[name] = str(start)

        if answers.get("health") is True:
            health = tr("new_world_health")
            counted(health, tr("new_world_health_d"), 100, {"min": 0, "max": 100})
            conn.execute(
                "INSERT INTO Rules (rule_id, priority, conditions, actions, target_entity) VALUES ('player_death', 5, ?, ?, 'player');",
                (json.dumps({"operator": "AND", "clauses": [{"stat": health, "comparator": "<=", "value": 0}]}),
                 json.dumps([{"type": "trigger_event", "event": "Player_Death"}])))
        if answers.get("money") is True:
            counted(tr("new_world_money"), tr("new_world_money_d"), 20, {"min": 0})

        people = [("player", "player", "player", "", player)]  # unnamed: each game names it
        if said["person"]:
            people.append((_PERSON, "npc", said["person"], said["who"], {"Location": _PLACE} if said["place"] else {}))
        for entity_id, kind, name, description, stats in people:
            conn.execute("INSERT INTO Entities (entity_id, entity_type, entity_role, name, description) VALUES (?, ?, ?, ?, ?);",
                         (entity_id, kind, kind, name, description))
            conn.executemany("INSERT INTO Entity_Stats (entity_id, stat_key, stat_value) VALUES (?, ?, ?);",
                             [(entity_id, key, value) for key, value in stats.items()])
