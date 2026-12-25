"""What the characters think of the player (mod axiom.relations)."""

import json
from pathlib import Path

import pytest

from axiom.character_notes import character_notes
from axiom.saves import fork_save
from axiom.testing.golden_harness import ScriptedTurnResponse
from mods.axiom.relations.main import LEVELS, _points, _same, keep_opinions, level, reasons
from tests.test_turn_changes import play  # noqa: F401  (fixture)


@pytest.fixture
def tell(play):  # noqa: F811
    """tell(entries): a turn whose records say who changed their mind."""
    session, seen = play.session, []
    llm = session._llm
    llm_class = type(llm)

    def turn(entries, action="I act", told="The rain falls."):
        answer = ScriptedTurnResponse([told], {
            "state_changes": [], "inventory_changes": [], "elapsed_minutes": 5, "relations": entries})
        llm.__init__([answer, answer])
        stream, complete = llm_class.stream_tokens, llm_class.complete
        llm.stream_tokens = lambda m, *a, **k: (seen.append(m), stream(llm, m, *a, **k))[1]
        llm.complete = lambda m, *a, **k: (seen.append(m), complete(llm, m, *a, **k))[1]
        del seen[:]
        session.take_turn(action)
        return opinions()

    def opinions(turn_id=None, save=None):
        service = session.kernel_registry.get_service("relations")
        return {k: v["score"] for k, v in service.opinions(session.db_path, save or session.save_id, turn_id=turn_id).items()}

    turn.session, turn.seen, turn.opinions, turn.play = session, seen, opinions, play
    turn.asked = lambda: "\n".join(m["content"] for m in seen[0])
    return turn


def _said(who, change, why):
    return {"entity_id": who, "change": change, "why": why}


def test_an_opinion_is_kept_told_again_and_follows_the_game(tell):
    assert "WHAT THEY THINK of the player" not in tell.asked() if tell.seen else True
    assert tell([_said("Maela", "better", "paid her debt")]) == {"maela": 10}
    assert "WHAT THEY THINK of the player, from" not in tell.asked()
    tell([_said("maela", "much_worse", "robbed the till")])
    assert "Maela (maela) likes them: paid her debt" in tell.asked()
    assert tell.opinions() == {"maela": -20}
    session = tell.session
    copy = fork_save(session.db_path, session.save_id, at_turn=1)
    assert tell.opinions(save=copy) == tell.opinions(turn_id=1) == {"maela": 10}
    session.rewind(1)
    assert tell.opinions() == {"maela": 10}
    session.rewind(0)
    assert tell.opinions() == {}


def test_of_two_opinions_of_one_character_the_first_counts(tell):
    assert tell([_said("maela", "much_worse", "robbed her"), _said("maela", "better", "smiled")]) == {"maela": -30}


def test_what_makes_no_sense_is_left_out(tell):
    for value in (None, "maela", {"maela": 1}, [None, 3, {}, _said("player", "better", "x y z"), _said("maela", "better", ""),
                                               _said("maela", "sideways", "x"), _said("", "better", "x"), _said("maela", None, "x")]):
        assert tell(value) == {}
    assert not tell.session.kernel_registry.get_faulted_mods()
    assert [_points(v) for v in ("Much better", "worse", -2, 1, 500, True, float("nan"), [])] == [30, -10, -20, 10, 30, 0, 0, 0]


def test_the_same_reason_counts_once(tell):
    tell([_said("maela", "better", "a payé la dette de Maela"), _said("maela", "better", "a souri")])
    assert tell([_said("maela", "better", "a payé toute la dette")]) == {"maela": 10}
    assert tell([_said("maela", "better", "a sauvé son frère Joss")]) == {"maela": 20}
    assert not _same("a sauvé Joss", "a menti")


def test_who_is_elsewhere_is_told_only_for_a_strong_feeling(tell):
    tell([_said("calder_veyran", "worse", "haggled badly")])
    tell([])
    assert "Calder" not in tell.asked().split("WHAT THEY THINK of the player, from")[-1] or "WHAT THEY THINK of the player, from" not in tell.asked()
    tell([_said("calder_veyran", "much_worse", "burnt the shop down")])
    tell([])
    assert "holds a grudge against them: burnt the shop down" in tell.asked()  # the strongest reason is enough from afar


def test_a_character_the_story_invents_keeps_an_opinion(tell):
    assert tell([_said("Old Tom", "better", "shared bread")]) == {"old_tom": 10}


def test_one_click_undoes_an_opinion(tell):
    tell([_said("maela", "much_worse", "robbed the till")])
    change = next(c for c in tell.session.turn_changes() if c["kind"] == "relation")
    assert (change["entity_name"], change["text"]) == ("Maela", "✖ robbed the till")
    tell.session.set_change_counted(change["id"], False)
    assert tell.opinions() == {}
    tell.session.set_change_counted(change["id"], True)
    assert tell.opinions() == {"maela": -30}


