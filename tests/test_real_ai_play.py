"""Defects seen while playing with a real AI (2026-12-24): each test replays what it answered."""

import json
import re
import sqlite3
from contextlib import closing

import pytest

from axiom.backends.base import LLMConnectionError, LLMResponse
from axiom.db_helpers import get_spatial_context, resolve_location_id
from axiom.events import EventSourcer
from axiom.testing.golden_harness import ScriptedLLMBackend
from axiom.textfmt import guess_language
from tests.test_review_saves import _session, save  # noqa: F401  (fixture)


class Narrator(ScriptedLLMBackend):
    """``turns``: the raw answers; ``block``: what it gives when only the data block is asked."""

    def __init__(self, turns, block=None):
        super().__init__([])
        self.turns, self.block, self.asked, self.prompts = list(turns), block, [], []

    def _answer(self, messages):
        if messages[-1]["content"].startswith("[DATA BLOCK]"):
            self.asked.append(messages)
            if isinstance(self.block, Exception):
                raise self.block
            return self.block or "Sorry."
        self.prompts.append(messages)
        return self.turns.pop(0)

    def complete(self, messages, **kwargs):
        if self._is_timekeeper_query(messages) or self._is_auxiliary_query(messages[:1]):
            return LLMResponse("{}", {}, "stop")
        story, data = self.parse_tool_call(self._answer(messages))
        return LLMResponse(story, data, "stop")

    def stream_tokens(self, messages, **kwargs):
        yield from self._answer(messages)


def _play(save, narrator):  # noqa: F811
    session = _session(save)
    session._llm = session._time_llm = narrator
    return session


@pytest.mark.parametrize("stream", [False, True])
def test_a_forgotten_data_block_is_asked_again(save, stream):  # noqa: F811
    narrator = Narrator(["The rain falls."], '{"elapsed_minutes": 42, "game_state_tag": "tension"}')
    seen = []
    result = _play(save, narrator).take_turn("I wait", on_token=seen.append if stream else None)
    assert result.elapsed_minutes == 42 and result.game_state_tag == "tension"
    assert result.narrative_text == "The rain falls." and len(narrator.asked) == 1
    assert "42" not in "".join(seen)  # the player sees the story only
    assert narrator.asked[0][-2] == {"role": "assistant", "content": "The rain falls."}


@pytest.mark.parametrize("block", [None, LLMConnectionError("down")])
def test_the_story_is_kept_when_the_block_never_comes(save, block):  # noqa: F811
    result = _play(save, Narrator(["The rain falls."], block)).take_turn("I wait")
    assert result.narrative_text == "The rain falls."


def test_past_answers_are_shown_with_their_block(save):  # noqa: F811
    """Models imitate their past answers: shown bare, they stop giving the block."""
    narrator = Narrator(['One.\n~~~json\n{"elapsed_minutes": 7}\n~~~', 'Two.\n~~~json\n{"elapsed_minutes": 8}\n~~~',
                         "Three."])
    session = _play(save, narrator)
    session.take_turn("I wait")
    session.take_turn("I wait again")
    told = [m["content"] for m in narrator.prompts[1] if m["role"] == "assistant"]
    assert told[-1].startswith("*One.*") and json.loads(told[-1].split("~~~json")[1].strip("~\n")) == {"elapsed_minutes": 7}
    assert not narrator.asked
    session.rewind(1)
    with closing(sqlite3.connect(save[0])) as conn:
        kept = conn.execute("SELECT turn_id FROM Event_Log WHERE event_type = 'narrator_data'").fetchall()
    assert kept == [(1,)]
    # A new version of a text has no effect: no block is shown nor asked.
    session.regenerate_variant(1, [{"role": "user", "content": "x"}, {"role": "assistant", "content": "y"}], "I wait")
    assert "~~~json" not in str(narrator.prompts[-1])


@pytest.fixture
def places(tmp_path):
    from axiom.schema import create_universe_db

    db = str(tmp_path / "places.db")
    create_universe_db(db)
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.executemany("INSERT INTO Locations (location_id, name, scale) VALUES (?, ?, 'building')", [
            ("guild_hall", "The Bunker-Hunters' Guild Hall"), ("highport", "Highport"),
            ("east_gate", "East Gate"), ("west_gate", "West Gate"), ("cafe", "Café de l'Étoile")])
    return db


