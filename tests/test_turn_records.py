"""The state of the game follows the story (games with real AIs, 2026-12-24)."""

import json
import sqlite3
from contextlib import closing

import pytest

from axiom.backends.base import LLMConnectionError
from axiom.events import EventSourcer
from mods.axiom.turn import data_check
from mods.axiom.turn.prose import last_sentence, marked, without_repeats, worn_phrases
from tests.test_real_ai_play import Narrator, _play, bag, save  # noqa: F401  (fixtures)

EMPTY = '{"state_changes": [], "inventory_changes": [], "elapsed_minutes": 3}'


@pytest.fixture
def online(monkeypatch):
    monkeypatch.setattr(data_check, "wanted", lambda _config: True)


@pytest.fixture
def game(bag):  # noqa: F811
    with closing(sqlite3.connect(bag[0])) as conn, conn:
        conn.execute("INSERT INTO Entities (entity_id, entity_type, name) VALUES ('maela', 'npc', 'Maela')")
        conn.execute("INSERT OR IGNORE INTO Locations (location_id, name, scale) VALUES ('docks', 'The Docks', 'district')")
        conn.execute("INSERT INTO Stat_Definitions (stat_id, name, description, value_type, parameters) "
                     "VALUES ('Coin', 'Coin', '', 'numeric', '{}')")
        conn.executemany("INSERT INTO Entity_Stats VALUES (?, ?, ?)", [
            ("player", "Coin", "50"), ("player", "Location", "inn"), ("maela", "Location", "inn")])
    return bag


def _things(game):
    with closing(sqlite3.connect(game[0])) as conn:
        return sorted(conn.execute("SELECT item_id, quantity, holder_kind, holder_id FROM Item_Instances").fetchall())


def _turn(game, block, check=None):
    narrator = Narrator([f"She hands it over.\n~~~json\n{json.dumps(block)}\n~~~"], check)
    return _play(game, narrator).take_turn("I buy a rope"), narrator


def test_the_records_are_read_again_and_corrected(game, online):
    check = json.dumps({
        "seen": {"place": "docks", "money": "5 paid"},
        "state_changes": [{"entity_id": "ann", "stat_key": "Coin", "delta": -5}],
        "inventory_changes": [{"entity_id": "Ann", "item_id": "rope", "action": "add"}], "elapsed_minutes": 4})
    result, narrator = _turn(game, {"elapsed_minutes": 900, "state_changes": [], "inventory_changes": [],
                                    "game_state_tag": "tension"}, check)
    stats = EventSourcer(game[0]).read_all_stats(game[1])["player"]
    assert float(stats["Coin"]) == 45 and stats["Location"] == "docks"
    assert _things(game) == [("rope", 1, "entity", "player")]
    assert result.elapsed_minutes == 4 and result.game_state_tag == "tension"  # not one of its fields: kept
    asked = narrator.asked[0]
    assert "Coin 50" in asked[1]["content"] and asked[2]["content"] == "She hands it over."


@pytest.mark.parametrize("answer", [None, LLMConnectionError("down")])
def test_the_block_of_the_narrator_is_kept_when_the_reading_fails(game, online, answer):
    result, _ = _turn(game, {"elapsed_minutes": 9, "inventory_changes": [{"entity_id": "player", "item_id": "rope", "action": "add"}]}, answer)
    assert result.elapsed_minutes == 9 and _things(game) == [("rope", 1, "entity", "player")]


def test_a_local_ai_is_not_asked_twice(game):
    assert not _turn(game, json.loads(EMPTY))[1].asked


@pytest.mark.parametrize("said", ["hempen_rope", "rope_of_hemp", "rope"])
def test_an_object_named_otherwise_is_recognised(game, said):
    from mods.axiom.inventory.main import InventoryService

    InventoryService.add(*game, "rope_20_brasses", holder_id="player")
    InventoryService.add(*game, "brass_lamp", holder_id="player")
    _turn(game, {"inventory_changes": [{"entity_id": "player", "item_id": said, "action": "move",
                                        "dest_holder_kind": "location", "dest_holder_id": "the inn"}]})
    assert ("rope_20_brasses", 1, "location", "inn") in _things(game) and len(_things(game)) == 2


