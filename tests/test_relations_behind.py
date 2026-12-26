"""What the characters do about the player while they are apart (mods/axiom.relations/behind.py)."""

import time

import pytest

from axiom.character_notes import character_notes
from axiom.saves import fork_save
from axiom.testing.golden_harness import ScriptedTurnResponse
from mods.axiom.relations import behind
from tests.test_turn_changes import play  # noqa: F401  (fixture)

ACT = {"act": "Calder told the watch.", "sign": "A guard stares at the hero."}


@pytest.fixture
def tell(play, monkeypatch):  # noqa: F811
    """tell(entries, minutes): a turn; what is decided behind the player's back is in ``tell.answer``."""
    monkeypatch.setattr("mods.axiom.relations.behind.option_value", lambda *_a: True)  # off with a local AI
    session = play.session
    llm, seen = session._llm, []
    llm_class, journal = type(llm), session.kernel_registry.get_service("relations")._ctx.journal

    def turn(entries=(), minutes=5):
        answer = ScriptedTurnResponse(["The rain falls."], {
            "state_changes": [], "inventory_changes": [], "elapsed_minutes": minutes, "relations": list(entries)})
        llm.__init__([answer, answer])

        def complete(messages, *a, **k):
            if "out of the player's sight" not in messages[0]["content"]:
                seen.append(messages)
                return llm_class.complete(llm, messages, *a, **k)
            turn.requests.append(messages[1]["content"])
            if isinstance(turn.answer, Exception):
                raise turn.answer
            return type("Answer", (), {"tool_call": turn.answer, "narrative_text": ""})()

        llm.complete = complete
        llm.stream_tokens = lambda m, *a, **k: (seen.append(m), llm_class.stream_tokens(llm, m, *a, **k))[1]
        del seen[:]
        session.take_turn("I act")
        until = time.monotonic() + 5
        while time.monotonic() < until and any(j.is_alive() for j in session.kernel_registry.get_service("relations")._ctx._jobs):
            time.sleep(0.01)
        return acts()

    def acts(save=None):
        return journal.state_at(session.db_path, save or session.save_id, "acts").get("player", {}).get("of", {})

    turn.requests, turn.answer, turn.acts, turn.session = [], ACT, acts, session
    turn.asked = lambda: "\n".join(m["content"] for m in seen[0])
    return turn


def _said(who, change, why="burnt the shop down"):
    return {"entity_id": who, "change": change, "why": why}


def test_a_grudge_acts_then_comes_back_once(tell):
    assert tell([_said("calder_veyran", "much_worse")]) == {} and not tell.requests  # no time yet
    act = tell(minutes=90)["calder_veyran"]
    assert (act["act"], act["good"], act["back"]) == (ACT["act"], False, None)
    assert "burnt the shop down (wrong, never to be forgotten)" in tell.requests[0]
    session = tell.session
    assert ACT["act"] not in str(character_notes(session.db_path, session.save_id))  # a surprise
    assert ACT["act"] not in str(session.turn_changes())
    tell()
    assert "BEHIND THE PLAYER'S BACK" in tell.asked() and ACT["sign"] in tell.asked()
    tell([_said("calder_veyran", "came_back", "the guard"), _said("calder_veyran", "worse", "laughed at the guard")])
    assert tell.acts()["calder_veyran"]["back"] == 4
    tell()
    assert "BEHIND THE PLAYER'S BACK" not in tell.asked()
    assert f"which the player has met: {ACT['act']}" in tell.asked()
    assert f"→ {ACT['sign']}" in character_notes(session.db_path, session.save_id)["calder_veyran"][0]["detail"]
    assert len(tell.requests) == 1

    copy = fork_save(session.db_path, session.save_id, at_turn=3)
    assert tell.acts(copy)["calder_veyran"]["back"] is None
    session.rewind(3)
    assert tell.acts()["calder_veyran"]["back"] is None
    session.rewind(1)
    assert tell.acts() == {}


def test_who_is_here_acts_only_when_time_jumps(tell):
    tell([_said("maela", "much_better", "saved her life")])
    tell(minutes=70)
    assert not tell.requests
    assert tell(minutes=480)["maela"]["good"] is True


def test_a_small_feeling_does_nothing(tell):
    tell([_said("calder_veyran", "worse")])
    tell(minutes=600)
    assert not tell.requests


@pytest.mark.parametrize("answer", [RuntimeError("no network"), {"act": ""}, {"act": 3, "sign": []}, {}])
def test_a_request_that_gives_nothing_is_not_sent_at_every_turn(tell, answer):
    tell.answer = answer
    tell([_said("calder_veyran", "much_worse")])
    tell(minutes=90)
    tell(minutes=90)
    assert len(tell.requests) == 1 and tell.acts() == {}
    assert not tell.session.kernel_registry.get_faulted_mods()
    tell(minutes=400)
    assert len(tell.requests) == 2


def test_turned_off_in_the_options(tell, monkeypatch):
    monkeypatch.setattr(behind, "option_value", lambda name, normal: False if name == behind.OPTION else normal)
    tell([_said("calder_veyran", "much_worse")])
    tell(minutes=600)
    assert not tell.requests


def test_the_narrator_is_pressed_then_left_alone():
    opinion = {"calder": {"score": -30, "why": [{"points": -30}]}}
    acts = {"of": {"calder": {**ACT, "good": False, "turn": 1, "minute": 0, "back": None, "before": []}}}
    ctx = type("Ctx", (), {"id_to_name": {}, "turn_id": 3})()
    assert "waited long enough" not in behind.told_section(acts["of"], ctx)
    ctx.turn_id = 6
    assert "waited long enough" in behind.told_section(acts["of"], ctx)
    assert behind.waiting(acts, opinion, 16) and not behind.waiting(acts, opinion, 17)
    assert not behind.waiting(acts, {"calder": {"score": 30, "why": [{"points": 30}]}}, 6)  # its reason was taken back