@pytest.mark.parametrize("said, place", [
    ("guild_hall", "guild_hall"), ("bunker_hunters_guild_hall", "guild_hall"), ("The Guild Hall", "guild_hall"),
    ("highport_streets", "highport"), ("cafe_etoile", "cafe"), ("gate", "gate"), ("moon_base", "moon_base"), ("", ""),
])
def test_a_place_is_recognised_by_its_name(places, said, place):
    assert resolve_location_id(places, said) == place


def test_a_place_out_of_the_map_shows_the_way_back(places):
    context = get_spatial_context(places, "moon_base")
    assert context["breadcrumb"] == "moon base" and len(context["known_places"]) == 5
    assert len(get_spatial_context(places, "highport")["known_places"]) == 4  # all but this one


@pytest.mark.parametrize("text, language", [
    ("Bonjour Maela, je cherche du travail", "French"), ("I draw my sword", "English"),
    ("Ich gehe in die Taverne", "German"), ("宿屋へ行く", "Japanese"), ("Я иду", "Russian"), ("ok", None), ("", None),
])
def test_the_language_of_the_player(text, language):
    assert guess_language(text) == language


def test_the_story_is_asked_in_the_language_of_the_player(save):  # noqa: F811
    answer = '...\n~~~json\n{"elapsed_minutes": 1}\n~~~'
    narrator = Narrator([answer] * 4)
    session = _play(save, narrator)
    session.take_turn("Je regarde dans la rue")
    session.take_turn("I travel to The Guild Hall.")  # a click on the map
    session.take_turn("Ok")  # too short to tell: the language of the messages before
    for prompt in narrator.prompts:
        assert "in French" in prompt[-1]["content"] and "in French" in prompt[-2]["content"]
    assert EventSourcer(save[0]).get_events(save[1], 0)[0]["payload"]["text"] == "Je regarde dans la rue"


def test_a_list_in_json_is_not_cut_by_the_default_limit():
    from axiom.backends.universal import UniversalClient

    client = UniversalClient("https://api.example.com/v1", "k", "plain-model")
    ask = [{"role": "user", "content": "x"}]
    assert client._get_payload(ask, stream=False, response_format="json")["max_tokens"] >= 8000
    assert client._get_payload(ask, stream=False)["max_tokens"] == 1024


@pytest.fixture
def bag(save):  # noqa: F811
    from mods.axiom.inventory.main import InventoryService  # noqa: F401  (loads the mod)

    with closing(sqlite3.connect(save[0])) as conn, conn:
        conn.execute("INSERT OR IGNORE INTO Locations (location_id, name, scale) VALUES ('inn', 'Inn', 'building')")
    return save


def _holder(save, change):  # noqa: F811
    from mods.axiom.inventory.main import validate_inventory_change

    ok, reason = validate_inventory_change(*save[:2], change)
    assert ok, reason
    return change.get("_pending_container") or change


def test_a_bought_object_is_carried_not_left_in_the_shop(bag):
    """The narrator fills location_id with the place of the scene."""
    from mods.axiom.inventory.main import InventoryService

    both = {"entity_id": "player", "location_id": "inn", "quantity": 1}
    for extra in ({}, {"container_name": "sac"}):
        held = _holder(bag, {**both, "item_id": "bread", "action": "add", **extra})
        assert (held["holder_kind"], held["holder_id"]) == ("entity", "player")
    chest = InventoryService.add(*bag[:2], "chest", holder_kind="location", holder_id="inn", is_container=True)
    held = _holder(bag, {**both, "item_id": "bread", "action": "add", "container_name": "chest"})
    assert (held["holder_kind"], held["holder_id"]) == ("instance", chest)  # that chest is in the inn
    InventoryService.add(*bag[:2], "lamp", holder_kind="location", holder_id="inn")
    held = _holder(bag, {**both, "item_id": "lamp", "action": "move", "dest_holder_kind": "entity", "dest_holder_id": "player"})
    assert held["holder_kind"] == "location"  # taken from the inn
    held = _holder(bag, {"location_id": "inn", "item_id": "coat", "action": "add"})
    assert held["holder_kind"] == "location"


