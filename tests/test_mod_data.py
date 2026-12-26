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
    ("music/lamp.toml", 'item_id = "lamp"', "not read"),
    ("entities/a.toml", 'entity_id = "a"\nentity_type = "player"', "player character"),
    ("items/a.toml", 'item_id = "start"', "where the player begins"),
    ("locations/map.toml", '[[locations]]\nlocation_id = "a"\nscale = "village"', "scale"),
    ("locations/map.toml", '[[locations]]\nlocation_id = "a"\nparent_id = "b"', "not a location"),
    ("locations/map.toml", '[[connections]]\nsource_id = "a"\ntarget_id = "b"', "at least one end"),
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


# --- Characters, places, objects and events -------------------------------------

def _rows(db, sql):
    with closing(sqlite3.connect(db)) as conn:
        return conn.execute(sql).fetchall()


def _held(db):
    return [tuple(r) for r in _rows(db, "SELECT item_id, holder_id FROM Item_Instances ORDER BY 1")]


def test_characters_places_and_objects_join_the_story(world, config, tmp_path):
    session, llm = _play(world, [
        ("You reach the crypt.", {"state_changes": [
            {"entity_id": "player", "stat_key": "Location", "value": "forgotten_crypt"}]}),
        ("He gives you his lantern.", {
            "state_changes": [{"entity_id": "old_hermit", "stat_key": "Location", "value": "inn"}],
            "inventory_changes": [{"action": "add", "item_id": "silver_lantern", "entity_id": "player"}]}),
    ], tmp_path)
    db = session._db_path
    # "inn" is on no map in this universe: it gets one.
    assert ("inn", "forgotten_crypt") in _rows(db, "SELECT source_id, target_id FROM Location_Connections")
    assert _ids(db, "SELECT name FROM Locations ORDER BY 1") == ["Inn", "The Forgotten Crypt"]
    session.take_turn("I look for the old hermit.")
    prompt = " ".join(llm.prompts)
    assert "The Old Hermit" in prompt and "watches the moon" in prompt
    assert "The Forgotten Crypt" in prompt
    assert "silver_lantern" in prompt and "keeps the spectres away" in prompt
    llm.prompts.clear()
    session.take_turn("I greet him.")
    assert "Cold stairs" in " ".join(llm.prompts)
    everyone = EventSourcer(db).read_all_stats(session._save_id)
    assert everyone["old_hermit"]["Location"] == "inn" and everyone["player"]["Location"] == "forgotten_crypt"
    assert _held(db) == [("silver_lantern", "player")]
    session.rewind(1)
    assert EventSourcer(db).read_all_stats(session._save_id)["old_hermit"]["Location"] == "forgotten_crypt"


def _with_map(world):
    (world / "locations").mkdir(exist_ok=True)
    (world / "locations" / "map.toml").write_text(
        '[[locations]]\nlocation_id = "inn"\nname = "The Inn"\n', encoding="utf-8")


def test_a_place_is_linked_to_where_the_player_begins(world, config, tmp_path):
    from axiom.kernel.loader import get_user_mods_dir

    _with_map(world)
    hermit = get_user_mods_dir() / MOD / "data" / "entities" / "hermit.toml"
    hermit.write_text(hermit.read_text().replace('"forgotten_crypt"', '"start"'))
    session, _ = _play(world, [], tmp_path)
    assert set(_rows(session._db_path, "SELECT source_id, target_id, distance_km FROM Location_Connections")) == {
        ("inn", "forgotten_crypt", 3), ("forgotten_crypt", "inn", 3)}
    assert EventSourcer(session._db_path).read_all_stats(session._save_id)["old_hermit"]["Location"] == "inn"


def test_characters_sleep_with_their_mod_and_a_held_object_stays(world, config, tmp_path):
    _with_map(world)
    session, llm = _play(world, [
        ("Take it.", {
            "state_changes": [{"entity_id": "old_hermit", "stat_key": "Location", "value": "inn"}],
            "inventory_changes": [{"action": "add", "item_id": "silver_lantern", "entity_id": "player"}]}),
        ("Silence.", {}), ("He is back.", {}),
    ], tmp_path)
    db, sourcer = session._db_path, EventSourcer(session._db_path)
    session.take_turn("I ask for the lantern.")
    sourcer.take_snapshot(session._save_id, 1)

    disable_mod_hot(MOD)
    llm.prompts.clear()
    session.take_turn("I look for the old hermit.")
    assert "watches the moon" not in " ".join(llm.prompts)
    assert "old_hermit" not in sourcer.read_all_stats(session._save_id)
    assert sourcer.validate_integrity(session._save_id)[0]
    assert _ids(db, "SELECT location_id FROM Locations") == ["inn"]
    assert not _rows(db, "SELECT 1 FROM Location_Connections") and not _rows(db, "SELECT 1 FROM Scheduled_Events")
    assert _held(db) == [("silver_lantern", "player")]
    assert _ids(db, "SELECT name FROM Item_Definitions WHERE item_id = 'silver_lantern'") == ["Silver Lantern"]

    enable_mod_hot(MOD, config=config)
    session.take_turn("And now?")
    assert sourcer.read_all_stats(session._save_id)["old_hermit"]["Location"] == "inn"
    assert len(_rows(db, "SELECT 1 FROM Locations")) == 2 and len(_rows(db, "SELECT 1 FROM Location_Connections")) == 2
    from axiom.mod_data import apply_to_save
    assert apply_to_save(db) is False  # nothing left to do


