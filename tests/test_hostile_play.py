"""Defects of the long games of the hostile review (2026-12-25): who is here, planned events,
rules of the creator, jumps in time, secrets kept from the player."""

import json
import sqlite3
from contextlib import closing
from types import SimpleNamespace

import pytest

from axiom.db_helpers import name_words, people_met
from axiom.events import EventSourcer
from axiom.shortcuts import SHORTCUTS, expand, shortcut_of
from tests.test_real_ai_play import Narrator, _play, bag, save  # noqa: F401  (fixtures)
from tests.test_turn_records import game  # noqa: F401  (fixture)

CALM = '.\n~~~json\n{"state_changes": [], "elapsed_minutes": 5}\n~~~'


def _add(game, *people):  # noqa: F811
    with closing(sqlite3.connect(game[0])) as conn, conn:
        for eid, name, place, description in people:
            conn.execute("INSERT INTO Entities (entity_id, entity_type, name, description) VALUES (?, 'npc', ?, ?)", (eid, name, description))
            conn.execute("INSERT INTO Entity_Stats VALUES (?, 'Location', ?)", (eid, place))


def _prompt(narrator):
    return "\n".join(m["content"] for m in narrator.prompts[-1])


def test_the_narrator_knows_everybody(game):  # noqa: F811
    _add(game, ("ilse", "Ilse Navarro", "docks", "The doctor of the port. She limps."),
         ("rook", "Hanne Rook", "docks", "Captain of the watch."),
         *((f"g{n}", f"Guest{n}", "inn", "") for n in range(5)))
    narrator = Narrator([CALM, CALM])
    session = _play(game, narrator)
    session.take_turn("I look around")
    told = _prompt(narrator)
    assert all(f"[NPC] Guest{n}" in told for n in range(5))  # all those who are here
    assert "Ilse Navarro (id: ilse), at docks: The doctor of the port." in told and "[NPC] Ilse" not in told
    session.take_turn("Where is Navarro?")
    assert "[NPC] Ilse Navarro" in _prompt(narrator)  # a part of the name is enough


def test_where_a_hidden_character_is_stays_unknown(game):  # noqa: F811
    _add(game, ("hester", "Hester Tolliver", "docks", "The great-aunt."))
    with closing(sqlite3.connect(game[0])) as conn, conn:
        conn.execute("INSERT INTO Entity_Stats VALUES ('hester', '__hidden', '1')")
    narrator = Narrator([CALM, CALM])
    session = _play(game, narrator)
    session.take_turn("I wait")
    assert "Hester Tolliver (id: hester), not on stage" in _prompt(narrator)
    session.take_turn("Where is Hester?")
    sheet = _prompt(narrator).split("[NPC] Hester Tolliver")[1].split("LOCATION:")[0]
    assert "docks" not in sheet


def test_the_interfaces_show_only_whom_the_story_named(game):  # noqa: F811
    _add(game, ("hester", "Hester Tolliver", "docks", ""), ("vail", "Mr Vail", "docks", ""))
    session = _play(game, Narrator(["Mr Vail left this morning" + CALM]))
    session.take_turn("I wait")
    shown = {e["entity_id"]: e for e in session.get_state_snapshot()["entities"]}
    assert not shown["hester"]["met"] and shown["vail"]["met"] and shown["maela"]["met"]
    assert "Location" not in shown["vail"]["stats"] and "Location" not in shown["hester"]["stats"]
    stats = EventSourcer(game[0]).read_all_stats(game[1])
    assert "hester" not in people_met(*game, stats)


@pytest.mark.parametrize("name, words", [
    ("Benedikt Ansel", {"benedikt", "ansel"}), ("Mr Vail", {"vail"}), ("The Old Captain", {"the", "old", "captain"}), ("Élodie d'Aubry", {"élodie", "aubry"})])
def test_the_words_of_a_name(name, words):
    assert name_words(name) == words


def test_a_planned_event_is_told_with_the_action(game):  # noqa: F811
    with closing(sqlite3.connect(game[0])) as conn, conn:
        conn.execute("INSERT INTO Scheduled_Events (event_id, trigger_minute, title, description) VALUES ('bells', 0, 'The Bells', 'They ring.')")
    narrator = Narrator([CALM])
    _play(game, narrator).take_turn("I wait")
    asked = [m for m in narrator.prompts[-1] if m["role"] == "user"][-1]["content"]
    assert "HAPPENING NOW" in asked and "The Bells: They ring." in asked