def test_the_mini_dico_knows_the_characters_and_works_without_the_search_mod(bag):
    from axiom.mini_dico import answer_lore_question

    with closing(sqlite3.connect(bag[0])) as conn, conn:
        conn.execute("INSERT INTO Entities (entity_id, entity_type, name, description) VALUES ('m', 'npc', 'Maela', 'Innkeeper.')")
        conn.execute("INSERT INTO Session_Lore (entry_id, save_id, category, name, content) VALUES ('l', ?, 'News', 'War', 'It began.')",
                     (bag[1],))

    class Echo:
        def complete(self, messages, **_kwargs):
            return LLMResponse(messages[-1]["content"], None, "stop")

    answer = answer_lore_question(Echo(), None, "Who is Maela?", bag[1], db_path=bag[0])
    assert "Innkeeper." in answer and "It began." in answer


def _online(monkeypatch, answers):
    import httpx

    from axiom.backends import universal

    monkeypatch.setattr(universal, "_SEEN_REASONING", set())
    asked = []

    def answer(request):
        asked.append(json.loads(request.content))
        return httpx.Response(200, **answers[min(len(asked), len(answers)) - 1])

    client = universal.UniversalClient("https://api.example.com/v1", "k", "plain-model", allow_local_samplers=False)
    client._client = httpx.Client(base_url="https://api.example.com/v1", transport=httpx.MockTransport(answer))
    return client, asked


@pytest.mark.parametrize("stream", [False, True])
def test_a_model_that_only_reasoned_is_asked_again_with_more_room(monkeypatch, stream):
    def said(**message):
        reason = "stop" if message.get("content") else "length"
        if not stream:
            return {"json": {"choices": [{"message": message, "finish_reason": reason}]}}
        return {"text": "data: " + json.dumps({"choices": [{"delta": message, "finish_reason": reason}]}) + "\n\ndata: [DONE]\n\n"}

    client, asked = _online(monkeypatch, [said(reasoning_content="Hmm."), said(content="Rain.", reasoning_content="Hmm.")])
    ask = [{"role": "user", "content": "x"}]

    def play():
        return "".join(client.stream_tokens(ask, max_tokens=1000)) if stream else client.complete(ask, max_tokens=1000).narrative_text

    assert play() == "Rain." and play() == "Rain."
    assert [a["max_tokens"] for a in asked] == [1000, 5096, 5096]  # known from then on


def test_the_default_temperature_is_lower_without_min_p(monkeypatch):
    client, _ = _online(monkeypatch, [])
    ask = [{"role": "user", "content": "x"}]
    assert client._get_payload(ask, temperature=1.12)["temperature"] == 0.9
    assert client._get_payload(ask, temperature=1.3)["temperature"] == 1.3  # chosen by the player
    client.allow_local_samplers = True
    assert client._get_payload(ask, temperature=1.12)["temperature"] == 1.12


def test_the_creator_shows_a_working_way_to_change_a_stat(save):  # noqa: F811
    """The example given to the AI that writes mods is run as it is."""
    from axiom.kernel.loader import get_kernel_registry
    from mods.axiom.mod_creator.creator import build_system_prompt

    code = build_system_prompt().split("### Changing a stat")[1].split("```python\n")[1].split("```")[0]
    with closing(sqlite3.connect(save[0])) as conn, conn:
        conn.execute("INSERT OR IGNORE INTO Entities (entity_id, entity_type, name) VALUES ('player', 'player', 'Ann')")
        conn.execute("INSERT OR REPLACE INTO Entity_Stats VALUES ('player', 'Health', '3')")
        conn.execute("INSERT INTO Stat_Definitions (stat_id, name, description, value_type, parameters) "
                     "VALUES ('Health', 'Health', '', 'numeric', '{}')")
    registry = get_kernel_registry()
    registry.add_hook("axiom.step:after_step", "test.rain", lambda turn_ctx: exec(code, {"turn_ctx": turn_ctx}))
    seen = []
    try:
        session = _play(save, Narrator(['Rain.\n~~~json\n{"elapsed_minutes": 1}\n~~~'] * 2))
        for _ in range(2):
            session.take_turn("I wait")
            seen.append(float(EventSourcer(save[0]).read_all_stats(save[1])["player"]["Health"]))
    finally:
        registry.remove_hook("axiom.step:after_step", "test.rain")
    assert seen == [1, 0]


