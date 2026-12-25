"""Mods that break the game on purpose, in a real game: the turn is saved, the next ones are
played, the right mod is turned off and no other one is blamed."""

import json
import sys

import pytest

from axiom.cli.play import play_loop
from axiom.schema import get_connection
from axiom.saves import fork_save
from axiom.storage_registry import CORE_STORAGE_REGISTRY, StoragePolicy, TableStorageSpec
from tests.test_turn_changes import play  # noqa: F401  (fixture)

BAD = "test.bad"
AFTER = "axiom.step:after_step"


@pytest.fixture
def sabotage(play):  # noqa: F811
    """sabotage(hook, function): the hook of a mod named test.bad."""
    registry = play.session.kernel_registry

    def add(hook, func):
        registry.add_hook(hook, BAD, func)
        return registry

    yield add
    registry.purge_mod(BAD)


def _goes_on(play, registry, stopped=(BAD,)):  # noqa: F811
    play("The hero spends a coin.", [("player", "Coin", -1)])
    assert set(registry.get_faulted_mods()) == set(stopped)
    assert play.stat("Coin") == "49" and play.result.narrative_text.strip().startswith("The hero")
    play("The hero spends another.", [("player", "Coin", -1)])
    assert play.stat("Coin") == "48"
    session = play.session
    copy = fork_save(session.db_path, session._save_id, at_turn=1)
    session.get_state_snapshot()
    session.rewind(1)
    assert copy and play.stat("Coin") == "49"
    assert set(registry.get_faulted_mods()) == set(stopped)


def test_a_plain_text_event_is_kept_and_read(play, sabotage):  # noqa: F811
    registry = sabotage(AFTER, lambda t: t.write_batch.stage_event("note", "bonjour"))
    _goes_on(play, registry, stopped=())


def test_a_game_already_damaged_opens(play):  # noqa: F811
    play("The hero waits.")
    with get_connection(play.session.db_path) as conn:
        conn.execute("INSERT INTO Event_Log (save_id, turn_id, event_type, target_entity, payload) "
                     "VALUES (?, 1, 'note', 'system', 'bonjour');", (play.session._save_id,))
        conn.commit()
    play("The hero spends a coin.", [("player", "Coin", -1)])
    play.session.rewind(1)
    assert play.stat("Coin") == "50"


def _put(name, value):
    return lambda turn: setattr(turn, name, value)


@pytest.mark.parametrize("name,value", [
    ("narrative_text", 42), ("narrative_text", ""), ("narrative_text", "\ud83d"), ("all_stats", None),
    ("elapsed_minutes", "trente"), ("elapsed_minutes", 10 ** 30), ("elapsed_minutes", float("nan")), ("write_batch", None),
])
@pytest.mark.parametrize("hook", [AFTER, "axiom.step:response_parsed"])
def test_a_shared_value_that_makes_no_sense(play, sabotage, hook, name, value):  # noqa: F811
    _goes_on(play, sabotage(hook, _put(name, value)))


def _bad_table(conn, _save, _turn):
    conn.execute("INSERT INTO No_Such_Table VALUES (1);")


@pytest.mark.parametrize("stage", [
    lambda b: b.stage_op(_bad_table),
    lambda b: b.stage_op(lambda *_: sys.exit()),
    lambda b: b.stage_event("stat_change", {"entity_id": "player", "stat_key": "Coin", "delta": "five"}),
    lambda b: b.stage_event("stat_change", "player"),
    lambda b: b.stage_event(["note"], {}),
    lambda b: b.events.append(("too", "short")),
])
def test_a_write_that_fails_names_its_mod_and_drops_the_rest_of_it(play, sabotage, stage):  # noqa: F811
    def hook(turn):
        turn.write_batch.stage_event("stat_change", {"entity_id": "player", "stat_key": "Coin", "delta": -30})
        stage(turn.write_batch)

    _goes_on(play, sabotage(AFTER, hook))