def test_another_object_is_not_taken_for_it(game):
    from mods.axiom.inventory.main import InventoryService

    InventoryService.add(*game, "brass_lamp", holder_id="player")
    _turn(game, {"inventory_changes": [{"entity_id": "player", "item_id": "brass_key", "action": "remove"}]})
    assert _things(game) == [("brass_lamp", 1, "entity", "player")]


def test_an_object_put_down_and_said_added_there_is_one_object(game):
    from mods.axiom.inventory.main import InventoryService

    InventoryService.add(*game, "rope", holder_id="player")
    _turn(game, {"inventory_changes": [
        {"entity_id": "player", "item_id": "rope", "action": "remove", "dest_holder_kind": "location", "dest_holder_id": "inn"},
        {"item_id": "rope", "action": "add", "location_id": "inn"}]})
    assert _things(game) == [("rope", 1, "location", "inn")]


@pytest.mark.parametrize("changes", [
    [{"entity_id": "ann", "action": "move", "dest_holder_kind": "entity", "dest_holder_id": "ann"},
     {"entity_id": "maela", "action": "remove", "container_name": "counter", "dest_holder_kind": "entity", "dest_holder_id": "maela"}],
    [{"entity_id": "ann", "action": "add"},
     {"entity_id": "maela", "action": "remove", "container_name": "counter", "dest_holder_kind": "entity", "dest_holder_id": "maela"}],
])
def test_an_object_taken_back_and_said_removed_is_one_object(game, changes):
    from mods.axiom.inventory.main import InventoryService

    counter = InventoryService.add(*game, "counter", holder_id="maela", is_container=True)
    InventoryService.add(*game, "rope", holder_kind="instance", holder_id=counter)
    _turn(game, {"inventory_changes": [{"item_id": "rope", **c} for c in changes]})
    assert [t for t in _things(game) if t[0] == "rope"] == [("rope", 1, "entity", "player")]


def test_the_hiding_place_stays_where_it_is(game):
    from mods.axiom.inventory.main import InventoryService

    hole = InventoryService.add(*game, "floorboard", holder_kind="location", holder_id="inn", is_container=True)
    InventoryService.add(*game, "rope", holder_kind="instance", holder_id=hole)
    _turn(game, {"inventory_changes": [{"location_id": "inn", "item_id": "rope", "action": "move", "container_name": "floorboard",
                                        "dest_holder_kind": "entity", "dest_holder_id": "ann"}]})
    assert _things(game) == [("floorboard", 1, "location", "inn"), ("rope", 1, "entity", "player")]


def test_a_pocket_is_not_an_object_and_a_thing_in_a_bag_is_not_a_bag(game):
    _turn(game, {"inventory_changes": [
        {"entity_id": "player", "item_id": "coin", "action": "add", "container_name": "poche"},
        {"entity_id": "player", "item_id": "rope", "action": "add", "container_name": "sack", "is_container": True}]})
    with closing(sqlite3.connect(game[0])) as conn:
        bags = conn.execute("SELECT item_id FROM Item_Definitions WHERE is_container = 1").fetchall()
    assert bags == [("sack",)] and "poche" not in str(_things(game))


def test_an_object_is_left_in_a_place_born_in_the_story(game):
    from mods.axiom.inventory.main import InventoryService

    InventoryService.add(*game, "rope", holder_id="player")
    session = _play(game, Narrator([
        '.\n~~~json\n{"state_changes": [{"entity_id": "player", "stat_key": "Location", "value": "old_mill"}]}\n~~~',
        '.\n~~~json\n{"inventory_changes": [{"entity_id": "player", "item_id": "rope", "action": "move", '
        '"dest_holder_kind": "location", "dest_holder_id": "old_mill"}]}\n~~~']))
    session.take_turn("I walk to the old mill")
    session.take_turn("I leave the rope")
    assert _things(game) == [("rope", 1, "location", "old_mill")]


def test_the_narrator_reads_clean_numbers_next_to_the_action(game):
    with closing(sqlite3.connect(game[0])) as conn, conn:
        conn.execute("UPDATE Entity_Stats SET stat_value = '85.00074405' WHERE stat_key = 'Coin'")
    prompt = _turn(game, json.loads(EMPTY))[1].prompts[0]
    assert "85.0007" not in str(prompt) and "now has exactly: Coin 85" in prompt[-2]["content"]