def test_the_example_mod_of_the_creator_passes_its_example_test(tmp_path):
    """Both are copied by the AI: they must work together."""
    import subprocess
    import sys
    from pathlib import Path

    from mods.axiom.mod_creator.creator import build_system_prompt

    blocks = [part.split("```")[0] for part in build_system_prompt().split("```python\n")[1:]]
    (tmp_path / "tests").mkdir()
    (tmp_path / "main.py").write_text(next(b for b in blocks if "hunger_section" in b), encoding="utf-8")
    (tmp_path / "tests" / "test_hunger.py").write_text(next(b for b in blocks if "spec_from_file" in b), encoding="utf-8")
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(tmp_path / "tests")],
                          cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stdout


def test_the_stand_in_offers_what_the_real_context_does():
    from axiom.kernel.context import ModContext
    from axiom.kernel.journal import ModJournal
    from axiom.kernel.kv_store import ModStore
    from axiom.testing.mod_fakes import FakeContext, FakeJournal, FakeStore
    from mods.axiom.mod_creator.creator import build_system_prompt

    def public(cls):
        return {name for name in dir(cls) if not name.startswith("_") and callable(getattr(cls, name))}

    told = set(re.findall(r"`ctx\.(\w+)\(", build_system_prompt()))
    assert told & public(ModContext) <= public(FakeContext)
    assert {"get", "set", "delete"} <= public(FakeStore) & public(ModStore)
    assert {"register_reducer", "emit", "state"} <= public(FakeJournal) & public(ModJournal)


# --- Hostile review and games of 30 to 40 turns (2026-12-24) ---


@pytest.mark.parametrize("text", ["Tell me more", "No, follow me", "Throw a stone as a distraction", "Die, monster!", "Cast a spell as a shield"])
def test_a_shared_word_does_not_change_the_language(save, text):  # noqa: F811
    answer = '...\n~~~json\n{"elapsed_minutes": 1}\n~~~'
    narrator = Narrator([answer] * 2)
    session = _play(save, narrator)
    session.take_turn("I draw my sword and I look at the door")
    session.take_turn(text)
    assert "writes in English" in narrator.prompts[1][-1]["content"]


def test_the_language_of_the_hero_does_not_count():
    from mods.axiom.turn.narrative_prompt import _player_language

    grouped = "[SIMULTANEOUS ACTIONS FOR THIS TICK]\n[Ann] INTENT: Je la suis dans la rue\n[Bob] INTENT: I will go with you and\nI do it"
    turns = [[{"role": "user", "content": grouped}]]
    assert _player_language({"Ann": "J'ouvre la porte avec mon épée", "Bob": "I look at the door and I wait"}, [], "Bob") == "French"
    assert _player_language({"Ann": "Ok", "Bob": "I look at the door and I wait"}, turns, "Bob") == "French"


@pytest.mark.parametrize("url, proxies, used", [
    ("http://localhost:1234/v1", {"http": "http://proxy:8080"}, False),
    ("http://192.168.1.20:5000", {"http": "http://proxy:8080"}, False),
    ("https://api.example.com/v1", {"https": "http://proxy:8080"}, True),
    ("https://api.example.com/v1", {"all": "socks5://127.0.0.1:1080"}, False),
])
def test_a_local_ai_is_never_reached_through_the_proxy(monkeypatch, url, proxies, used):
    import importlib.util

    from axiom.backends.transport import system_proxy

    monkeypatch.setattr("urllib.request.getproxies", lambda: proxies)
    monkeypatch.setattr("urllib.request.proxy_bypass", lambda _host: False)
    monkeypatch.setattr(importlib.util, "find_spec", lambda _name: None)
    assert system_proxy(url) is used


def test_the_block_shown_again_is_the_one_the_narrator_wrote(bag):
    written = {"inventory_changes": [{"entity_id": "player", "item_id": "torch", "action": "add", "container_name": "sack"}],
               "elapsed_minutes": 3}
    _play(bag, Narrator([f"Taken.\n~~~json\n{json.dumps(written)}\n~~~"])).take_turn("I take the torch")
    with closing(sqlite3.connect(bag[0])) as conn:
        kept = conn.execute("SELECT payload FROM Event_Log WHERE event_type = 'narrator_data'").fetchone()[0]
        assert conn.execute("SELECT COUNT(*) FROM Item_Instances WHERE item_id = 'torch'").fetchone() == (1,)
    assert json.loads(kept) == written


