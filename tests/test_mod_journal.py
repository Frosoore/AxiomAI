"""Typed events of a mod and their reducers (TICKET-132, DOC §10.2 policy `events`)."""

from __future__ import annotations

import pytest

from axiom.checkpoint import CheckpointManager
from axiom.db_helpers import create_new_save
from axiom.events import EventSourcer
from axiom.kernel.journal import ModJournal
from axiom.kernel.kv_store import ModStore
from axiom.saves import fork_save
from axiom.schema import create_universe_db, get_connection
from axiom.turn_batch import TurnWriteBatch


class _Turn:
    is_regeneration = False

    def __init__(self, db_path, save_id, step):
        self.db_path, self.save_id, self.step_id = db_path, save_id, step
        self.write_batch = TurnWriteBatch()

    @property
    def state_turn_id(self):
        return self.step_id - 1 if self.is_regeneration else self.step_id

    def commit(self):
        with get_connection(self.db_path) as conn:
            self.write_batch.commit_all(conn, self.save_id, self.step_id)


@pytest.fixture
def game(tmp_path):
    db = str(tmp_path / "u.db")
    create_universe_db(db)
    return db, create_new_save(db, "Aria", "Normal")


@pytest.fixture
def journal():
    j = ModJournal("a.b")
    j.register_reducer("gold", lambda total, e: total + e["payload"]["n"], 0)
    j.register_reducer("log", lambda seen, e: seen + [(e["type"], e["step"], e["target"])], [])
    return j


def _play(journal, game, step, n):
    turn = _Turn(*game, step)
    journal.emit(turn, "gain", {"n": n}, target="aria")
    turn.commit()
    return turn


def test_state_follows_the_turn(game, journal):
    turn = _Turn(*game, 1)
    journal.emit(turn, "gain", {"n": 5})
    assert journal.state(turn, "gold") == 5  # staged, not written yet
    assert journal.state_at(*game, "gold") == 0
    turn.commit()
    assert journal.state(turn, "gold") == 5 == journal.state_at(*game, "gold")  # counted once
    _play(journal, game, 2, 7)
    assert journal.state_at(*game, "gold") == 12 and journal.state_at(*game, "gold", at_step=1) == 5
    assert journal.state_at(*game, "log") == [("gain", 1, "system"), ("gain", 2, "aria")]
    assert {e["event_type"] for e in EventSourcer(game[0]).get_events(game[1])} == {"mod.a.b.gain"}


def test_rewind_and_fork_without_code_in_the_mod(game, journal):
    for step in (1, 2, 3):
        _play(journal, game, step, 10)
    assert journal.state_at(*game, "gold") == 30
    fork = fork_save(game[0], game[1], at_turn=2)
    fork_db, fork_id = (fork["db_path"], fork["save_id"]) if isinstance(fork, dict) else (game[0], fork)
    CheckpointManager(game[0]).rewind(game[1], 1)
    assert journal.state_at(*game, "gold") == 10
    _play(journal, game, 2, 1)
    _play(journal, game, 3, 1)
    assert journal.state_at(*game, "gold") == 12  # same number of events as before the rewind
    assert journal.state_at(fork_db, fork_id, "gold") == 20


def test_a_returned_state_can_be_changed_without_harm(game, journal):
    _play(journal, game, 1, 1)
    journal.state_at(*game, "log").append("mine")
    assert len(journal.state_at(*game, "log")) == 1
    assert journal._reducers["log"][1] == []


def test_rewriting_a_past_turn_reads_the_state_of_that_time(game, journal):
    store = ModStore("a.b")
    for step in (1, 2, 3):
        turn = _play(journal, game, step, 10)
        store.set_at(*game, "hunger", step, step=step)
    turn = _Turn(*game, 2)
    assert store.get(turn, "hunger") == 3
    turn.is_regeneration = True
    assert store.get(turn, "hunger") == 1 and journal.state(turn, "gold") == 10


def test_names(game, journal):
    _play(ModJournal("x.y"), game, 1, 1)
    longer = ModJournal("a.b.c")
    longer.register_reducer("n", lambda n, e: n + 1, 0)
    longer.emit_at(*game, "x", step=1)
    assert longer.state_at(*game, "n") == 1 and journal.state_at(*game, "log") == []
    with pytest.raises(ValueError, match="simple name"):
        journal.emit_at(*game, "x.y", step=1)
    with pytest.raises(KeyError, match="No reducer 'silver'"):
        journal.state_at(*game, "silver")


@pytest.mark.parametrize("payload", ["text", "123", 5, [1, "a"], None, {"t": (1, 2)}])
def test_any_json_payload_reads_the_same_before_and_after_the_commit(game, payload):
    j = ModJournal("p.q")
    j.register_reducer("all", lambda seen, e: seen + [e["payload"]], [])
    turn = _Turn(*game, 1)
    j.emit(turn, "said", payload)
    before = j.state(turn, "all")
    turn.commit()
    assert j.state_at(*game, "all") == before
    if payload == "123":
        assert before == ["123"]


def test_an_edited_or_restored_save_is_read_again(game, journal):
    _play(journal, game, 1, 1)
    assert journal.state_at(*game, "gold") == 1
    with get_connection(game[0]) as conn:
        conn.execute("UPDATE Event_Log SET payload = '{\"n\": 99}' WHERE event_type = 'mod.a.b.gain';")
        conn.commit()
    assert journal.state_at(*game, "gold") == 99
