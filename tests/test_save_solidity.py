"""A game is never lost nor left inconsistent: random sequences of turns, rewinds, copies and
universe changes, then the cases they found. No AI: the answers are drawn from a seed."""

from __future__ import annotations

import json
import random
import shutil
import sqlite3
import zipfile
from pathlib import Path

import pytest

import axiom.paths
from axiom.backends.base import LLMBackend, LLMConnectionError, LLMResponse
from axiom.compile import compile_universe
from axiom.dev import ensure_compiled
from axiom.events import EventSourcer
from axiom.package import PackageError, export_db_to_axiom, pack_universe, unpack_universe
from axiom.saves import apply_correction
from axiom.savestore import (
    SaveStoreError,
    create_save,
    list_saves,
    pack_save,
    prepare_save_for_play,
    recover_interrupted_edit,
    unpack_save,
)
from axiom.schema import get_connection
from axiom.session import Session
from axiom.testing.golden_harness import SessionStateCanonicalizer


class _RandomLLM(LLMBackend):
    def __init__(self, seed: int = 0):
        self.rng = random.Random(seed)
        self.broken = False
        self.data: dict = {}

    def draw(self) -> None:
        rng = self.rng
        item = rng.choice(["satchel", "ring", "épée 🗡️", "coin"])
        self.data = {
            "state_changes": [{"entity_id": rng.choice(["player", "maela", "nobody"]),
                               "stat_key": rng.choice(["Health", "health", "Coin"]),
                               "delta": rng.choice([-7, -1, 2, 40])}],
            "inventory_changes": [{"action": rng.choice(["add", "add", "remove"]), "item_id": item, "name": item,
                                   "quantity": 1, "holder_kind": "entity", "holder_id": "player"}],
            "modifiers": [{"entity_id": "player", "stat_key": "Health", "delta": -3, "minutes": 90}]
            if rng.random() < .3 else [],
            "elapsed_minutes": rng.choice([5, 60, 5000]),
        }

    def is_available(self):
        return True

    def complete(self, messages, **_kw):
        if self.broken:
            raise LLMConnectionError("unreachable")
        system = str(messages[0].get("content", "")).lower()
        if "timekeeper" in system or "chronological parser" in system:
            data = {"elapsed_minutes": self.data.get("elapsed_minutes", 5)}
        elif "classify" in system:
            data = {}
        else:
            return LLMResponse(narrative_text="Something happens.", tool_call=self.data, finish_reason="stop")
        return LLMResponse(narrative_text=json.dumps(data), tool_call=data, finish_reason="stop")

    def stream_tokens(self, messages, **kw):
        yield self.complete(messages, **kw).narrative_text


@pytest.fixture
def world(tmp_path: Path):
    axiom.paths.configure(data_dir=tmp_path / "data")
    try:
        src = tmp_path / "Myria"
        shutil.copytree(Path(__file__).resolve().parent.parent / "universes" / "Myria", src,
                        ignore=shutil.ignore_patterns(".axiom-cache", "*.db*"))
        yield src, compile_universe(src, force=True), tmp_path
    finally:
        axiom.paths.reset()


def _open(universe_db, save_id, llm) -> Session:
    return Session(prepare_save_for_play(universe_db, save_id), save_id, llm=llm, time_llm=llm)


def _new_game(universe_db, llm) -> Session:
    return _open(universe_db, create_save(universe_db, "Zoë « 🐉 » ../x", "Normal")["save_id"], llm)


def _turn(session: Session, llm: _RandomLLM):
    llm.draw()
    session.take_turn("I go on.")


def _state(session: Session) -> dict:
    state = SessionStateCanonicalizer.canonicalize(session.db_path, session.save_id)
    state["tables"].pop("Saves", None)
    return state


def _assert_consistent(session: Session) -> None:
    ok, mismatches = EventSourcer(session.db_path).validate_integrity(session.save_id)
    assert ok, mismatches
    with get_connection(session.db_path) as conn:
        last = conn.execute("SELECT COALESCE(MAX(turn_id), 0) FROM Event_Log").fetchone()[0]
        assert last == session.turn_id
        for table in ("Timeline", "Snapshots", "Inventory_Snapshots", "Modifier_Snapshots"):
            assert not conn.execute(f"SELECT 1 FROM {table} WHERE turn_id > ?", (last,)).fetchone(), table


