"""Mods without code (TICKET-152): the `data/` folder of a mod joins every game."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from axiom.compile import compile_universe
from axiom.config import AppConfig
from axiom.decompile import decompile_universe
from axiom.events import EventSourcer
from axiom.kernel.loader import disable_mod_hot, enable_mod_hot, get_kernel_registry, get_mod_status
from axiom.kernel.scaffold import scaffold_mod
from axiom.mod_data import ModDataError, check_mod, read_folder
from axiom.savestore import create_save, prepare_save_for_play
from axiom.session import Session
from axiom.testing import mod_game
from axiom.testing.golden_harness import ScriptedLLMBackend, ScriptedTurnResponse

MOD = "demo.horror"


class _LLM(ScriptedLLMBackend):
    """Keeps the prompts it receives."""

    def __init__(self, turns):
        super().__init__([ScriptedTurnResponse([text], call) for text, call in turns])
        self.prompts = []

    def stream_tokens(self, messages, **kwargs):
        self.prompts.append(str(messages))
        return super().stream_tokens(messages, **kwargs)

    def complete(self, messages, **kwargs):
        self.prompts.append(str(messages))
        return super().complete(messages, **kwargs)


def _sanity(delta):
    return ("Something moves under the moon.", {
        "state_changes": [{"entity_id": "player", "stat_key": "Sanity", "delta": delta}],
    })


@pytest.fixture
def world(tmp_path) -> Path:
    src = tmp_path / "world"
    for name, text in mod_game._UNIVERSE.items():
        path = src / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return src


@pytest.fixture
def config():
    from axiom.kernel.loader import get_user_mods_dir

    scaffold_mod(MOD, "content", get_user_mods_dir() / MOD)
    config = AppConfig(mod_settings={"axiom.rag": {"enabled": False}})
    get_kernel_registry(config)
    assert get_mod_status(MOD).is_loaded
    return config


def _ids(db, sql):
    with closing(sqlite3.connect(db)) as conn:
        return [r[0] for r in conn.execute(sql)]


def _stats(session):
    return EventSourcer(session._db_path).read_all_stats(session._save_id)["player"]


def _play(world, turns, tmp_path):
    save = create_save(compile_universe(world, tmp_path / "world.db", force=True), "Ysa", "Normal")
    llm = _LLM(turns)
    return Session(save["db_path"], save["save_id"], llm=llm, time_llm=llm), llm


def test_the_content_is_played_and_follows_a_rewind(world, config, tmp_path):
    session, llm = _play(world, [_sanity(-30), _sanity(-70), _sanity(-5)], tmp_path)
    assert _stats(session)["Sanity"] == "100"
    session.take_turn("I look at the moon.")
    prompt = " ".join(llm.prompts)
    assert "inhabited by spectres" in prompt and "horror style" in prompt and "Mental health" in prompt
    assert _stats(session)["Sanity"] == "70" and "Mind" not in _stats(session)
    session.take_turn("I look again.")
    assert _stats(session)["Sanity"] == "0" and _stats(session)["Mind"] == "Mad"
    assert EventSourcer(session._db_path).validate_integrity(session._save_id)[0]
    session.rewind(1)
    assert _stats(session)["Sanity"] == "70" and "Mind" not in _stats(session)


def test_a_mod_that_is_off_hides_its_content_and_gives_it_back(world, config, tmp_path):
    session, llm = _play(world, [_sanity(-30), ("Calm.", {}), ("Night.", {})], tmp_path)
    session.take_turn("I look at the moon.")
    sourcer = EventSourcer(session._db_path)
    sourcer.take_snapshot(session._save_id, 1)

    disable_mod_hot(MOD)
    llm.prompts.clear()
    session.take_turn("The moon again.")
    assert "spectres" not in " ".join(llm.prompts) and "horror style" not in " ".join(llm.prompts)
    assert "Sanity" not in _stats(session)
    sourcer.take_snapshot(session._save_id, 2)
    session.rewind(1)
    assert "Sanity" not in _stats(session)

    enable_mod_hot(MOD, config=config)
    session.take_turn("The moon once more.")
    assert _stats(session)["Sanity"] == "70"


def test_the_universe_wins_and_is_never_changed(world, config, tmp_path):
    (world / "lore").mkdir(exist_ok=True)
    (world / "lore" / "moon.md").write_text("The moon is made of brass.", encoding="utf-8")
    (world / "stats" / "definitions.toml").write_text(
        '[[definitions]]\nstat_id = "mind_health"\nname = "sanity"\nparameters = { max = 5 }\n', encoding="utf-8"
    )
    session, _ = _play(world, [], tmp_path)
    db = session._db_path
    assert _ids(db, "SELECT entry_id FROM Lore_Book") == ["moon"]
    assert _ids(db, "SELECT name FROM Stat_Definitions") == ["sanity"]
    assert _ids(db, "SELECT rule_id FROM Rules") == [f"mod:{MOD}:madness"]
    assert _ids(str(tmp_path / "world.db"), "SELECT rule_id FROM Rules") == []
    decompile_universe(db, tmp_path / "back")
    assert not list((tmp_path / "back").glob("rules/*.toml"))


def test_an_edited_universe_keeps_the_content_of_the_mods(world, config, tmp_path):
    universe_db = world / ".axiom-cache" / "universe.db"
    compile_universe(world, universe_db, force=True)
    save = create_save(universe_db, "Ysa", "Normal")
    (world / "lore").mkdir(exist_ok=True)
    (world / "lore" / "sun.md").write_text("The sun is cold.", encoding="utf-8")
    prepare_save_for_play(universe_db, save["save_id"])
    assert _ids(save["db_path"], "SELECT entry_id FROM Lore_Book ORDER BY 1") == [f"mod:{MOD}:moon", "sun"]
    assert _ids(save["db_path"], "SELECT COUNT(*) FROM Session_Lore") == [0]


def test_a_malformed_mod_is_turned_off_with_the_reason(world, config, tmp_path):
    from axiom.kernel.loader import get_user_mods_dir

    rule = get_user_mods_dir() / MOD / "data" / "rules" / "madness.toml"
    rule.write_text(rule.read_text().replace('comparator = "<="', 'comparator = "under"'))
    session, _ = _play(world, [("Fine.", {})], tmp_path)
    session.take_turn("I go on.")
    assert not get_mod_status(MOD).is_loaded and "madness" in get_mod_status(MOD).reason
    assert not _ids(session._db_path, "SELECT rule_id FROM Rules")


@pytest.mark.parametrize("name, text, reason", [
    ("items/lamp.toml", 'item_id = "lamp"', "not read"),
    ("rules/a.toml", 'rule_id = "a"\n[conditions]\nstat = "X"\ncomparator = "<"\nvalue = 1', "actions"),
    ("rules/a.toml", 'rule_id = "a"\n[[actions]]\ntype = "set_status"\nstat = "X"\nvalue = 1', "condition"),
    ("stats/definitions.toml", '[[definitions]]\nstat_id = "X"\nvalue_type = "number"', "value_type"),
    ("lore/a.md", "+++\nname = \n+++\nx", "a.md"),
])
def test_mistakes_are_explained(tmp_path, name, text, reason):
    path = tmp_path / "data" / name
    path.parent.mkdir(parents=True)
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ModDataError, match=reason):
        read_folder(tmp_path / "data")
    assert check_mod(tmp_path)


def test_a_mod_with_nothing_is_reported(tmp_path):
    assert "does nothing" in check_mod(tmp_path)[0]
    scaffold_mod(MOD, "content", tmp_path / "ok")
    assert check_mod(tmp_path / "ok") == []
    assert mod_game.check_mod_in_game(tmp_path / "ok").problems == []


def test_a_universe_can_give_a_starting_value_too(world, tmp_path):
    (world / "stats" / "definitions.toml").write_text(
        '[[definitions]]\nstat_id = "Luck"\nparameters = { start = 7 }\n'
        '[[definitions]]\nstat_id = "Health"\nparameters = { start = 1 }\n', encoding="utf-8"
    )
    save = create_save(compile_universe(world, tmp_path / "w.db", force=True), "Ysa", "Normal")
    stats = EventSourcer(save["db_path"]).read_all_stats(save["save_id"])
    assert stats["player"]["Luck"] == "7" and stats["player"]["Health"] != "1"
