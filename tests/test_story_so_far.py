"""The story so far: no turn is skipped, a rewind goes back to the older text, the narrator reads it."""

from __future__ import annotations

import re
from types import SimpleNamespace

import pytest

from axiom.backends.base import LLMResponse
from axiom.checkpoint import CheckpointManager
from axiom.config import AppConfig
from axiom.db_helpers import create_new_save
from axiom.events import EventSourcer
from axiom.schema import create_universe_db
from mods.axiom.living_memory import living_memory as lm
from mods.axiom.living_memory.facts import Fact, get_facts, insert_facts
from mods.axiom.living_memory.recall import facts_about, recall_lines
from mods.axiom.living_memory.story import get_story, put_story


class _Reader:
    """Gives one fact per turn it is shown, and a story made of the turn numbers."""

    def __init__(self) -> None:
        self.fail = False
        self.asked_facts: list[list[int]] = []

    def complete(self, messages, **kwargs):
        if self.fail:
            raise ConnectionError("down")
        text = messages[1]["content"]
        turns = [int(n) for n in re.findall(r"Event (\d+)\.", text)]
        if kwargs.get("response_format") == "json":
            self.asked_facts.append(turns)
            return LLMResponse(narrative_text='{"facts": [%s]}' % ", ".join(
                '{"turn": %d, "statement": "Event %d happened"}' % (n, n) for n in turns))
        return LLMResponse(narrative_text="Told: " + " ".join(f"Event {n}." for n in turns))


@pytest.fixture
def game(tmp_path):
    db = str(tmp_path / "u.db")
    create_universe_db(db)
    save_id = create_new_save(db, "Aria", "Normal")
    for turn in range(1, 21):
        EventSourcer(db).append_event(save_id, turn, "narrative_text", "world", {"text": f"Event {turn}."})
    return db, save_id


def _read(db, save_id, up_to, llm):
    lm.LivingMemoryAccumulator().spawn_distillation(db, save_id, up_to, cfg=AppConfig(), llm=llm, run_async=False)


def test_no_turn_is_skipped_when_the_reading_is_late(game):
    db, save_id = game
    llm = _Reader()
    _read(db, save_id, 5, llm)
    llm.fail = True
    _read(db, save_id, 10, llm)
    assert get_story(db, save_id)[0] == 5
    llm.fail = False
    _read(db, save_id, 20, llm)
    assert {f.turn_id for f in get_facts(db, save_id)} == set(range(1, 21))
    assert get_story(db, save_id) == (20, "Told: " + " ".join(f"Event {n}." for n in range(1, 21)))


def test_a_rewind_goes_back_to_the_older_story(game):
    db, save_id = game
    llm = _Reader()
    for turn in (5, 10):
        _read(db, save_id, turn, llm)
    CheckpointManager(db).rewind(save_id, 8)
    assert get_story(db, save_id)[0] == 5
    _read(db, save_id, 8, llm)
    assert get_story(db, save_id)[0] == 8
    assert llm.asked_facts == [[1, 2, 3, 4, 5], [6, 7, 8, 9, 10]]  # facts of 6 to 8 were kept
    assert len(get_facts(db, save_id)) == 8


def test_the_narrator_reads_the_story_and_the_facts_older_than_the_conversation(game):
    db, save_id = game
    insert_facts(db, save_id, 2, [Fact(statement="La corde est sous la dalle."), Fact(statement="Ma sœur est Ann.")])
    insert_facts(db, save_id, 19, [Fact(statement="La corde pend au mur.")])
    put_story(db, save_id, 15, "Once\nupon a time.")
    ctx = SimpleNamespace(
        db_path=db, save_id=save_id, turn_id=21, local_character_names=[], combined_intents_text="Où est ma corde ?",
        history=[{"role": "user", "content": "x"}, {"role": "assistant", "content": "Personne ne parle de ma sœur."}] * 12,
    )
    lines = recall_lines(ctx, AppConfig(memory_mode="living"))
    assert lines[0].endswith("Once upon a time.")
    assert lines[1:] == ["Known fact: La corde est sous la dalle.", "Known fact: Ma sœur est Ann."]
    assert facts_about(db, save_id, 20, "la soeur", 5) == ["Ma sœur est Ann."]