def test_every_past_answer_is_shown_with_a_block():
    from mods.axiom.turn.narrative_prompt import HISTORY_TURN_CAP, SHOWN_DATA_BLOCKS
    assert SHOWN_DATA_BLOCKS >= HISTORY_TURN_CAP


def test_objects_copied_from_a_past_block_or_placed_this_turn(bag):
    from mods.axiom.inventory.main import InventoryService

    knife = InventoryService.add(*bag[:2], "knife", holder_id="player")
    apple = InventoryService.add(*bag[:2], "apple", holder_id="player")
    drop = {"item_id": "knife", "action": "move", "entity_id": "player", "instance_id": apple,
            "dest_holder_kind": "location", "dest_holder_id": "inn"}
    assert _holder(bag, drop)["instance_id"] == knife
    statue = {"item_id": "statue", "action": "add", "entity_id": "player", "holder_kind": "location", "holder_id": "inn"}
    assert _holder(bag, statue)["holder_kind"] == "location"
    block = {"inventory_changes": [
        {"item_id": "chest", "action": "add", "location_id": "inn", "is_container": True},
        {"item_id": "gold", "action": "add", "entity_id": "player", "location_id": "inn", "container_name": "chest"},
        {"item_id": "torch", "action": "add", "entity_id": "player",
         "_pending_container": {"item_id": "chest", "name": "chest", "holder_kind": "location", "holder_id": "inn"}},
    ], "elapsed_minutes": 1}
    _play(bag, Narrator([f"Done.\n~~~json\n{json.dumps(block)}\n~~~"])).take_turn("I hide the gold")
    with closing(sqlite3.connect(bag[0])) as conn:
        chests = conn.execute("SELECT instance_id, holder_kind FROM Item_Instances WHERE item_id = 'chest'").fetchall()
        where = dict(conn.execute("SELECT item_id, holder_id FROM Item_Instances WHERE item_id IN ('gold', 'torch')").fetchall())
    assert len(chests) == 1 and chests[0][1] == "location"
    assert where == {"gold": chests[0][0], "torch": "player"}


@pytest.mark.parametrize("said", ["thieves_guild_hall", "road_to_highport", "ruins far from Highport", "宿屋2階", "Дом 5"])
def test_an_improvised_place_is_not_another_one(places, said):
    with closing(sqlite3.connect(places)) as conn, conn:
        conn.executemany("INSERT INTO Locations (location_id, name, scale) VALUES (?, ?, 'building')",
                         [("b2", "地下2階"), ("r5", "Район 5")])
    assert resolve_location_id(places, said) == said


def test_a_local_model_seen_reasoning_keeps_its_room(monkeypatch):
    from axiom.backends import universal

    client, _ = _online(monkeypatch, [])
    client.allow_local_samplers = True
    ask = [{"role": "user", "content": "x"}]
    assert client._get_payload(ask, max_tokens=1400)["max_tokens"] == 1400
    universal._SEEN_REASONING.add("plain-model")
    assert client._get_payload(ask, max_tokens=1400)["max_tokens"] == 5496


def test_blank_lines_are_not_an_answer(monkeypatch):
    def lines(*deltas):
        return {"text": "".join("data: " + json.dumps({"choices": [{"delta": d, "finish_reason": None}]}) + "\n\n" for d in deltas)
                + 'data: {"choices": [{"delta": {}, "finish_reason": "length"}]}\n\ndata: [DONE]\n\n'}

    client, asked = _online(monkeypatch, [lines({"reasoning": "Hmm"}, {"content": "\n\n"}),
                                          lines({"reasoning": "Hmm"}, {"content": "\n"}, {"content": "Rain"}, {"content": " falls."})])
    assert "".join(client.stream_tokens([{"role": "user", "content": "x"}], max_tokens=100)).strip() == "Rain falls."
    assert len(asked) == 2


def test_a_refused_file_does_not_block_the_next_tries(tmp_path):
    from mods.axiom.mod_creator.creator import generate_mod

    good = {"mod.toml": '[mod]\nid = "me.fog"\nversion = "0.1.0"\naxiom_api = 1\nname = "Fog"\n', "data/lore/fog.md":
            '+++\nname = "Fog"\ncategory = "World"\nkeywords = "fog"\n+++\nThick.\n'}
    answers = [{"mod_id": "me.fog", "files": {**good, "/data/lore/x.md": "x"}}, {"mod_id": "me.fog", "files": good}]

    class AI:
        def complete(self, _messages, **_kwargs):
            return LLMResponse("", answers.pop(0), "stop")

    done = generate_mod("fog", AI(), staged_mods_base_dir=tmp_path / "staged", target_mods_dir=tmp_path / "mods")
    assert done.validation_passed and not answers


