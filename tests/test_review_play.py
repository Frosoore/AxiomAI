"""What the AI answers is told and recorded faithfully (hostile review of 2026-12-24, lot B)."""

import json
import sqlite3
import threading
from contextlib import closing
from types import SimpleNamespace

import httpx
import pytest

from axiom.backends.base import GenerationCancelled, LLMConnectionError, LLMResponse
from axiom.backends.universal import UniversalClient
from axiom.savestore import create_save
from axiom.schema import create_universe_db
from tests.test_review_saves import FakeAI, _session, _turns, save  # noqa: F401  (fixture)

parse = FakeAI.parse_tool_call


def _sql(save, query, *args):
    with closing(sqlite3.connect(save[0])) as conn:
        rows = conn.execute(query, args).fetchall()
        conn.commit()
    return rows


@pytest.mark.parametrize("prose", [
    "[He bows.] The door opens. {A sign} It reads [1, 2, 3].",
    "He hands you a note:\n```\nMeet me at dawn.\n```\nThen he leaves.",
    "The runes say [\"fire\", \"ice\"]. Nothing moves.",
])
def test_brackets_and_blocks_of_the_story_stay(prose):
    assert parse(prose) == (prose, None)
    text, call = parse(prose + '\n~~~json\n{"state_changes": []}\n~~~')
    assert text == prose and call == {"state_changes": []}
    text, call = parse(prose + ' {"state_changes": [], "elapsed_minutes": 3}')
    assert text == prose and call["elapsed_minutes"] == 3


@pytest.mark.parametrize("end", ["*He smiles.*", "Wait…", "「行くぞ。」", "_Never!_", "(Gone.)"])
def test_a_finished_sentence_is_never_cut(end):
    assert LLMResponse._trim_incomplete_sentence("First. " + end) == "First. " + end
    assert LLMResponse._trim_incomplete_sentence("First. Then he") == "First."


def _universal(body, cancel=None):
    client = UniversalClient(base_url="http://x/v1", api_key="k", model_name="m")
    client._client = httpx.Client(
        base_url="http://x/v1", transport=httpx.MockTransport(lambda _r: httpx.Response(200, text=body)))
    client.cancel_event = cancel
    return client


def _chunk(text):
    return "data: " + json.dumps({"choices": [{"delta": {"content": text}}]}) + "\n\n"


def test_stream_errors_cuts_and_stop_are_seen():
    with pytest.raises(LLMConnectionError, match="overloaded"):
        list(_universal(_chunk("Hi") + 'data: {"error": {"message": "overloaded"}}\n\n').stream_tokens([]))
    cut = _universal(_chunk("Hi. And"))
    assert list(cut.stream_tokens([])) == ["Hi. And"] and cut.last_finish_reason == "length"
    stop = threading.Event()
    tokens = _universal(_chunk("a") + _chunk("b") + "data: [DONE]\n\n", stop).stream_tokens([])
    assert next(tokens) == "a"
    stop.set()
    with pytest.raises(GenerationCancelled):
        next(tokens)


def test_a_turn_without_story_is_not_recorded(save):  # noqa: F811
    session = _session(save)
    session._llm.answers = ["", ""]  # an empty answer is asked once more
    with pytest.raises(LLMConnectionError):
        session.take_turn("I open the door")
    assert _turns(save) == [] and session.turn_id == 0


def test_items_of_every_alphabet_and_nested_moves(save):  # noqa: F811
    from mods.axiom.inventory.inventory import _slug_item_id, add_item, inventory_at, load_inventory_tree
    from mods.axiom.inventory.main import handle_inventory_changes

    names = ["меч", "щит", "剑", "盾", "Épée"]
    assert len({_slug_item_id(n) for n in names}) == len(names)
    db, sid = save
    from axiom.schema import get_connection
    with get_connection(db) as conn:
        bag = add_item(conn, sid, "bag", holder_kind="entity", holder_id="player", is_container=True)
        add_item(conn, sid, "coin", quantity=5, holder_kind="instance", holder_id=bag)
        conn.commit()
    from axiom.turn_batch import TurnWriteBatch
    ctx = SimpleNamespace(db_path=db, save_id=sid, player_entity_id="player", inventory_changes=[],
                          write_batch=TurnWriteBatch(), queue_correction=lambda r: pytest.fail(r))
    handle_inventory_changes([
        {"action": "move", "item_id": "coin", "quantity": 2, "dest_holder_kind": "entity", "dest_holder_id": "bob"},
        {"action": "remove", "item_id": "coin", "quantity": 1},
    ], ctx)
    with get_connection(db) as conn:
        ctx.write_batch.commit_all(conn, sid, 1)
    rows = dict(_sql(save, "SELECT holder_id, quantity FROM Item_Instances WHERE item_id = 'coin'"))
    assert rows == {"bob": 2, bag: 2}


def test_slow_healing_adds_up():
    from mods.core.stat_dynamics.stat_dynamics import heal_toward
    from axiom.textfmt import fmt_num
    dyn = {"min": 0, "max": 100, "heal_minutes": 100000, "resting": 100}
    value = 50.0
    for _ in range(100):
        nxt = heal_toward(value, dyn, 5)
        value = float(f"{nxt:.8f}" if fmt_num(nxt) == fmt_num(value) else fmt_num(nxt))
    assert value > 50.2


