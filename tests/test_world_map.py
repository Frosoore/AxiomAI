"""The map as the player knows it, and journeys (TICKET-171)."""

import io
import json

import pytest

from axiom.cli.play import play_loop
from axiom.compile import CompileError, compile_universe
from axiom.decompile import decompile_universe
from axiom.saves import fork_save
from axiom.savestore import create_save
from axiom.session import Session
from axiom.testing.golden_harness import ScriptedLLMBackend, ScriptedTurnResponse
from axiom.world_map import TravelError, map_rules_from_toml, plan_travel, told_duration

PLACES = {"town": ("Highbury", None), "inn": ("The Red Inn", "town"), "cellar": ("The Cellar", "inn"),
          "mill": ("The Old Mill", None), "crypt": ("The Lost Crypt", None), "tower": ("The Grey Tower", None)}
ROADS = [("inn", "cellar", 0), ("inn", "mill", 8), ("mill", "crypt", 2), ("crypt", "tower", 1)]


def _world(root, more=""):
    (root / "locations").mkdir(parents=True)
    (root / "stats").mkdir()
    (root / "entities").mkdir()
    (root / "universe.toml").write_text('[meta]\nname = "Map"\n\n[narrative]\nsystem_prompt = "Tell."\n')
    (root / "stats/definitions.toml").write_text(
        '[[definitions]]\nstat_id = "Location"\nname = "Location"\nvalue_type = "categorical"\n')
    for who, kind, name in (("player", "player", "Hero"), ("ann", "npc", "Ann"), ("bob", "npc", "Bob")):
        place = "mill" if who == "bob" else "inn"
        (root / f"entities/{who}.toml").write_text(
            f'entity_id = "{who}"\nentity_type = "{kind}"\nname = "{name}"\n\n[stats]\nLocation = "{place}"\n')
    text = more + "".join(
        f'\n[[locations]]\nlocation_id = "{i}"\nname = "{n}"\nscale = "poi"\ndescription = "About {n}."\n'
        + (f'parent_id = "{p}"\n' if p else "") for i, (n, p) in PLACES.items())
    text += "".join(f'\n[[connections]]\nsource_id = "{a}"\ntarget_id = "{b}"\ndistance_km = {k}\n'
                    for x, y, k in ROADS for a, b in ((x, y), (y, x)))
    (root / "locations/map.toml").write_text(text)
    return root


@pytest.fixture
def game(tmp_path):
    from axiom.kernel import loader
    loader.bootstrap_all_mods()

    def make(more=""):
        db = compile_universe(_world(tmp_path / "w", more), tmp_path / "w.db", force=True)
        save = create_save(str(db), "Hero", "Normal")
        llm = ScriptedLLMBackend([])
        session = Session(str(save["db_path"]), save["save_id"], llm=llm)
        seen = []
        stream, complete = llm.stream_tokens, llm.complete
        llm.complete = lambda m, *a, **k: (seen.append(m), complete(m, *a, **k))[1]
        llm.stream_tokens = lambda m, *a, **k: (seen.append(m), stream(m, *a, **k))[1]

        def turn(told="You wait.", to=None, minutes=10, **more_args):
            changes = [{"entity_id": "player", "stat_key": "Location", "value": to}] if to else []
            answer = ScriptedTurnResponse([told], {"state_changes": changes, "inventory_changes": [], "elapsed_minutes": minutes})
            llm.responses[:] = [answer, answer]
            llm._index = 0
            return session.take_turn("I act", **more_args)

        turn.session, turn.seen, turn.llm = session, seen, llm
        return turn

    return make


def _states(session, **k):
    return {p["id"]: p["state"] for p in session.world_map(**k)["places"]}


def test_the_map_grows_with_the_story_and_follows_a_rewind(game):
    turn = game()
    session = turn.session
    start = {"town": "visited", "inn": "here", "cellar": "heard", "mill": "heard"}
    assert _states(session) == start
    told = {p["id"]: p for p in session.world_map()["places"]}
    assert told["inn"]["people"] == [{"id": "ann", "name": "Ann"}] and told["inn"]["description"]
    assert told["mill"]["description"] == "" and told["mill"]["people"] == []  # Bob is there: not known yet
    turn(to="mill")
    assert _states(session) == {**start, "inn": "visited", "mill": "here", "crypt": "heard"}
    turn("Someone speaks of the Grey Tower.")
    assert _states(session)["tower"] == "heard"
    copy = Session(session.db_path, fork_save(session.db_path, session.save_id, at_turn=1), llm=turn.llm)
    assert _states(copy) == _states(session, turn_id=1) and "tower" not in _states(copy)
    session.rewind(0)
    assert _states(session) == start


def test_roads_say_their_length_and_their_duration(game):
    turn = game('[travel]\nspeed_kmh = 2\n')
    roads = {frozenset((p["from"], p["to"])): (p["distance_km"], p["minutes"]) for p in turn.session.world_map()["paths"]}
    assert roads == {frozenset(("inn", "cellar")): (0, 5), frozenset(("inn", "mill")): (8, 240)}


def test_a_place_that_the_story_invents_is_on_the_map(game):
    turn = game()
    turn(to="hidden_cove")
    place = next(p for p in turn.session.world_map()["places"] if p["state"] == "here")
    assert (place["id"], place["name"], place["x"]) == ("hidden_cove", "Hidden cove", None)