def test_a_universe_edited_later_takes_its_ids_back(world, config, tmp_path):
    """The author of the universe adds a character, a place and an object that the mod has too."""
    _with_map(world)
    universe_db = world / ".axiom-cache" / "universe.db"
    compile_universe(world, universe_db, force=True)
    save = create_save(universe_db, "Ysa", "Normal")
    db = save["db_path"]
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("INSERT INTO Fired_Scheduled_Events (save_id, event_id, fired_turn_id) VALUES (?, ?, 1)",
                     (save["save_id"], f"mod:{MOD}:eclipse"))
    (world / "entities" / "h.toml").write_text(
        'entity_id = "old_hermit"\nname = "Brother Tom"\n', encoding="utf-8")
    (world / "locations" / "map.toml").write_text(
        '[[locations]]\nlocation_id = "inn"\n[[locations]]\nlocation_id = "forgotten_crypt"\nname = "The Cellar"\n',
        encoding="utf-8")
    (world / "items").mkdir()
    (world / "items" / "l.toml").write_text(
        'item_id = "silver_lantern"\nname = "Tin Lantern"\n', encoding="utf-8")
    prepare_save_for_play(universe_db, save["save_id"])
    assert _rows(db, "SELECT name, origin FROM Entities WHERE entity_id = 'old_hermit'") == [("Brother Tom", "definition")]
    assert _ids(db, "SELECT name FROM Locations WHERE location_id = 'forgotten_crypt'") == ["The Cellar"]
    assert _ids(db, "SELECT name FROM Item_Definitions") == ["Tin Lantern"]
    # What already happened does not happen again.
    assert _ids(db, "SELECT event_id FROM Fired_Scheduled_Events") == [f"mod:{MOD}:eclipse"]
    disable_mod_hot(MOD)
    prepare_save_for_play(universe_db, save["save_id"])
    assert len(_rows(db, "SELECT 1 FROM Entities WHERE entity_id = 'old_hermit'")) == 1
    assert len(_rows(db, "SELECT 1 FROM Locations")) == 2


def test_an_event_of_a_mod_happens_once(world, config, tmp_path):
    session, llm = _play(world, [("A day goes by.", {"elapsed_minutes": 1500}),
                                   *[("Dark.", {"elapsed_minutes": 5})] * 4], tmp_path)  # the time skip asks the Chronicler too
    session.take_turn("I sleep.")
    llm.prompts.clear()
    session.take_turn("I wake up.")
    assert "HAPPENING NOW" in llm.prompts[-1] and "moon goes out" in " ".join(llm.prompts)
    llm.prompts.clear()
    session.take_turn("I go out.")  # a fact from now on
    assert "HAPPENING NOW" not in " ".join(llm.prompts) and "ALREADY HAPPENED" in " ".join(llm.prompts)


def test_a_copy_and_an_export_keep_or_drop_the_right_things(world, config, tmp_path):
    from axiom.savestore import pack_save, unpack_save

    universe_db = compile_universe(world, tmp_path / "world.db", force=True)
    save = create_save(universe_db, "Ysa", "Normal")
    archive = pack_save(universe_db, save["save_id"], tmp_path / "g.axiomsave")
    disable_mod_hot(MOD)
    copy = unpack_save(archive, universe_db)
    db = prepare_save_for_play(universe_db, copy["save_id"])
    assert _ids(str(db), "SELECT entity_id FROM Entities ORDER BY 1") == ["guide", "player"]


def test_a_rewound_object_gets_its_description_back_with_its_mod(world, config, tmp_path):
    lantern = {"item_id": "silver_lantern", "entity_id": "player", "quantity": 1}
    session, _ = _play(world, [
        ("Taken.", {"inventory_changes": [{**lantern, "action": "add"}]}),
        ("Lost.", {"inventory_changes": [{**lantern, "action": "remove"}]}), ("x", {}), ("y", {}),
    ], tmp_path)
    session.take_turn("a")
    session.take_turn("b")
    disable_mod_hot(MOD)
    session.take_turn("c")
    session.rewind(1)
    enable_mod_hot(MOD, config=config)
    session.take_turn("d")
    assert "spectres" in _rows(session._db_path, "SELECT description FROM Item_Definitions WHERE item_id = 'silver_lantern'")[0][0]


def test_a_universe_taken_from_a_save_leaves_the_content_of_the_mods(world, config, tmp_path):
    session, _ = _play(world, [], tmp_path)
    decompile_universe(session._db_path, tmp_path / "back")
    text = "".join(p.read_text(encoding="utf-8") for p in (tmp_path / "back").rglob("*.toml"))
    assert not [name for name in ("silver_lantern", "forgotten_crypt", "old_hermit", "mod:") if name in text]