def test_the_mini_dico_tells_the_latest_version(bag):
    from axiom.mini_dico import known_in_play

    with closing(sqlite3.connect(bag[0])) as conn, conn:
        conn.executemany("INSERT INTO Session_Lore (entry_id, save_id, category, name, content, origin_turn) VALUES (?, ?, '', 'King', ?, ?)",
                         [("a", bag[1], "He lives.", 1), ("b", bag[1], "He is dead.", 2)])
        conn.execute("INSERT INTO Entities (entity_id, entity_type, name, description, origin) VALUES ('h', 'npc', 'Hermit', 'Old.', 'runtime')")
        conn.execute("INSERT OR REPLACE INTO Save_Meta (key, value) VALUES ('mod_data', '{\"entities\": [\"h\"]}')")
    told = {e["name"]: e["content"] for e in known_in_play(*bag[:2])}
    assert told["King"] == "He is dead." and told["Hermit"] == "Old."
    assert [e["name"] for e in known_in_play(*bag[:2])].count("King") == 1


def test_the_memory_reads_the_player_and_finds_old_facts_again(save):  # noqa: F811
    """After 35 turns the narrator had forgotten the name of the sister and where the rope was."""
    from mods.axiom.living_memory.facts import Fact, insert_facts
    from mods.axiom.living_memory.living_memory import recent_narratives_since
    from mods.axiom.living_memory.recall import facts_about

    _play(save, Narrator(["Elle hoche la tête.\n~~~json\n{\"elapsed_minutes\": 1}\n~~~"])).take_turn("Ma sœur s'appelle Élodie")
    [(turn, text)] = recent_narratives_since(*save[:2], after_turn_id=0)
    assert turn == 1 and text == "[The player] Ma sœur s'appelle Élodie\nElle hoche la tête."

    insert_facts(*save[:2], 1, [Fact(statement="La sœur du joueur s'appelle Élodie."),
                                Fact(statement="Le joueur a caché sa corde sous une dalle.")])
    insert_facts(*save[:2], 20, [Fact(statement=f"Le joueur parle au marchand numéro {n}.") for n in range(20)])
    assert facts_about(*save[:2], 30, "Te souviens-tu du nom de ma sœur ?", 5)[0] == "La sœur du joueur s'appelle Élodie."
    assert facts_about(*save[:2], 30, "Où ai-je laissé ma corde ?", 5) == ["Le joueur a caché sa corde sous une dalle."]
    assert facts_about(*save[:2], 0, "ma corde", 5) == []  # never from the future


def _carry(bag, *blocks):
    """Play one turn per list of inventory changes; (item, root holder) of each instance after it."""
    session = _play(bag, Narrator([f"Done.\n~~~json\n{json.dumps({'elapsed_minutes': 1, **b})}\n~~~" for b in blocks]))
    for _ in blocks:
        session.take_turn("I do it")
    with closing(sqlite3.connect(bag[0])) as conn:
        rows = {r[0]: r[1:] for r in conn.execute("SELECT instance_id, item_id, holder_kind, holder_id, quantity FROM Item_Instances")}
        hints = conn.execute("SELECT COUNT(*) FROM Event_Log WHERE event_type = 'correction_hint'").fetchone()[0]

    def root(kind, holder):
        return root(*rows[holder][1:3]) if kind == "instance" else holder

    return sorted((r[0], root(r[1], r[2]), r[3]) for r in rows.values()), hints


def _add(item, holder="player", place="", **extra):
    return {"entity_id": holder, "location_id": place, "item_id": item, "action": "add", "quantity": 1, **extra}


def test_an_object_found_again_is_not_a_second_one(bag):
    """Seen in a game of 40 turns: the rope was in its hiding place and on the player."""
    hide = [{"item_id": "rope", "action": "remove", "entity_id": "player", "quantity": 1},
            _add("rope", "", "inn", container_name="floorboard")]
    items, _ = _carry(bag, {"inventory_changes": [_add("rope")]}, {"inventory_changes": hide}, {"inventory_changes": [_add("rope")]})
    assert ("rope", "player", 1) in items and [i[0] for i in items].count("rope") == 1