@pytest.mark.parametrize("seed", [8, 48])
def test_random_sequences_stay_consistent(world, seed):
    src, universe_db, tmp = world
    llm, rng = _RandomLLM(seed), random.Random(seed)
    session = _new_game(universe_db, llm)
    for step in range(18):
        op = rng.choice(["turn"] * 6 + ["rewind", "fork", "export", "replace", "fail", "correct", "universe"])
        if op == "turn":
            _turn(session, llm)
        elif op == "rewind" and session.turn_id:
            target = rng.randint(0, session.turn_id - 1)
            expected = SessionStateCanonicalizer.canonicalize(session.db_path, session.save_id, at_turn=target)
            expected["tables"].pop("Saves", None)
            session.rewind(target)
            assert SessionStateCanonicalizer.diff(expected, _state(session)) == []
        elif op in ("fork", "export"):
            session = _open(universe_db, session.save_id, llm)
            before = _state(session)
            if op == "fork":
                copy_id = session.fork()
            else:
                pack_save(universe_db, session.save_id, tmp / "g.axiomsave")
                copy_id = unpack_save(tmp / "g.axiomsave", universe_db)["save_id"]
            session = _open(universe_db, copy_id, llm)
            assert SessionStateCanonicalizer.diff(before, _state(session)) == []
        elif op == "replace" and session.turn_id:
            llm.draw()
            session.replace_player_message(rng.randint(1, session.turn_id), "Something else.")
        elif op == "fail" and session.turn_id:
            before, llm.broken = _state(session), True
            with pytest.raises(LLMConnectionError):
                session.replace_player_message(rng.randint(1, session.turn_id), "Something else.")
            llm.broken = False
            assert SessionStateCanonicalizer.diff(before, _state(session)) == []
        elif op == "correct":
            apply_correction(session.db_path, session.save_id, {"entities": {"player": {"Coin": str(step)}}},
                             at_turn=rng.randint(0, session.turn_id))
        elif op == "universe":
            (src / "entities" / f"npc{step}.toml").write_text(
                f'entity_id = "npc{step}"\nentity_type = "npc"\nname = "N{step}"\n[stats]\nHealth = "{step}"\n',
                encoding="utf-8")
            ensure_compiled(src)
            session = _open(universe_db, session.save_id, llm)
        _assert_consistent(session)


def test_the_same_game_in_two_windows_keeps_one_message_per_turn(world):
    _src, universe_db, _tmp = world
    llm = _RandomLLM()
    first = _new_game(universe_db, llm)
    second = _open(universe_db, first.save_id, llm)
    _turn(second, llm)
    _turn(first, llm)
    with get_connection(first.db_path) as conn:
        turns = conn.execute("SELECT turn_id FROM Event_Log WHERE event_type = 'user_input'").fetchall()
    assert [row[0] for row in turns] == [1, 2]


