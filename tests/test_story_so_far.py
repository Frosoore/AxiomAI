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


def test_a_long_passage_without_facts_is_read_again():
    from mods.axiom.living_memory.factextract import extract_facts

    asked = []

    def complete(messages, **_kwargs):
        asked.append(messages)
        return LLMResponse(narrative_text='{"facts": []}' if len(asked) == 1 else '{"facts": [{"turn": 1, "statement": "He owes ten marks"}]}')

    llm = SimpleNamespace(complete=complete)
    assert [f.statement for f in extract_facts(llm, "A long scene. " * 200)] == ["He owes ten marks"]
    assert "several scenes" in asked[1][-1]["content"]
    asked.clear()
    assert extract_facts(llm, "He nods.") == [] and len(asked) == 1


def test_only_the_parts_that_are_too_long_are_summed_up():
    from mods.axiom.living_memory.story import shorten

    text = ("### 1. L'histoire\n\nElle part.\n\n### 2. Personnages\n\n" + "Maela tient la taverne et parle beaucoup.\n" * 80
            + "\n### 3. Caché\n\nLa clé est sous la dalle.\n\n### 4. En suspens\n\n1. Rendre la clé.\n2. Revoir Brask.\n")
    answers = ['{"lines": ["%s", "- Brask"]}' % ("Maela, tavernière, " * 20)]
    llm = SimpleNamespace(complete=lambda *_a, **_k: LLMResponse(narrative_text=answers.pop()))
    short = shorten(llm, text, "French")
    assert "\n- Brask\n" in short and "parle beaucoup" not in short and not answers
    assert all(kept in short for kept in ("Elle part.", "La clé est sous la dalle.", "1. Rendre la clé.\n2. Revoir Brask."))
    for bad in ("no json", '{"lines": 3}', '{"lines": []}'):
        assert shorten(SimpleNamespace(complete=lambda *_a, **_k: LLMResponse(narrative_text=bad)), text) == text.strip()


def test_the_turns_already_summed_up_leave_the_conversation():
    from mods.axiom.turn.economy import KEPT_TURNS, last_turns

    history = [{"role": r, "content": str(i)} for i in range(18) for r in ("user", "assistant")]
    assert len(last_turns(history)) == 36  # no summary: nothing is lost
    assert len(last_turns(history, 3)) == 2 * KEPT_TURNS
    assert len(last_turns(history, 14)) == 28  # the summary is late: what it does not tell stays


def test_an_old_passage_comes_back_word_for_word(tmp_path):
    import json
    import sqlite3
    from contextlib import closing

    from axiom.schema import create_universe_db
    from mods.axiom.living_memory.recall import passages_about

    db = str(tmp_path / "u.db")
    create_universe_db(db)
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("INSERT INTO Saves (save_id, player_name, difficulty, last_updated) VALUES ('s', 'Ann', 'Normal', '2026-01-01')")
        for turn, said, told in ((1, "I tell Maela my mother feared gulls.", "*Maela nods.* \"The password is crystal.\""),
                                 (2, "I walk.", "The road is long.\n\nRain falls on the hills."), (3, "I wait.", "The password changed.")):
            for kind, text in (("user_input", said), ("narrative_text", told)):
                conn.execute("INSERT INTO Event_Log (save_id, turn_id, event_type, target_entity, payload) VALUES ('s', ?, ?, 'player', ?)",
                             (turn, kind, json.dumps({"text": text})))
    assert passages_about(db, "s", 2, "What was the password?", 4) == ['Told at turn 1: Maela nods. "The password is crystal."']
    assert "my mother feared gulls" in passages_about(db, "s", 2, "What did my mother fear?", 1)[0]
    assert passages_about(db, "s", 0, "the password", 4) == []


def test_a_story_that_the_ai_does_not_tell_keeps_its_place():
    import pytest

    from mods.axiom.living_memory.story import StoryNotTold, tell_story

    old = "1. The story\n\n" + "Ann crossed the river. " * 60
    for bad, why in (("", "stop"), ("1. The story\n\nAnn", "length"), ("I'm sorry, but I can't help with that.", "stop"), ("Ann left.", "stop")):
        llm = SimpleNamespace(complete=lambda *_a, b=bad, w=why, **_k: LLMResponse(narrative_text=b, finish_reason=w))
        with pytest.raises(StoryNotTold):
            tell_story(llm, old, [(6, "Bo came.")])


def test_words_are_found_in_every_language_and_short_ones_too():
    from mods.axiom.living_memory.recall import _closest

    for said, asked in (("銀の鍵は井戸の底にある。", "銀の鍵はどこですか？"), ("银钥匙在井底。", "银钥匙在哪里？"),
                        ("La clé est sous la pierre.", "Où est la clé ?"), ("Ключ лежит под камнем.", "Где ключ?")):
        assert _closest(["Rien.", said, "雨。"], 1, asked) == [said]
