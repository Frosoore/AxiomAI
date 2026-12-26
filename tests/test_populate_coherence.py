"""What `axiom.populate` writes can be played: a player with stats and a place, rules that can
fire, places one can walk to, and nothing doubled when it runs again."""

from __future__ import annotations

import json
import sqlite3
from types import SimpleNamespace

import pytest

from axiom import populate as pop
from axiom.compile import compile_universe
from axiom.decompile import decompile_universe
from axiom.schema import create_universe_db


class _LLM:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.prompts: list[str] = []

    def complete(self, messages, **_k):
        self.prompts.append("\n".join(m["content"] for m in messages))
        return SimpleNamespace(tool_call=self.answers.pop(0) if self.answers else {})


@pytest.fixture
def db(tmp_path):
    path = str(tmp_path / "u.db")
    create_universe_db(path)
    with sqlite3.connect(path) as conn:
        conn.executemany("INSERT INTO Universe_Meta (key, value) VALUES (?, ?);",
                         [("global_lore", "Un phare."), ("universe_name", "Kerlouan")])
        conn.executemany(
            "INSERT INTO Stat_Definitions (stat_id, name, description, value_type, parameters) VALUES (?, ?, '', ?, ?);",
            [("sante", "Santé", "numeric", '{"min": 0, "max": 100}'),
             ("humeur", "Humeur", "categorical", '{"options": ["Calme", "Paniqué"]}')])
        conn.execute("INSERT INTO Locations (location_id, name, scale) VALUES ('quai', 'Le Quai', 'district');")
    return path


def _rows(db, query):
    with sqlite3.connect(db) as conn:
        return conn.execute(query).fetchall()


def test_the_player_gets_a_place_and_every_stat_within_its_scale(db):
    llm = _LLM({"entities": [{"name": "Yann", "entity_type": "npc", "location_id": "quai", "stats": {"Santé": "bien"}}]},
               {"location_id": "quai", "stats": {"santé": 900, "Humeur": "calme"}})
    assert pop.populate_entities(db, "custom", "x", llm=llm) == 1
    stats = dict(_rows(db, "SELECT stat_key, stat_value FROM Entity_Stats WHERE entity_id = 'player';"))
    assert stats == {"Santé": "100", "Humeur": "Calme", "Location": "quai"}
    assert _rows(db, "SELECT stat_key, stat_value FROM Entity_Stats WHERE entity_id = 'yann';") == [("Location", "quai")]
    assert "Un phare." in llm.prompts[0]  # a free instruction does not hide the universe
    assert pop.populate_entities(db, "custom", "x", llm=_LLM({"entities": []})) == 0  # nothing left to set: one call


def test_the_same_person_is_not_created_twice(db):
    pop.populate_entities(db, "custom", "x", llm=_LLM({"entities": [{"name": "Elara Voss"}]}))
    pop.populate_entities(db, "custom", "x", llm=_LLM({"entities": [{"name": "Captain Elara Voss"}, {"name": "Orin Voss"}]}))
    assert [r[0] for r in _rows(db, "SELECT name FROM Entities WHERE entity_type = 'npc';")] == ["Elara Voss", "Orin Voss"]


def _rule(rule_id, stat, comparator, value, action=None):
    return {"rule_id": rule_id, "conditions": {"operator": "AND", "clauses": [
        {"stat": stat, "comparator": comparator, "value": value}]},
        "actions": [action or {"type": "stat_change", "stat": "Humeur", "delta": 1}]}