def test_nothing_of_a_hook_that_crashes_is_kept(play, sabotage):  # noqa: F811
    def hook(turn):
        turn.write_batch.stage_event("stat_change", {"entity_id": "player", "stat_key": "Coin", "delta": -30})
        turn.elapsed_minutes = 999
        raise RuntimeError("half done")

    registry = sabotage(AFTER, hook)
    play("The hero waits.")
    assert play.stat("Coin") == "50" and play.result.elapsed_minutes == 5
    assert set(registry.get_faulted_mods()) == {BAD}


@pytest.mark.parametrize("told", [["a", "list"], 12, "\ud83d"])
def test_a_text_filter_that_returns_nonsense(play, told):  # noqa: F811
    registry = play.session.kernel_registry
    registry.add_to_slot("axiom.turn:final_text_filter", BAD, lambda text: told)
    try:
        _goes_on(play, registry)
    finally:
        registry.purge_mod(BAD)


@pytest.fixture
def storage(play):  # noqa: F811
    def crash(*_a, **_k):
        raise RuntimeError("broken storage")

    def add(**handlers):
        spec = TableStorageSpec("Bad_Table", StoragePolicy.CUSTOM, owner=BAD, **{k: crash for k in handlers})
        CORE_STORAGE_REGISTRY.append(spec)
        return spec

    before = list(CORE_STORAGE_REGISTRY)
    yield add
    CORE_STORAGE_REGISTRY[:] = before


def test_a_broken_storage_does_not_stop_the_turns(play, storage):  # noqa: F811
    storage(custom_snapshot=True)
    play("The hero spends a coin.", [("player", "Coin", -1)])
    assert play.stat("Coin") == "49"


def test_a_broken_storage_is_named_when_the_game_cannot_go_back(play, storage):  # noqa: F811
    play("The hero spends a coin.", [("player", "Coin", -1)])
    storage(custom_rewind=True, custom_fork=True)
    with pytest.raises(RuntimeError, match=BAD):
        play.session.rewind(0)
    assert play.stat("Coin") == "49"
    with pytest.raises(RuntimeError, match=BAD):
        fork_save(play.session.db_path, play.session._save_id, at_turn=1)


def test_a_migration_that_crashes_stops_its_mod_only(play, monkeypatch):  # noqa: F811
    from types import SimpleNamespace

    from axiom import schema, storage_registry
    done = []

    def migrate(_db, mod_id, *_a):
        if mod_id == BAD:
            raise RuntimeError("no")
        done.append(mod_id)

    monkeypatch.setattr(schema, "apply_mod_migrations", migrate)
    monkeypatch.setattr(storage_registry, "get_registered_mod_migrations", lambda: [
        SimpleNamespace(mod_id=m, target_version=1, migrations={}) for m in (BAD, "test.good")])
    assert storage_registry.apply_registered_mod_migrations(play.session.db_path) == ["test.good"] == done


def test_a_full_disk_is_nobodys_fault(play, sabotage):  # noqa: F811
    import sqlite3

    def full(*_a):
        err = sqlite3.OperationalError("database or disk is full")
        err.sqlite_errorcode = sqlite3.SQLITE_FULL
        raise err

    registry = sabotage(AFTER, lambda t: t.write_batch.stage_op(full))
    with pytest.raises(sqlite3.OperationalError):
        play("The hero waits.")
    assert not registry.get_faulted_mods() and play.session.turn_id == 0


def test_the_terminal_says_that_a_mod_stopped(play, sabotage):  # noqa: F811
    import io

    from axiom.kernel.loader import take_stopped_mods
    take_stopped_mods()
    sabotage(AFTER, _put("narrative_text", 42))
    play("The hero waits.")
    out, err, lines = io.StringIO(), io.StringIO(), iter(["I wait", "/quit"])
    play.session._llm.responses.extend(play.session._llm.responses * 3)
    play_loop(play.session, read=lambda _p="": next(lines), out=out, err=err)
    assert BAD in err.getvalue() and "stopped" in err.getvalue()
    assert json.dumps(err.getvalue()).count("had a problem") == 1
