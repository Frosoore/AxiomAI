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
    assert told[-1].startswith("One.") and json.loads(told[-1].split("~~~json")[1].strip("~\n")) == {"elapsed_minutes": 7}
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
    assert get_spatial_context(places, "highport")["known_places"] == []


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