def test_it_is_on_the_card_of_the_character(tell, qtbot):
    from PySide6.QtWidgets import QLabel

    from mods.axiom.ui.qt.ui.constants_sidebar import ConstantsSidebar
    from workers.db_tasks import _only_met

    tell([_said("maela", "much_better", "saved her life")])
    session = tell.session
    note = character_notes(session.db_path, session.save_id)["maela"][0]
    assert (note["detail"], note["tone"]) == ("+ saved her life", "good")
    everyone = session.get_state_snapshot()["entities"]
    assert next(e for e in everyone if e["entity_id"] == "maela")["notes"] == [note]
    snaps = _only_met(session.db_path, session.save_id, [
        {"entity_id": e["entity_id"], "name": e["name"], "entity_type": e["entity_type"], "stats": e["stats"]} for e in everyone])
    card = ConstantsSidebar._card(next(s for s in snaps if s["entity_id"] == "maela"))
    qtbot.addWidget(card)
    assert note["text"] in [w.text() for w in card.findChildren(QLabel)]


def test_a_note_that_crashes_stops_its_mod_only(tell):
    registry = tell.session.kernel_registry
    tell([_said("maela", "better", "paid her debt")])
    registry.add_to_slot("axiom.world:character_notes", "test.bad", lambda *_a: 1 / 0)
    assert "maela" in character_notes(tell.session.db_path, tell.session.save_id)
    assert set(registry.get_faulted_mods()) == {"test.bad"}


def test_long_games_keep_the_reasons_that_matter():
    state: dict = {}
    for turn in range(1, 40):
        points = 30 if turn == 2 else 10 if turn % 2 else -10
        state = keep_opinions(state, {"type": "opinion", "target": "a", "step": turn, "payload": {
            "player": "p", "points": points, "why": f"r{turn}"}})
    kept = state["p"]["a"]
    assert len(kept["why"]) == 12 and [w["text"] for w in reasons(kept)] == ["r2", "r38", "r39"]
    assert [LEVELS[level(s)][1] for s in (-100, -60, -20, -10, 0, 10, 30, 100)] == [
        "hates", "resents", "wary", "wary", "neutral", "likes", "trusts", "devoted"]


def test_every_level_is_translated():
    for file in Path("mods/axiom.relations/locales").glob("*.json"):
        assert {f"relation_{key}" for _s, key, _t in LEVELS} <= set(json.loads(file.read_text(encoding="utf-8")))


def test_the_second_reading_adds_but_never_forgives():
    from types import SimpleNamespace

    from mods.axiom.turn.data_check import check_data_block

    asked = []
    answer = {"seen": {"minds": "Brask"}, "relations": [_said("maela", "better", "x"), _said("brask", "worse", "saw the theft")]}
    llm = SimpleNamespace(complete=lambda m, **_k: (asked.append(m), SimpleNamespace(tool_call=json.loads(json.dumps(answer))))[1])
    ctx = SimpleNamespace(
        relevant_stats={}, id_to_type={}, id_to_name={}, player_entity_id="player", stat_definitions={}, spatial_context={},
        check_sections=[], history=[], intents={"player": "I steal"}, user_input="", narrative_text="She sees.", check_schema="",
        tool_call_schema="", checked_fields=["relations"], all_stats={},
        check_options={"relations": {"only_adds": True, "ask": ("minds", "who changed")}})
    theft = _said("maela", "much_worse", "tried to rob her")
    assert check_data_block(llm, ctx, {"relations": [theft]})["relations"] == [theft, *answer["relations"]]  # the first one counts
    assert '"minds", who changed;' in asked[0][-1]["content"] and '"minds": "..."' in asked[0][-1]["content"]


def test_the_terminal_shows_and_corrects_it(tell):
    import io

    from axiom.cli.play import play_loop

    tell([_said("maela", "worse", "robbed the till")])
    out, err, lines = io.StringIO(), io.StringIO(), iter(["/changes", "/undo 9", "/undo 1", "/stats", "/undo 1", "/stats", "I wait", "/quit"])
    play_loop(tell.session, player_id="player", read=lambda _p="": next(lines), out=out, err=err)
    said = out.getvalue()
    assert "1. Maela: ✖ robbed the till\n" in said and "robbed the till  (not counted)" in said and "Usage: /undo" in err.getvalue()
    assert said.count("    − robbed the till") == 1


def test_giving_back_what_was_stolen_counts(tell):
    tell([_said("maela", "worse", "stole the purse of Maela")])
    assert tell([_said("maela", "better", "gave back the purse of Maela")]) == {"maela": 0}
    tell([_said("maela", "worse", "stole the purse")])
    assert tell([_said("maela", "much_worse", "stole the purse again and beat her")]) == {"maela": -30}
    tell([{"entity_id": "maela", "change": float("inf"), "why": "x"}])
    assert not tell.session.kernel_registry.get_faulted_mods()


def test_the_opinion_of_an_invented_character_can_be_taken_back(tell):
    tell([_said("Old Tom", "worse", "broke the jar")])
    [change] = [c for c in tell.session.turn_changes() if c["kind"] == "relation"]
    tell.session.set_change_counted(change["id"], False)
    assert tell.opinions() == {}
