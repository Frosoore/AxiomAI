"""Companion mode is a mod (TICKET-145): the kernel only collects the actions mods add."""

from __future__ import annotations

import pytest

from axiom.config import AppConfig
from axiom.db_helpers import create_new_save
from axiom.events import EventSourcer
from axiom.kernel.context import ModContext
from axiom.kernel.loader import bootstrap_all_mods
from axiom.kernel.registry import KernelRegistry
from axiom.schema import create_universe_db, get_connection
from axiom.session import Session
from tests.test_turn_pipeline_b2 import _ScriptLLM


class _HeroLLM:
    def __init__(self, answer: str | Exception) -> None:
        self.answer = answer
        self.calls = 0

    def complete(self, messages, **kwargs):
        self.calls += 1
        if isinstance(self.answer, Exception):
            raise self.answer
        from axiom.backends.base import LLMResponse
        return LLMResponse(narrative_text=self.answer)


@pytest.fixture
def save(tmp_path):
    path = str(tmp_path / "u.db")
    create_universe_db(path)
    save_id = create_new_save(path, player_name="Aria", difficulty="Companion")
    with get_connection(path) as conn:
        conn.execute(
            "INSERT INTO Entities (entity_id, name, entity_type, description, is_active) "
            "VALUES ('kael', 'Kael', 'npc', 'A bold knight', 1);"
        )
        conn.commit()
    return path, save_id


def _session(save, hero_llm, *, mode="Companion", off=()):
    config = AppConfig(mod_settings={mid: {"enabled": False} for mid in off})
    registry = bootstrap_all_mods(KernelRegistry(), config)
    return Session(save[0], save[1], llm=_ScriptLLM(), hero_llm=hero_llm, mode=mode, kernel_registry=registry)


def _events(save, kind):
    return [e for e in EventSourcer(save[0]).get_events(save[1]) if e["event_type"] == kind]


def test_the_hero_acts_in_the_same_turn(save):
    seen, status = [], []
    session = _session(save, _HeroLLM(" I draw my sword. "))
    session.take_turn("I open the gate.", on_hero_decision=seen.append, on_status=status.append)
    assert seen == ["I draw my sword."]
    assert any("Consulting" in s for s in status)
    (intent,) = _events(save, "hero_intent")
    assert intent["target_entity"] == "kael" and intent["payload"]["text"] == "I draw my sword."


@pytest.mark.parametrize("mode, off", [("Normal", ()), ("Companion", ("axiom.companion",))])
def test_no_hero_outside_the_mode_or_without_the_mod(save, mode, off):
    hero = _HeroLLM("I act.")
    session = _session(save, hero, mode=mode, off=off)
    assert session.take_turn("I wait.").narrative_text
    assert hero.calls == 0 and not _events(save, "hero_intent")


def test_a_failing_hero_llm_stops_the_turn_before_any_write(save):
    session = _session(save, _HeroLLM(ConnectionError("hero LLM down")))
    turn = session.turn_id
    with pytest.raises(ConnectionError, match="hero LLM down"):
        session.take_turn("I wait.")
    assert session.turn_id == turn and not _events(save, "user_input")
    assert session.kernel_registry.is_mod_active("axiom.companion")


def test_any_mod_can_play_a_character(save):
    session = _session(save, None, mode="Normal")
    ModContext("someone.pet", session.kernel_registry).register_hook(
        "axiom.kernel:collect_intents", lambda step: step.intents.update(kael="I bark."))
    session.take_turn("I wait.")
    assert {e["target_entity"] for e in _events(save, "user_input")} >= {"kael"}


def test_a_bug_in_collect_intents_turns_the_mod_off_not_the_game(save):
    session = _session(save, None, mode="Normal")
    pet = ModContext("someone.pet", session.kernel_registry)

    def collect(step):
        assert pet.store.get(step, "mood", "calm") == "calm"  # readable before the turn
        step.intents["kael"] = 1 / 0

    pet.register_hook("axiom.kernel:collect_intents", collect)
    assert session.take_turn("I wait.").narrative_text
    assert not session.kernel_registry.has_hook("axiom.kernel:collect_intents") or \
        "someone.pet" in session.kernel_registry._faulted