def test_the_outcome_of_a_risky_action_is_drawn_once(game):
    from types import SimpleNamespace

    from mods.axiom.turn.arbitrator import fate_of

    def ctx(turn, names=("a", "b", "c")):
        return SimpleNamespace(mode="Normal", save_id="s", turn_id=turn, combined_intents_text="I jump", id_to_type=dict.fromkeys(names, "npc"),
                               player_entity_id="player", universe_system_prompt="", global_lore="")

    drawn = [fate_of(ctx(turn)) for turn in range(200)]
    assert drawn == [fate_of(ctx(turn)) for turn in range(200)]
    assert 30 < sum("FAILS" in f for f in drawn) < 75 and 50 < sum("SUCCEEDS" in f for f in drawn) < 110
    assert fate_of(ctx(1, ("a",))) == ""  # a card about one character


def test_worn_phrases_and_repeats_are_kept_from_the_narrator():
    texts = [f'*Maela hoche la tête, le regard dur. {word} arrive au port.* "Oui." *La décision vous appartient.*'
             for word in ("Paul", "Jeanne", "Luc", "Marc")]
    assert "décision vous appartient" in worn_phrases(texts)
    assert worn_phrases(texts[:2]) == [] == worn_phrases(["Ysolde Brask", "ysolde. Il voit Ysolde Brask"] * 3)
    assert last_sentence(texts[0]) == "La décision vous appartient."
    cleaned = without_repeats(texts)
    assert cleaned[0] == texts[0]
    assert "décision" not in cleaned[1] and "Jeanne arrive au port" in cleaned[1]
    assert all(line.count("*") % 2 == 0 for text in cleaned for line in text.split("\n"))
    assert without_repeats(["Same.", "Same."]) == ["Same.", "Same."]  # never empty


@pytest.mark.parametrize("told, shown", [
    ('Il rit. "Non !" Il sort.', '*Il rit.* "Non !" *Il sort.*'),
    ("*Il rit.*\n\nIl sort.", "*Il rit.*\n\n*Il sort.*"),
    ("— Non, dit-il.", "— Non, dit-il."),
    ("彼は笑う。「いや」", "*彼は笑う。*「いや」"),
])
def test_past_narration_is_shown_in_its_format(told, shown):
    assert marked(told) == shown


def test_the_narrator_reads_what_the_player_carries_next_to_the_action(game):
    from mods.axiom.inventory.main import InventoryService

    sack = InventoryService.add(*game, "sack", holder_id="player", is_container=True)
    InventoryService.add(*game, "rope", 2, "instance", sack)
    InventoryService.add(*game, "crown", holder_id="maela")
    asked = _turn(game, json.loads(EMPTY))[1].prompts[0][-2]["content"]
    assert "carries Sack (Rope x2), their clothes. Nothing else" in asked and "Crown" not in asked


def test_an_empty_answer_is_asked_once_more(game):
    narrator = Narrator(["", f"She smiles.\n~~~json\n{EMPTY}\n~~~"])
    assert _play(game, narrator).take_turn("Hello").narrative_text == "She smiles."


def test_the_chosen_difficulty_changes_how_often_actions_fail(monkeypatch):
    from types import SimpleNamespace

    from mods.axiom.turn.arbitrator import fate_of

    names = {n: "npc" for n in "abc"}
    failed = {}
    for level in ("easy", "normal", "hard"):
        monkeypatch.setattr("axiom.config.load_config", lambda level=level: SimpleNamespace(challenge=level))
        failed[level] = sum("FAILS" in fate_of(SimpleNamespace(
            mode="Normal", id_to_type=names, player_entity_id="p", universe_system_prompt="", global_lore="",
            save_id="s", turn_id=turn, combined_intents_text="I steal it")) for turn in range(400))
    assert failed["easy"] < 70 < failed["normal"] < 130 < failed["hard"]


@pytest.mark.parametrize("owned, said", [
    ("brass_key", "iron_key"), ("bague_en_argent", "bague_en_or"), ("potion_de_soin", "potion_de_poison"),
    ("spell_book", "account_book")])
def test_an_object_of_the_same_kind_is_not_the_same_object(game, owned, said):
    from mods.axiom.inventory.main import InventoryService

    InventoryService.add(*game, owned, holder_id="player")
    _turn(game, {"inventory_changes": [{"entity_id": "player", "item_id": said, "action": "remove"}]})
    assert _things(game) == [(owned, 1, "entity", "player")]