def test_an_object_put_down_by_an_add_leaves_the_player(bag):
    items, _ = _carry(bag, {"inventory_changes": [_add("arrow", quantity=5)]}, {"inventory_changes": [_add("arrow", "", "inn", quantity=2)]})
    assert items == [("arrow", "inn", 2), ("arrow", "player", 3)]


def test_someone_who_pays_gets_a_second_one(bag):
    pay = [{"entity_id": "player", "stat_key": "Coin", "delta": -5}]
    items, _ = _carry(bag, {"inventory_changes": [_add("rope", "", "inn")]}, {"inventory_changes": [_add("rope")], "state_changes": pay})
    assert items == [("rope", "inn", 1), ("rope", "player", 1)]


def test_hanging_an_object_on_a_belt_is_not_a_failure(bag):
    move = {"entity_id": "player", "item_id": "rope", "action": "move", "quantity": 1, "container_name": "belt"}
    items, hints = _carry(bag, {"inventory_changes": [_add("rope")]}, {"inventory_changes": [move]})
    assert items == [("belt", "player", 1), ("rope", "player", 1)] and hints == 0


def test_an_object_handed_over_leaves_its_owner(bag):
    with closing(sqlite3.connect(bag[0])) as conn, conn:
        conn.execute("INSERT INTO Entities (entity_id, entity_type, name, description) VALUES ('m', 'npc', 'Maela', 'Innkeeper.')")
        conn.executemany("INSERT OR REPLACE INTO State_Cache (save_id, entity_id, stat_key, stat_value) VALUES (?, ?, 'Location', 'inn')",
                         [(bag[1], "player"), (bag[1], "m")])
        conn.executemany("INSERT INTO Event_Log (save_id, turn_id, event_type, target_entity, payload) VALUES (?, 0, 'stat_set', ?, ?)",
                         [(bag[1], e, '{"stat_key": "Location", "value": "inn"}') for e in ("player", "m")])
    from mods.axiom.inventory.main import InventoryService
    InventoryService.add(*bag[:2], "locket", holder_id="m")
    items, _ = _carry(bag, {"inventory_changes": [_add("locket")]})
    assert items == [("locket", "player", 1)]


def test_moves_as_narrators_write_them(bag):
    """Seen with DeepSeek and Mistral: the taker is named, not the place; half of the destination is given."""
    with closing(sqlite3.connect(bag[0])) as conn, conn:
        conn.execute("INSERT INTO Event_Log (save_id, turn_id, event_type, target_entity, payload) "
                     "VALUES (?, 0, 'stat_set', 'player', '{\"stat_key\": \"Location\", \"value\": \"inn\"}')", bag[1:2])
        conn.execute("INSERT OR REPLACE INTO State_Cache (save_id, entity_id, stat_key, stat_value) VALUES (?, 'player', 'Location', 'inn')", bag[1:2])
    move = {"entity_id": "player", "item_id": "rope", "action": "move", "quantity": 1}
    hide = {**move, "location_id": "inn", "container_name": "floorboard", "dest_holder_kind": "location", "dest_holder_id": "inn"}
    take = {**move, "dest_holder_kind": "entity", "dest_holder_id": "player"}
    items, hints = _carry(bag, {"inventory_changes": [_add("rope")]}, {"inventory_changes": [hide]})
    assert items == [("floorboard", "inn", 1), ("rope", "inn", 1)] and hints == 0
    items, hints = _carry(bag, {"inventory_changes": [take]})
    assert items == [("floorboard", "inn", 1), ("rope", "player", 1)] and hints == 0
    items, hints = _carry(bag, {"inventory_changes": [{**move, "location_id": "inn", "dest_holder_kind": "location"}]})
    assert items == [("floorboard", "inn", 1), ("rope", "inn", 1)] and hints == 0
    items, hints = _carry(bag, {"inventory_changes": [{**move, "location_id": "inn"}]})  # picked up...
    assert ("rope", "player", 1) in items and hints == 0
    items, hints = _carry(bag, {"inventory_changes": [{**move, "location_id": "inn"}]})  # ... and put down
    assert ("rope", "inn", 1) in items and hints == 0
    items, hints = _carry(bag, {"inventory_changes": [{**take, "action": "remove"}]})
    assert ("rope", "player", 1) in items and hints == 0
    items, hints = _carry(bag, {"inventory_changes": [{**take, "item_id": "locket"}]})  # never written down before
    assert ("locket", "player", 1) in items and hints == 0
    lost = {**move, "item_id": "crown", "dest_holder_kind": "location", "dest_holder_id": "inn"}
    items, hints = _carry(bag, {"inventory_changes": [lost]})  # one cannot put down what one has not
    assert "crown" not in [i[0] for i in items] and hints == 1


