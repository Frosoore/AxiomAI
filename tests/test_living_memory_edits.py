"""Living memory follows a text edited or regenerated after its turn was read."""

from __future__ import annotations

import json

import pytest

from axiom.config import AppConfig
from axiom.db_helpers import create_new_save
from axiom.events import EventSourcer
from axiom.schema import create_universe_db, get_connection
from mods.axiom.living_memory import living_memory as lm
from mods.axiom.living_memory.facts import Fact, get_facts, insert_facts
from mods.axiom.living_memory.observations import get_observations
from mods.axiom.living_memory.story import get_story, put_story


@pytest.fixture
def game(tmp_path):
    db = str(tmp_path / "u.db")
    create_universe_db(db)
    save_id = create_new_save(db, "Aria", "Normal")
    for turn, text in ((1, "Old one."), (2, "Two."), (3, "Three.")):
        EventSourcer(db).append_event(save_id, turn, "narrative_text", "world", {"text": text})
        insert_facts(db, save_id, turn, [Fact(statement=text)])
    return db, save_id


def _statements(db, save_id):
    return {(f.turn_id, f.statement) for f in get_facts(db, save_id)}


def test_what_was_concluded_from_the_old_text_goes_with_it(game):
    db, save_id = game
    ids = {f.turn_id: f.fact_id for f in get_facts(db, save_id)}
    with get_connection(db) as conn:
        for statement, turns in (("only", [1]), ("both", [1, 2]), ("other", [2])):
            conn.execute(
                "INSERT INTO Observations (save_id, subject, statement, sources, proof_count) VALUES (?, 'k', ?, ?, ?);",
                (save_id, statement, json.dumps([{"fact_id": ids[t], "turn_id": t} for t in turns]), len(turns)),
            )
        both, other = (conn.execute("SELECT observation_id FROM Observations WHERE statement = ?;", (s,)).fetchone()[0]
                       for s in ("both", "other"))
        for subject, source in (("a", both), ("b", other)):
            conn.execute("INSERT INTO Mental_Models (save_id, subject, summary, sources) VALUES (?, ?, 'x', ?);",
                         (save_id, subject, json.dumps([source])))
        conn.commit()
    assert lm.forget_turn(db, save_id, 1) == 1
    assert _statements(db, save_id) == {(2, "Two."), (3, "Three.")}
    assert {o.statement: (o.proof_count, o.stale) for o in get_observations(db, save_id)} == {
        "both": (1, True), "other": (1, False)}
    with get_connection(db) as conn:
        assert dict(conn.execute("SELECT subject, stale FROM Mental_Models;").fetchall()) == {"a": 1, "b": 0}


def test_an_edited_turn_is_read_again_even_an_old_one(game, monkeypatch):
    db, save_id = game
    read = []

    def extract(_llm, text, **_kw):
        read.append(text)
        if text == "New one." and len(read) == 1:
            # The player changes the text again while it is being read.
            EventSourcer(db).update_event_payload(save_id, 1, "narrative_text", {"text": "Newer one."})
            acc.turn_edited(db, save_id, 1)
        return [Fact(statement=text)]

    monkeypatch.setattr(lm, "extract_facts", extract)
    monkeypatch.setattr("mods.axiom.living_memory.story._RECENT", 0)  # an old turn
    told = []
    monkeypatch.setattr(lm, "tell_story", lambda _llm, _story, turns, **kw: told.append(
        ([t for t, _ in turns], kw["rewritten"])) or "The story.")
    put_story(db, save_id, 3, "The story.")
    acc = lm.LivingMemoryAccumulator()
    EventSourcer(db).update_event_payload(save_id, 1, "narrative_text", {"text": "New one."})
    acc.turn_edited(db, save_id, 1)
    assert (1, "Old one.") not in _statements(db, save_id)

    def run():
        acc.spawn_distillation(db, save_id, 3, cfg=AppConfig(), llm=object(), run_async=False)
        return _statements(db, save_id)

    others = {(2, "Two."), (3, "Three.")}
    assert run() == others  # facts of a text already replaced are not kept
    assert run() == others | {(1, "Newer one.")}
    run()
    assert read == ["New one.", "Newer one."]
    assert told == [([1], {1}), ([1], {1})]
    assert get_story(db, save_id) == (3, "The story.")