@pytest.mark.parametrize("then, left", [
    ({"action": "move", "dest_holder_kind": "entity", "dest_holder_id": "maela"}, [("iron_key", 1, "entity", "maela")]),
    ({"action": "remove"}, []),
])
def test_an_object_received_then_passed_on_in_one_turn(game, then, left):
    from mods.axiom.inventory.main import InventoryService

    InventoryService.add(*game, "key", holder_id="player")
    _turn(game, {"inventory_changes": [{"entity_id": "player", "item_id": "iron_key", "action": "add"},
                                       {"entity_id": "player", "item_id": "iron_key", **then}]})
    assert _things(game) == [*left, ("key", 1, "entity", "player")]


def test_a_share_between_two_people_gives_to_both(game):
    from mods.axiom.inventory.main import InventoryService

    with closing(sqlite3.connect(game[0])) as conn, conn:
        conn.execute("INSERT INTO Entities (entity_id, entity_type, name) VALUES ('bran', 'npc', 'Bran')")
    InventoryService.add(*game, "potion", 6, holder_id="player")
    move = {"entity_id": "player", "item_id": "potion", "action": "move", "dest_holder_kind": "entity"}
    _turn(game, {"inventory_changes": [
        {**move, "quantity": 2, "dest_holder_id": "maela"}, {**move, "quantity": 3, "dest_holder_id": "bran"},
        {**move, "quantity": 2, "dest_holder_id": "maela"},  # said twice
        {"entity_id": "player", "item_id": "potion", "action": "remove", "quantity": 5}]})  # the same five
    assert _things(game) == [("potion", 1, "entity", "player"), ("potion", 2, "entity", "maela"), ("potion", 3, "entity", "bran")]


def test_the_story_is_kept_when_the_reading_is_late_or_stopped(game, online, monkeypatch):
    import time

    monkeypatch.setattr(data_check, "_PATIENCE", 0.2)
    slow = Narrator(["She hands it over, without a word of records."], EMPTY)
    tell = slow.complete
    monkeypatch.setattr(slow, "complete", lambda messages, **k: (
        time.sleep(2) if messages[-1]["content"].startswith("[DATA BLOCK]") else tell(messages, **k)))
    session = _play(game, slow)
    started = time.monotonic()
    assert session.take_turn("I buy a rope").narrative_text.startswith("She hands") and time.monotonic() - started < 1.8
    with closing(sqlite3.connect(game[0])) as conn:
        hints = [r[0] for r in conn.execute("SELECT payload FROM Event_Log WHERE event_type = 'correction_hint'")]
    assert len(hints) == 1 and "it was missing" in hints[0]  # given with the next turn


def test_an_empty_place_does_not_erase_the_place(game):
    _turn(game, {"state_changes": [{"entity_id": "player", "stat_key": "Location", "value": ""}]})
    assert not EventSourcer(game[0]).read_all_stats(game[1]).get("player", {}).get("Location") == ""
    with closing(sqlite3.connect(game[0])) as conn:
        assert not conn.execute("SELECT 1 FROM Event_Log WHERE event_type = 'stat_set'").fetchall()


def test_a_secret_of_the_author_is_not_shown(monkeypatch):
    from axiom import mini_dico

    seen = {}
    monkeypatch.setattr(mini_dico, "build_mini_dico_prompt", lambda *_a, **k: seen.update(k) or [{"role": "user", "content": "?"}])
    mini_dico.answer_lore_question(Narrator(["It is not known."]), None, "the drawer?", "s", lore_book=[
        {"category": "Secret", "name": "a", "content": "ring"}, {"category": "Places", "name": "b", "content": "inn"}])
    assert [e["name"] for e in seen["lore_book"]] == ["b"]


def test_there_is_never_a_second_unique_object(game):
    from mods.axiom.inventory.main import InventoryService

    with closing(sqlite3.connect(game[0])) as conn, conn:
        conn.execute("INSERT INTO Item_Definitions (item_id, name, description, rarity) VALUES ('log', 'Wind Log', 'Old.', 'unique')")
        conn.execute("INSERT INTO Entity_Stats VALUES ('player', 'Mood', 'calm')")
    InventoryService.add(*game, "log", holder_id="maela")
    found = {"inventory_changes": [{"entity_id": "player", "item_id": "log", "action": "add", "quantity": 2}]}
    for _ in range(2):  # taken where it is, then told again
        _turn(game, found)
        assert _things(game) == [("log", 1, "entity", "player")]