# --- The world around the player (36 scripted games with a real AI) ---


def _at_ten_health(save):  # noqa: F811
    with closing(sqlite3.connect(save[0])) as conn, conn:
        conn.execute("INSERT OR IGNORE INTO Stat_Definitions (stat_id, name, value_type, parameters) "
                     "VALUES ('health', 'Health', 'numeric', '{\"min\": 0, \"max\": 100}')")
        conn.execute("INSERT OR IGNORE INTO Stat_Definitions (stat_id, name, value_type, parameters) "
                     "VALUES ('coin', 'Coin', 'numeric', '{\"min\": 0}')")
        for stat in ("Health", "Coin"):
            conn.execute("INSERT INTO Event_Log (save_id, turn_id, event_type, target_entity, payload) VALUES (?, 0, 'stat_set', 'player', ?)",
                         (save[1], json.dumps({"stat_key": stat, "value": "10"})))
            conn.execute("INSERT OR REPLACE INTO State_Cache (save_id, entity_id, stat_key, stat_value) VALUES (?, 'player', ?, '10')", (save[1], stat))


def test_a_deadly_blow_is_counted_but_money_is_not_owed(save):  # noqa: F811
    _at_ten_health(save)
    changes = [{"entity_id": "player", "stat_key": stat, "delta": -20} for stat in ("Health", "Coin")]
    _play(save, Narrator([f"Ouch.\n~~~json\n{json.dumps({'state_changes': changes, 'elapsed_minutes': 1})}\n~~~"])).take_turn("I jump")
    stats = EventSourcer(save[0]).read_all_stats(save[1])["player"]
    assert float(stats["Health"]) == 0 and float(stats["Coin"]) == 10


def test_the_clock_follows_the_story_after_a_night(save):  # noqa: F811
    from mods.axiom.time.main import TimeService

    system = TimeService.time_system(save[0])
    evening = system.minutes_until_clock(0, 1, 21, 0)
    # "720 minutes" of sleep from 21:00, but the story wakes at 6:30; a week of waiting stays a week.
    for minutes, clock in ((720, (6, 30)), (7 * 1440, (8, 0))):
        until = system.minutes_until_clock(evening, minutes, *clock)
        at = system.get_time_components(evening + until)
        assert (at.hour, at.minute) == clock and abs(until - minutes) <= 720


def test_the_narrator_knows_the_news_and_what_is_planned(save):  # noqa: F811
    with closing(sqlite3.connect(save[0])) as conn, conn:
        conn.execute("INSERT INTO Timeline (save_id, turn_id, in_game_time, description) VALUES (?, 0, 0, '[WORLD NEWS] The bridge fell.')", save[1:2])
        conn.execute("INSERT INTO Scheduled_Events (event_id, title, description, trigger_minute) VALUES ('e', 'The Eclipse', 'Dark.', 99999)")
    narrator = Narrator(['...\n~~~json\n{"elapsed_minutes": 1}\n~~~'])
    _play(save, narrator).take_turn("I read the newspaper")
    told = " ".join(m["content"] for m in narrator.prompts[0])
    assert "The bridge fell." in told and "The Eclipse (in 69 days)" in told and "HAPPENING NOW" not in told


def test_the_dead_do_not_heal_but_mana_comes_back():
    from mods.core.stat_dynamics.stat_dynamics import apply_entity_tick, parse_dynamics

    dyn = parse_dynamics({"min": 0, "max": 100, "dynamics": {"temporary": True, "kind": "heal", "heal_minutes": 600}})
    stats = {"Santé": "0", "Mana": "0", "Hit Points": "5"}
    table = {key.lower(): dyn for key in stats}
    apply_entity_tick(stats, table, elapsed_minutes=60, now_minutes=60, stat_events=[], entity_id="x")
    assert stats["Santé"] == "0" and float(stats["Mana"]) > 0 and float(stats["Hit Points"]) > 5
