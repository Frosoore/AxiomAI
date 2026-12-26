"""The studio tells the author what is unfinished."""

import sqlite3
from contextlib import closing

from axiom.schema import create_universe_db
from axiom.world_check import check_world
from core.localization import tr


def test_what_is_unfinished_in_a_world_is_told(tmp_path):
    db = str(tmp_path / "u.db")
    create_universe_db(db)
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.executemany("INSERT INTO Entities (entity_id, entity_type, name, description) VALUES (?, 'npc', ?, ?)",
                         [("ann", "Ann", "A sailor."), ("ann2", "ann", "A cook."), ("bo", "Bo", "")])
        conn.execute("INSERT INTO Entity_Stats VALUES ('ann', 'Location', 'moon')")
        conn.execute("INSERT INTO Locations (location_id, name, scale, description) VALUES ('inn', 'Inn', 'building', 'Warm.')")
        conn.executemany("INSERT INTO Rules (rule_id, conditions, actions, target_entity) VALUES (?, ?, ?, ?)", [
            ("r1", '{"stat": "Helth", "comparator": "<", "value": 1}', '[{"type": "set_status", "stat": "Condition", "value": "x"}]', "*"),
            ("r2", '{"stat": "Condition", "comparator": "==", "value": "x"}', "[]", "nobody"),
            ("r3", '{"stat": "Condition", "comparator": "==", "value": "x"}', '[{"type": "trigger_event"}]', "*")])
        conn.execute("INSERT INTO Story_Setup (setup_id, question, type) VALUES ('q', 'Who?', 'single_choice')")
    points = check_world(db)
    assert {key.removeprefix("world_check_") for key, _ in points} == {
        "no_start", "twice", "blank", "no_place", "rule_stat", "rule_empty", "rule_event", "rule_who", "no_choice"}
    assert all("{" not in tr(key, **values) for key, values in points)
    assert [v["stat"] for k, v in points if k.endswith("rule_stat")] == ["Helth"]