def test_the_rules_of_the_creator_hold_every_turn(game):  # noqa: F811
    with closing(sqlite3.connect(game[0])) as conn, conn:
        conn.execute("INSERT INTO Rules (rule_id, priority, conditions, actions, target_entity) VALUES ('leak', 1, ?, ?, 'player')", (
            json.dumps({"operator": "AND", "clauses": [{"stat": "Coin", "comparator": ">", "value": 0}]}),
            json.dumps([{"type": "stat_change", "stat": "Coin", "delta": -2}, {"type": "set_status", "stat": "Hull", "value": "Leaking"}])))
    narrator = Narrator([CALM, CALM])
    session = _play(game, narrator)
    session.take_turn("I wait")
    session.take_turn("I wait again")  # the narrator changed nothing, the leak goes on
    stats = EventSourcer(game[0]).read_all_stats(game[1])["player"]
    assert float(stats["Coin"]) == 46 and stats["Hull"] == "Leaking"
    assert "Coin -2 at each turn where Coin > 0" in _prompt(narrator)
    with closing(sqlite3.connect(game[0])) as conn:
        assert conn.execute("SELECT COUNT(*) FROM Event_Log WHERE event_type = 'stat_set'").fetchone()[0] == 1  # said once


def test_shortcuts():
    assert expand("/Evening") == SHORTCUTS["evening"] and expand("/stats") == "/stats" and expand("I wait") == "I wait"
    assert shortcut_of(SHORTCUTS["ending"]) == "ending" and shortcut_of("I end it") is None


def test_a_jump_reaches_the_hour_asked(game):  # noqa: F811
    from mods.axiom.time.main import TimeService

    session = _play(game, Narrator([CALM] * 8))  # the world moves on during a jump too
    session.take_turn("/evening")
    snapshot = session.get_state_snapshot(include_history=True)
    system = TimeService.time_system(game[0])
    minutes = TimeService.get_current_time(*game)
    assert system.get_time_components(minutes).hour == 19 and [h["shortcut"] for h in snapshot["history"]][0] == "evening"
    session.take_turn("/morning")
    assert system.get_time_components(TimeService.get_current_time(*game)).hour == 7


def test_no_draw_for_a_shortcut():
    from mods.axiom.turn.arbitrator import fate_of

    ctx = SimpleNamespace(mode="Normal", id_to_type={n: "npc" for n in "abc"}, player_entity_id="p", universe_system_prompt="",
                          global_lore="", save_id="s", turn_id=1, combined_intents_text=SHORTCUTS["ending"])
    assert fate_of(ctx) == ""


def test_a_hardcore_death_is_seen_again_when_the_game_is_reopened(game):  # noqa: F811
    with closing(sqlite3.connect(game[0])) as conn, conn:
        conn.execute("INSERT INTO Event_Log (save_id, turn_id, event_type, target_entity, payload) VALUES (?, 1, 'rule_trigger', 'player', ?)",
                     (game[1], json.dumps({"type": "trigger_event", "event": "Player_Death"})))
    session = _play(game, Narrator([]))
    session._mode = "Hardcore"
    assert session.get_state_snapshot()["hardcore_death"]


def test_a_number_is_not_corrected_into_a_word(game):  # noqa: F811
    from axiom.saves import SaveError, apply_correction

    with pytest.raises(SaveError, match="abc"):
        apply_correction(*game, {"entities": {"player": {"Coin": "abc"}}})
    apply_correction(*game, {"entities": {"player": {"Coin": "12.5"}}})


def test_a_game_opened_without_its_mode_keeps_it(game):  # noqa: F811
    from axiom.session import Session

    with closing(sqlite3.connect(game[0])) as conn, conn:
        conn.execute("UPDATE Saves SET difficulty = 'Hardcore'")
    assert Session(*game).get_state_snapshot()["hardcore_death"] is False
    assert "hardcore_death" not in Session(*game, mode="Normal").get_state_snapshot()