def test_a_journey_arrives_and_takes_its_time(game):
    turn = game()
    turn(to="mill", minutes=200)
    result = turn("You walk.", minutes=3, travel_to="crypt")
    assert turn.session.world_map()["here"] == "crypt" and result.elapsed_minutes == 30
    asked = "\n".join(m["content"] for m in turn.seen[-1])
    assert "The player goes to The Lost Crypt (ID: crypt), 2 km, about 30 min" in asked
    turn("You go back.", minutes=200, travel_to="inn")
    assert "by way of mill" in "\n".join(m["content"] for m in turn.seen[-1])
    turn("You wait.")
    assert "The player goes to" not in "\n".join(m["content"] for m in turn.seen[-1])


def test_the_narrator_may_stop_the_player_and_tell_a_horse(game):
    turn = game()
    result = turn("A flood bars the road.", to="inn", travel_to="mill", minutes=30)
    assert turn.session.world_map()["here"] == "inn" and result.elapsed_minutes == 30
    assert turn("You ride.", to="mill", minutes=25).elapsed_minutes == 25  # 19 km/h
    assert turn("You blink.", to="inn", minutes=1).elapsed_minutes == 120


@pytest.mark.parametrize("goal,code", [("inn", "already_here"), ("tower", "unknown_place"), ("moon", "unknown_place")])
def test_a_journey_that_cannot_start_asks_nothing(game, goal, code):
    turn = game()
    with pytest.raises(TravelError) as err:
        turn(travel_to=goal)
    assert err.value.code == code and not turn.seen and turn.session.turn_id == 0


def test_no_known_way(game):
    turn = game()
    turn("Someone speaks of the Grey Tower.")
    with pytest.raises(TravelError) as err:
        turn(travel_to="tower")
    assert err.value.code == "no_way"


def test_encounters_are_drawn_again_the_same(game):
    turn = game('[[encounters]]\nbetween = ["inn", "mill"]\nchance = 0.5\ntext = "Wolves."\n'
                '\n[[encounters]]\nplace = "town"\nchance = 0\ntext = "Never."\n')
    s = turn.session
    drawn = [plan_travel(s.db_path, s.save_id, t, "mill")["encounter"] for t in range(1, 60)]
    assert drawn == [plan_travel(s.db_path, s.save_id, t, "mill")["encounter"] for t in range(1, 60)]
    assert 15 < drawn.count("Wolves.") < 45 and "Never." not in drawn
    assert plan_travel(s.db_path, s.save_id, 1, "cellar")["encounter"] == ""


@pytest.mark.parametrize("text", [
    {"travel": {"speed_kmh": 0}}, {"travel": {"speed": 3}}, {"encounters": [{"text": "x"}]},
    {"encounters": [{"place": "a", "text": "x", "chance": 3}]},
    {"connections": [{"source_id": "a", "target_id": "b", "minutes": -1}]},
])
def test_wrong_map_rules_are_told(text):
    with pytest.raises(ValueError):
        map_rules_from_toml(text)


def test_the_map_rules_survive_an_export(tmp_path):
    more = '[travel]\nspeed_kmh = 30.0\n\n[[encounters]]\nplace = "inn"\nchance = 0.5\ntext = "Rain."\n'
    source = _world(tmp_path / "w", more)
    file = source / "locations/map.toml"
    file.write_text(file.read_text().replace('target_id = "cellar"\ndistance_km = 0', 'target_id = "cellar"\ndistance_km = 0\nminutes = 1'))
    first = compile_universe(source, tmp_path / "a.db", force=True)
    decompile_universe(first, tmp_path / "out")
    second = compile_universe(tmp_path / "out", tmp_path / "b.db", force=True)
    from axiom.schema import get_connection
    rules = []
    for db in (first, second):
        with get_connection(str(db)) as conn:
            rules.append(json.loads(conn.execute("SELECT value FROM Universe_Meta WHERE key = 'map_rules';").fetchone()[0]))
    assert rules[0] == rules[1] and rules[0]["minutes"] == [["inn", "cellar", 1]]
    file.write_text(file.read_text().replace("chance = 0.5", "chance = 5"))
    with pytest.raises(CompileError):
        compile_universe(source, tmp_path / "c.db", force=True)


def test_the_map_in_the_terminal(game):
    turn = game()
    answer = ScriptedTurnResponse(["You walk."], {"state_changes": [], "inventory_changes": [], "elapsed_minutes": 5})
    turn.llm.responses[:] = [answer] * 4
    out, err, lines = io.StringIO(), io.StringIO(), iter(["/map", "/go moon", "/go old mill", "/map", "/quit"])
    play_loop(turn.session, player_id="player", read=lambda _p="": next(lines), out=out, err=err)
    assert "The Red Inn (you are here)" in out.getvalue() and "The Old Mill (heard, 2 h away)" in out.getvalue()
    assert "The Old Mill (you are here)" in out.getvalue() and "You do not know this place" in err.getvalue()


def test_durations_as_told():
    assert [told_duration(m) for m in (5, 89, 120, 60 * 24 * 19)] == ["5 min", "89 min", "2 h", "19 days"]