def test_words_and_numbers_do_not_mix(save):  # noqa: F811
    from axiom.rules import RulesEngine
    from mods.axiom.world.main import _validate_change

    assert RulesEngine([])._evaluate_conditions(
        {"stat": "HP", "comparator": "<=", "value": 0}, {"HP": "wounded"}) is False
    ok, reason = _validate_change(save[0], "bob", "HP", None, "wounded", {"bob": {"HP": "10"}}, {"hp"})
    assert not ok and "number" in reason


def test_lore_noted_twice_is_sent_once_and_only_when_needed(save):  # noqa: F811
    from mods.axiom.turn.arbitrator import ArbitratorEngine

    for turn, content in ((1, "old"), (4, "new")):
        _sql(save, "INSERT INTO Session_Lore (entry_id, save_id, category, name, keywords, content, origin_turn) "
                   "VALUES (?, ?, 'General', 'Oath', 'oath', ?, ?)", f"o{turn}", save[1], content, turn)
    engine = ArbitratorEngine(save[0])
    assert engine._fetch_relevant_lore(save[1], "I eat") == []
    assert [e["content"] for e in engine._fetch_relevant_lore(save[1], "my oath")] == ["new"]


def test_regeneration_knows_the_world_and_who_acted(save):  # noqa: F811
    db, sid = save
    _sql(save, "INSERT INTO Universe_Meta VALUES ('global_lore', 'The moon is green.')")
    _sql(save, "UPDATE Saves SET player_persona = 'A retired thief'")
    session = _session(save)
    session.take_turn("I greet bob")
    prompts = []
    session._llm.stream_tokens = lambda messages, **_k: prompts.append(messages) or iter(["Again."])
    session.regenerate_variant(1, [], "I greet bob", player_id="wrong")
    text = "\n".join(m["content"] for m in prompts[0])
    assert "The moon is green." in text and "A retired thief" in text and "HP" in text
    assert "wrong" not in text and "I greet bob" in text


def test_the_universe_temperature_is_used(save):  # noqa: F811
    seen = []
    session = _session(save)
    complete = session._llm.complete
    session._llm.complete = lambda messages, **k: seen.append(k.get("temperature")) or complete(messages, **k)
    session.take_turn("a")
    _sql(save, "INSERT OR REPLACE INTO Universe_Meta VALUES ('llm_temperature', '0.33')")
    seen_before = list(seen)
    session.take_turn("b")
    assert 0.33 not in seen_before and 0.33 in seen


def test_a_tavern_card_with_holes_becomes_a_game_with_the_player_name(tmp_path):
    from mods.axiom.sillytavern.main import parse_st_card

    card = tmp_path / "c.json"
    card.write_text(json.dumps({"name": "Mia", "description": None, "personality": 3, "first_mes": "Hi {{user}}, I am {{char}}.",
                                "alternate_greetings": [None], "character_book": {"entries": {"1": {"keys": [1, None], "content": None}}}}),
                    encoding="utf-8-sig")
    data = parse_st_card(card)
    assert data["description"] == "" and data["personality"] == "3"
    assert data["character_book"]["entries"][0]["keys"] == ["1"]
    universe = tmp_path / "u" / "U.db"
    universe.parent.mkdir()
    create_universe_db(str(universe))
    with closing(sqlite3.connect(universe)) as conn:
        conn.execute("INSERT INTO Universe_Meta VALUES ('first_message', ?)", (data["first_mes"],))
        conn.commit()
    info = create_save(str(universe), r"An\1n", "Normal")
    payload = _sql((info["db_path"],), "SELECT payload FROM Event_Log WHERE event_type='narrative_text'")[0][0]
    assert json.loads(payload)["variants"] == [r"Hi An\1n, I am Mia."]


def test_mod_creator_says_when_the_answer_was_cut():
    from mods.axiom.mod_creator.creator import generate_mod

    llm = SimpleNamespace(complete=lambda *_a, **k: LLMResponse(narrative_text='{"mod_id"', finish_reason="length")
                          if k["max_tokens"] >= 8000 else pytest.fail("limit too low"))
    with pytest.raises(ValueError, match="too long"):
        generate_mod("x", llm_backend=llm)


def test_every_way_on_the_map_of_myria_goes_back(tmp_path):
    from pathlib import Path
    from axiom.compile import compile_universe

    db = compile_universe(Path(__file__).parent.parent / "universes" / "Myria", tmp_path / "m.db", force=True)
    ways = set(_sql((str(db),), "SELECT source_id, target_id FROM Location_Connections"))
    assert ways and all((b, a) in ways for a, b in ways)


def test_the_proxy_of_the_network_is_used(monkeypatch):
    for name in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy", "HTTP_PROXY", "http_proxy", "NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)

    def proxied(url):
        client = UniversalClient(url, "k", "m")
        return client._client._transport_for_url(httpx.URL(url)) is not client._client._transport

    assert not proxied("https://api.example.com/v1")
    monkeypatch.setenv("https_proxy", "http://127.0.0.1:9")
    monkeypatch.setenv("no_proxy", "localhost,127.0.0.1")
    assert proxied("https://api.example.com/v1")
    assert not proxied("http://localhost:11434/v1")