def test_only_rules_that_can_fire_are_kept(db):
    change = {"type": "stat_set", "stat": "humeur", "value": "paniqué"}
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO Entities (entity_id, name, entity_type) VALUES ('player', 'player', 'player');")
        conn.execute("INSERT INTO Entity_Stats VALUES ('player', 'Santé', '80');")
    answer = {"rules": [
        _rule("ok", "sante", "<=", "20", change),
        _rule("unknown", "Mana", "<=", 0, change), _rule("word", "Humeur", ">=", 50, change),
        _rule("scale", "Santé", ">=", 500, change), _rule("from_the_start", "Santé", ">=", 50, change),
        {"rule_id": "always", "conditions": {}, "actions": [change]},
        _rule("no_effect", "Santé", "<=", 20), _rule("spiral", "Santé", "<=", 20, {"type": "stat_change", "stat": "Santé", "delta": -5}),
        _rule("label", "Santé", "<=", 10, {"type": "set_status", "stat": "État", "value": "Mourant", "back_to": "Debout"}),
    ]}
    assert pop.populate_rules(db, llm=_LLM(answer)) == 3
    rules = {r[0]: (json.loads(r[1]), json.loads(r[2])) for r in _rows(db, "SELECT rule_id, conditions, actions FROM Rules;")}
    assert set(rules) == {"ok", "label", "label_end"}
    assert rules["ok"][1] == [{"type": "stat_set", "stat": "Humeur", "value": "Paniqué"}]
    from axiom.rules import RulesEngine
    engine = RulesEngine([{"rule_id": k, "conditions": v[0], "actions": v[1]} for k, v in rules.items()])
    assert engine.evaluate("player", {"Santé": "50", "État": "Mourant"}) == [{"type": "set_status", "stat": "État", "value": "Debout"}]


def test_an_event_without_a_readable_time_is_left_out(db):
    answer = {"events": [{"title": "Brume", "trigger_minute": "le soir"}, {"title": "Cloche", "trigger_minute": 90},
                         {"title": "cloche", "event_id": "autre", "trigger_minute": 95}]}
    assert pop.populate_events(db, llm=_LLM(answer)) == 1


def test_every_place_can_be_reached_and_ids_do_not_collide(db):
    places = [{"location_id": "ville", "name": "Ville", "scale": "city"},
              {"location_id": "cafe", "name": "Café", "scale": "building", "parent_id": "ville"},
              {"location_id": "parc", "name": "Parc", "scale": "poi", "parent_id": "ville"}]
    out = pop.populate_map(db, llm=_LLM({"locations": places, "connections": [{"source_id": "cafe", "target_id": "parc"}]}))
    assert out == {"added_locs": 3, "added_conns": 2}
    # Second run: "cafe" now names another place, and the park comes back under another id.
    again = [{"location_id": "cafe", "name": "Banque", "scale": "building", "parent_id": "ville"},
             {"location_id": "p2", "name": "parc", "scale": "poi"}]
    pop.populate_map(db, llm=_LLM({"locations": again, "connections": [{"source_id": "cafe", "target_id": "p2"}]}))
    names = dict(_rows(db, "SELECT name, location_id FROM Locations;"))
    assert set(names) == {"Le Quai", "Ville", "Café", "Parc", "Banque"}
    assert (names["Banque"], "parc") in _rows(db, "SELECT source_id, target_id FROM Location_Connections;")


def test_meta_never_erases_a_text_and_sets_the_clock(db):
    llm = _LLM({"global_lore": None, "system_prompt": "", "first_message": "Il est tard.", "start_time": "23:45"})
    assert pop.populate_meta(db, llm=llm)
    meta = dict(_rows(db, "SELECT key, value FROM Universe_Meta;"))
    assert meta["global_lore"] == "Un phare." and "system_prompt" not in meta
    assert json.loads(meta["calendar_config"])["sh"] == 23


def test_a_null_limit_still_makes_a_universe_that_compiles(db, tmp_path):
    pop.populate_stats(db, llm=_LLM({"stats": [{"name": "Argent", "parameters": {"min": 0, "max": None}}]}))
    decompile_universe(db, tmp_path / "src")
    compile_universe(tmp_path / "src", tmp_path / "out.db")


def test_targets_run_in_the_order_that_lets_them_use_each_other():
    assert pop.ordered_targets(["rules", "entities", "map", "lore", "rules"]) == ["lore", "map", "entities", "rules"]


def test_an_unusable_answer_is_asked_again(db):
    assert pop.populate_lore(db, llm=_LLM(None, {"lore_entries": [{"name": "Phare", "content": "Haut."}]})) == 1
