"""What is unfinished or contradictory in a world, for its author.

Nothing here prevents a world from being saved or played: each point is something
that the game would silently ignore, or that would leave the player before a blank.
"""

import json
from contextlib import closing
from typing import Any

from axiom.db_helpers import get_connection


def _parsed(raw: Any) -> Any:
    try:
        return json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return None


def _stats_of(condition: Any) -> list[str]:
    if not isinstance(condition, dict):
        return []
    if isinstance(condition.get("clauses"), list):
        return [stat for clause in condition["clauses"] for stat in _stats_of(clause)]
    return [str(condition.get("stat") or "")]


def check_world(db_path: str) -> list[tuple[str, dict[str, str]]]:
    """The points to look at: (translation key, its values), in the order of the studio."""
    found: list[tuple[str, dict[str, str]]] = []

    def say(key: str, **values: Any) -> None:
        found.append((f"world_check_{key}", {k: str(v) for k, v in values.items()}))

    with closing(get_connection(db_path)) as conn:
        def rows(sql: str) -> list[Any]:
            return conn.execute(sql).fetchall()

        meta = dict(rows("SELECT key, value FROM Universe_Meta"))
        stats = rows("SELECT stat_id, name FROM Stat_Definitions")
        people = rows("SELECT entity_id, name, description, entity_role FROM Entities")
        held = rows("SELECT entity_id, stat_key, stat_value FROM Entity_Stats")
        places = rows("SELECT location_id, name, description FROM Locations")
        rules = rows("SELECT rule_id, conditions, actions, target_entity FROM Rules")
        events = rows("SELECT event_id, title, description FROM Scheduled_Events")
        questions = rows("SELECT setup_id, question, type, options FROM Story_Setup")
        lore = rows("SELECT entry_id, name, content FROM Lore_Book")

    if not str(meta.get("first_message") or "").strip():
        say("no_start")
    names = {eid: name or eid for eid, name, *_ in people}
    for eid, name, description, role in people:
        if role != "player" and not (name.strip() and description.strip()):
            say("blank", name=name.strip() or eid)
    for pid, name, description in places:
        if not (name.strip() and description.strip()):
            say("blank", name=name.strip() or pid)
    for lid, name, content in lore:
        if not content.strip():
            say("blank", name=name.strip() or lid)
    for eid, title, description in events:
        if not (title.strip() or description.strip()):
            say("blank", name=eid)

    for group in ([n for _, n, *_ in people], [n for _, n, _ in places], [n for _, n in stats]):
        plain = [n.strip().lower() for n in group if n.strip()]
        for name in dict.fromkeys(n.strip() for n in group if plain.count(n.strip().lower()) > 1):
            say("twice", name=name)

    known_places = {str(v).strip().lower() for pid, name, _ in places for v in (pid, name)}
    for eid, key, value in held:
        if known_places and key.lower() == "location" and str(value).strip().lower() not in known_places | {""}:
            say("no_place", name=names.get(eid, eid), place=value)

    # "__x" is the author's own counter: it needs no definition.
    known = {str(v).strip().lower() for row in stats for v in row} | {key.strip().lower() for _, key, _ in held} | {"location"}
    for _, _, actions, _ in rules:  # a status that a rule gives needs no definition either
        known |= {str(a["stat"]).strip().lower() for a in _parsed(actions) or []
                  if isinstance(a, dict) and a.get("type") in ("stat_set", "set_status") and a.get("stat")}
    for rule_id, conditions, actions, target in rules:
        actions = _parsed(actions) or []
        used = _stats_of(_parsed(conditions))
        if not any(used) or not actions:
            say("rule_empty", name=rule_id)
        if any(isinstance(a, dict) and a.get("type") == "trigger_event" and not str(a.get("event") or "").strip()
               for a in actions):
            say("rule_event", name=rule_id)
        used += [str(a.get("stat") or "") for a in actions if isinstance(a, dict) and "stat" in a]
        for stat in dict.fromkeys(used):
            if stat and not stat.startswith("__") and stat.strip().lower() not in known:
                say("rule_stat", name=rule_id, stat=stat)
        if target != "*" and target not in names:
            say("rule_who", name=rule_id, who=target)

    for setup_id, question, kind, options in questions:
        if not question.strip():
            say("blank", name=setup_id)
        elif kind != "text" and len([o for o in (_parsed(options) or []) if o]) < 2:
            say("no_choice", name=question.strip())
    return found