def test_returning_to_the_start_empties_the_bag(world):
    _src, universe_db, _tmp = world
    llm = _RandomLLM()
    session = _new_game(universe_db, llm)
    llm.draw()
    llm.data["inventory_changes"] = [{"action": "add", "item_id": "ring", "name": "ring", "quantity": 1,
                                      "holder_kind": "entity", "holder_id": "player"}]
    session.take_turn("I take the ring.")
    session.rewind(0)
    with get_connection(session.db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM Item_Instances").fetchone()[0] == 0


def test_an_edit_cut_short_by_a_crash_is_undone_at_the_next_opening(world):
    _src, universe_db, _tmp = world
    llm = _RandomLLM()
    session = _new_game(universe_db, llm)
    for _ in range(4):
        _turn(session, llm)
    before = _state(session)
    # What is on disk when the application is killed while the AI writes the new turn 2.
    with sqlite3.connect(session.db_path) as source, sqlite3.connect(f"{session.db_path}.edit2") as copy:
        source.backup(copy)
    session.rewind(1)

    holder = sqlite3.connect(f"{session.db_path}.edit2")
    holder.execute("BEGIN IMMEDIATE")  # another window is still writing that turn
    assert not recover_interrupted_edit(session.db_path)
    holder.close()

    session = _open(universe_db, session.save_id, llm)
    assert session.turn_id == 4
    assert SessionStateCanonicalizer.diff(before, _state(session)) == []
    assert not list(Path(session.db_path).parent.glob("*.edit*"))


def test_stats_are_rebuilt_after_a_rewind_cut_short(world):
    _src, universe_db, _tmp = world
    llm = _RandomLLM()
    session = _new_game(universe_db, llm)
    _turn(session, llm)
    expected = session.current_stats()
    with get_connection(session.db_path) as conn:
        conn.execute("DELETE FROM State_Cache")
    session = _open(universe_db, session.save_id, llm)
    assert EventSourcer(session.db_path).read_all_stats(session.save_id) == expected
    _assert_consistent(session)


def test_a_copy_left_by_a_killed_export_is_not_a_game(world):
    _src, universe_db, _tmp = world
    session = _new_game(universe_db, _RandomLLM())
    db = Path(session.db_path)
    for name in ("pack_tmp_0.db", "save_tmp_0.db"):
        shutil.copyfile(db, db.parent / name)
    assert [row["db_path"] for row in list_saves(universe_db)] == [str(db)]


def test_damaged_archives_are_refused_cleanly(world):
    src, universe_db, tmp = world
    session = _new_game(universe_db, _RandomLLM())
    good = tmp / "g.axiomsave"
    pack_save(universe_db, session.save_id, good)
    with zipfile.ZipFile(good) as archive:
        parts = {name: archive.read(name) for name in archive.namelist()}
    with sqlite3.connect(tmp / "bare.db") as bare:
        bare.execute("CREATE TABLE Saves (save_id TEXT)")
        bare.execute("INSERT INTO Saves VALUES (?)", (session.save_id,))
    for name, broken in (("manifest.toml", b"\xff\xfe"), ("save.db", (tmp / "bare.db").read_bytes()),
                         ("save.db", parts["save.db"][:4096] + b"\x01" * 9000)):
        with zipfile.ZipFile(tmp / "bad.axiomsave", "w") as archive:
            for part, content in {**parts, name: broken}.items():
                archive.writestr(part, content)
        with pytest.raises(SaveStoreError):
            unpack_save(tmp / "bad.axiomsave", universe_db)
    assert len(list_saves(universe_db)) == 1

    packed = tmp / "u.axiom"
    pack_universe(src, packed)
    data = bytearray(packed.read_bytes())
    data[60:90] = bytes(30)  # inside the first compressed file
    packed.write_bytes(bytes(data))
    with pytest.raises(PackageError):
        unpack_universe(packed, tmp / "installed")


def test_snapshots_of_an_older_version_do_not_change_the_stats(world):
    _src, universe_db, _tmp = world
    llm = _RandomLLM()
    session = _new_game(universe_db, llm)
    for _ in range(3):
        _turn(session, llm)
    expected = session.current_stats()
    with get_connection(session.db_path) as conn:
        conn.execute("DELETE FROM Save_Meta WHERE key = 'stats_format'")
        conn.execute("INSERT OR REPLACE INTO Snapshots (save_id, turn_id, state_json) VALUES (?, 3, ?)",
                     (session.save_id, json.dumps({"player": {"Health": "-999"}})))
    assert _open(universe_db, session.save_id, llm).current_stats() == expected


def test_very_long_and_look_alike_names_survive_export_and_install(world):
    _src, universe_db, tmp = world
    with get_connection(str(universe_db)) as conn:
        for entity_id in ("é" * 200, "Bob", "bob"):
            conn.execute("INSERT INTO Entities (entity_id, entity_type, name) VALUES (?, 'npc', ?)", (entity_id, entity_id))
        conn.execute("INSERT OR REPLACE INTO Universe_Meta VALUES ('universe_name', ?)", ("名" * 200,))
    installed = unpack_universe(export_db_to_axiom(universe_db, tmp / "l.axiom"), tmp / "installed")
    with sqlite3.connect(installed / ".axiom-cache" / "universe.db") as conn:
        ids = {row[0] for row in conn.execute("SELECT entity_id FROM Entities")}
    assert {"é" * 200, "Bob", "bob"} <= ids
    names = [path.name.lower() for path in (installed / "entities").iterdir()]
    assert len(names) == len(set(names))
