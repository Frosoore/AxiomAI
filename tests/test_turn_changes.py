"""What a turn counted: shown to the player, corrected in one click, and an object that
could not be paid for stays where it was (TICKET-169)."""

import pytest

from axiom.compile import compile_universe
from axiom.kernel import loader
from axiom.savestore import create_save
from axiom.schema import get_connection
from axiom.session import Session
from axiom.testing.golden_harness import ScriptedLLMBackend, ScriptedTurnResponse
from axiom.turn_changes import ChangeError
from functools import cache
from pathlib import Path
from tempfile import TemporaryDirectory


@cache
def _myria() -> bytes:
    with TemporaryDirectory() as tmp:
        source = Path(__file__).resolve().parent.parent / "universes" / "Myria"
        return Path(compile_universe(source, Path(tmp) / "myria.db", force=True)).read_bytes()


@pytest.fixture
def play(tmp_path):
    """play(told, stats, objects): one more turn of a game of Myria, where the hero has 50 Coin."""
    uni = tmp_path / "myria.db"
    uni.write_bytes(_myria())
    with get_connection(str(uni)) as conn:
        conn.execute("INSERT OR REPLACE INTO Entities (entity_id, entity_type, entity_role, name, is_active) "
                     "VALUES ('player', 'player', 'player', 'Hero', 1);")
        conn.executemany("INSERT OR REPLACE INTO Entity_Stats (entity_id, stat_key, stat_value) VALUES ('player', ?, ?);",
                         [("Health", "100"), ("Coin", "50"), ("Location", "gilded_compass")])
        conn.commit()
    loader.bootstrap_all_mods()
    made = create_save(str(uni), "Hero", "Normal")
    db, sid = made["db_path"], made["save_id"]
    responses: list = []
    llm = ScriptedLLMBackend(responses)

    class Game:
        session = Session(str(db), sid, llm=llm)

        def __call__(self, told, stats=(), objects=()):
            turn = ScriptedTurnResponse([told], {
                "state_changes": [{"entity_id": e, "stat_key": k, "delta": d} for e, k, d in stats],
                "inventory_changes": [{"quantity": 1, **o} for o in objects], "elapsed_minutes": 5})
            llm.__init__([turn, turn])
            self.result = self.session.take_turn("I act")
            return self.session.turn_changes()

        def owned(self, who="player"):
            with get_connection(self.session.db_path) as conn:
                return {r[0]: r[1] for r in conn.execute(
                    "SELECT item_id, quantity FROM Item_Instances WHERE holder_id = ?;", (who,))}

        def stat(self, key, who="player"):
            return self.session.current_stats()[who][key]

    return Game()


SWORD = {"entity_id": "player", "item_id": "iron_sword", "action": "add"}


def test_the_turn_says_what_it_counted(play):
    changes = play("The hero buys a sword.", [("player", "Coin", -10)], [SWORD])
    stat = next(c for c in changes if c["kind"] == "stat" and c["stat"] == "Coin")
    item = next(c for c in changes if c["kind"] == "item")
    assert (stat["before"], stat["after"], stat["entity_name"], stat["counted"]) == ("50", "40", "Hero", True)
    assert (item["action"], item["item_id"], item["to_name"], item["can_change"]) == ("add", "iron_sword", "Hero", True)
    assert play.session.get_state_snapshot()["turn_changes"] == changes


def test_one_click_undoes_and_another_does_it_again(play):
    changes = play("The hero buys a sword.", [("player", "Coin", -10)], [SWORD])
    for change in changes:
        play.session.set_change_counted(change["id"], False)
    assert play.stat("Coin") == "50" and not play.owned()
    again = play.session.turn_changes()
    assert [c["counted"] for c in again] == [False] * len(changes)
    assert (again[0]["before"], again[0]["after"]) == (changes[0]["before"], changes[0]["after"])
    for change in changes:
        play.session.set_change_counted(change["id"], True)
    assert play.stat("Coin") == "40" and play.owned() == {"iron_sword": 1}
    with get_connection(play.session.db_path) as conn:
        assert not conn.execute("SELECT 1 FROM Event_Log WHERE event_type = 'correction_hint';").fetchone()


def test_the_correction_lasts(play):
    """The next turn, a copy of the game and a rewind all start from the corrected records."""
    changes = play("The hero buys a sword.", [("player", "Coin", -10)], [SWORD])
    for change in changes:
        play.session.set_change_counted(change["id"], False)
    play("Nothing.", [("player", "Coin", -5)])
    assert play.stat("Coin") == "45"
    with pytest.raises(ChangeError) as err:
        play.session.set_change_counted(changes[0]["id"], True)
    assert err.value.code == "too_old"
    assert not play.session.turn_changes(1)[0]["can_change"]
    play.session.rewind(1)
    assert play.stat("Coin") == "50" and not play.owned()


def test_an_object_given_away_comes_back(play):
    play("Found.", objects=[SWORD])
    with get_connection(play.session.db_path) as conn:
        npc = conn.execute("SELECT entity_id FROM Entities WHERE entity_type = 'npc' LIMIT 1;").fetchone()[0]
    changes = play("Given.", objects=[{**SWORD, "action": "move", "dest_holder_kind": "entity", "dest_holder_id": npc}])
    assert play.owned(npc) == {"iron_sword": 1} and changes[0]["from_name"] == "Hero"
    play.session.set_change_counted(changes[0]["id"], False)
    assert play.owned() == {"iron_sword": 1} and not play.owned(npc)


def test_what_cannot_be_paid_is_not_owned(play):
    """The narrator let the hero buy for 80 a sword they cannot afford: neither side of the sale happens."""
    with get_connection(play.session.db_path) as conn:
        seller = conn.execute(
            "SELECT s.entity_id FROM Entity_Stats s JOIN Entities e USING (entity_id) WHERE e.entity_type = 'npc' "
            "AND s.stat_key = 'Coin' LIMIT 1;").fetchone()
    stats = [("player", "Coin", -80)] + ([(seller[0], "Coin", 80)] if seller else [])
    changes = play("The hero buys a sword.", stats, [SWORD])
    assert changes == [] and not play.owned() and play.stat("Coin") == "50"
    assert "iron_sword" in str(play.result.rejected_changes)


def test_a_payment_refused_beside_one_accepted_takes_nothing_away(play):
    play("Bought, then a too dear one.", [("player", "Coin", -10), ("player", "Coin", -80)], [SWORD])
    assert play.owned() == {"iron_sword": 1} and play.stat("Coin") == "40"


def test_the_player_learns_nothing_of_strangers(play):
    with get_connection(play.session.db_path) as conn:
        far = conn.execute(
            "SELECT s.entity_id FROM Entity_Stats s JOIN Entities e USING (entity_id) WHERE e.entity_type = 'npc' AND "
            "s.stat_key = 'Location' AND s.stat_value != 'gilded_compass' LIMIT 1;").fetchone()[0]
    changes = play("Elsewhere.", [(far, "Health", -5), ("player", "Coin", -1)])
    assert [c["entity_id"] for c in changes] == ["player"]


def test_an_object_given_by_a_mod_goes_with_the_turn(play):
    """`add_in_turn`: nothing is written when the turn fails."""
    registry = play.session.kernel_registry
    inventory = registry.get_service("inventory")
    registry.add_hook("axiom.step:gather_context", "test.gift", lambda ctx: inventory.add_in_turn(ctx, "apple", 2))
    try:
        broken = play.session._llm.complete
        play.session._llm.complete = lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("down"))
        with pytest.raises(Exception):
            play.session.take_turn("I act")
        assert not play.owned()
        play.session._llm.complete = broken
        assert play("Here.")[0]["item_id"] == "apple" and play.owned() == {"apple": 2}
    finally:
        registry.purge_mod("test.gift")


def test_the_clock_can_go_back(play):
    """A mod may turn back time: the screen and the next turn follow it."""
    from axiom.db_helpers import get_current_time

    registry = play.session.kernel_registry
    registry.add_hook("axiom.step:response_parsed", "test.clock", lambda ctx: setattr(ctx, "new_time", ctx.total_mins - 100))
    try:
        start = get_current_time(play.session.db_path, play.session.save_id)
        play("Back."), play("Back.")
        assert get_current_time(play.session.db_path, play.session.save_id) == start - 200
    finally:
        registry.purge_mod("test.clock")


def test_a_final_filter_may_ask_for_the_turn(play):
    registry = play.session.kernel_registry
    registry.add_to_slot("axiom.turn:final_text_filter", "test.filter", lambda text, turn: f"{text} [{turn.turn_id}]")
    registry.add_to_slot("axiom.turn:final_text_filter", "test.filter", lambda text: f"{text}!")
    try:
        play("Hello.")
        assert play.result.narrative_text.endswith("Hello. [1]!")
        assert play.session.regenerate_variant(1, [], "I act")
    finally:
        registry.purge_mod("test.filter")


def test_what_time_does_by_itself_is_not_a_change_of_the_turn(play):
    """A wound that heals by a hundredth every minute filled the list at every turn of a long game."""
    changes = play("A blow.", [("player", "Health", -20)])
    assert [(c["before"], c["after"]) for c in changes if c["kind"] == "stat" and c["stat"] == "Health"] == [("100", "80")]
    assert not [c for c in play("The rain falls.") if c["kind"] == "stat"]


def test_a_value_put_back_within_its_limits_is_shown_as_it_ends(play):
    assert not [c for c in play("Rest.", [("player", "Health", 30)]) if c["kind"] == "stat"]
    play("A blow.", [("player", "Health", -20)])
    shown = [(c["before"], c["after"]) for c in play("Rest.", [("player", "Health", 60)]) if c["kind"] == "stat"]
    assert shown == [("80", "100")]


def test_an_object_received_then_put_away_is_one_object(play):
    play("The old man slides the key to you.", objects=[{"entity_id": "player", "item_id": "rusty_key", "action": "add"}])
    [again] = play("You put the key in your pocket.", objects=[{"entity_id": "player", "item_id": "rusty_key", "action": "add"}])
    assert (play.owned(), again["counted"]) == ({"rusty_key": 1}, False)
    play.session.set_change_counted(again["id"], True)  # it was a second one after all
    assert play.owned() == {"rusty_key": 2}
    play.session.set_change_counted(again["id"], False)
    play("You wait.")
    play("You find another one.", objects=[{"entity_id": "player", "item_id": "rusty_key", "action": "add"}])
    assert play.owned() == {"rusty_key": 2}


def test_a_second_one_that_is_paid_for_counts(play):
    for _ in range(2):
        play("You buy a loaf.", [("player", "Coin", -1)], [{"entity_id": "player", "item_id": "loaf", "action": "add"}])
    assert play.owned() == {"loaf": 2}


def test_after_a_night_the_narrator_knows_that_the_ship_has_left(play):
    from types import SimpleNamespace

    from mods.axiom.time.main import hour_note

    def note():
        s = play.session
        return hour_note(SimpleNamespace(time_ctx="Day 2, 07:00", db_path=s.db_path, save_id=s.save_id, turn_id=s.turn_id + 1,
                                         total_mins=0))["text"]

    play("You talk.")
    assert "went by" not in note()
    session, llm = play.session, play.session._llm
    turn = ScriptedTurnResponse(["You sleep."], {"state_changes": [], "elapsed_minutes": 480})
    llm.__init__([turn, turn])
    session.take_turn("I sleep")
    assert "About 8 hours went by" in note()
    play("You wake up.")
    assert "went by" not in note()


def test_the_action_is_said_again_after_the_notes_of_the_mods(play):
    from types import SimpleNamespace

    from mods.axiom.turn.prompt_sections import _apply_prompt_sections

    def last(sections, **turn):
        ctx = SimpleNamespace(intents={"Ann": "I sleep until morning"}, hero_entity_id=None, all_stats={},
                              player_entity_id="player", **turn)
        ctx.prompt_messages = [{"role": "system", "content": "s"}, {"role": "user", "content": "[Ann] INTENT: I sleep until morning"}]
        _apply_prompt_sections(ctx, sections)
        return ctx.prompt_messages[-1]["content"]

    note = {"position": "user", "depth": 0, "text": "(It is late.)", "order": 0}
    assert last([note]).split("(It is late.)")[1].count("I sleep until morning") == 1
    assert last([]).count("I sleep until morning") == 1  # nothing after it: once is enough


def test_going_back_to_someone_is_going_where_they_are():
    from types import SimpleNamespace

    from mods.axiom.turn.prompt_sections import _named_elsewhere

    stats = {"player": {"Location": "clinic"}, "maela": {"Location": "tavern"}, "voss": {"Location": "clinic"},
             "spy": {"Location": "cellar", "__hidden": "1"}}
    ctx = SimpleNamespace(player_entity_id="player", all_stats=stats,
                          id_to_name={"player": "Ann", "maela": "Maela Dorn", "voss": "Doctor Voss", "spy": "Orlan"},
                          id_to_type={"player": "player", "maela": "npc", "voss": "npc", "spy": "npc"})
    assert "Maela Dorn is at tavern" in _named_elsewhere(ctx, "Je retourne voir Maela.")
    for here_or_unknown in ("I talk to Voss.", "I look for Orlan.", "I sit down."):
        assert _named_elsewhere(ctx, here_or_unknown) == ""


def test_two_that_the_story_tells_apart_are_two(play):
    potion = {"entity_id": "player", "item_id": "potion", "action": "add"}
    play("You find a potion.", objects=[potion])
    play("You find another potion.", objects=[potion])
    assert play.owned() == {"potion": 2}
    play("You search both bodies.", objects=[potion, potion])
    assert play.owned()["potion"] >= 3


def test_a_wound_taken_back_heals_nothing_twice(play):
    changes = play("A blade cuts you.", [("player", "Health", -30)])
    wound = next(c for c in changes if c.get("stat") == "Health")
    play.session.set_change_counted(wound["id"], False)
    assert float(play.stat("Health")) == 100
    assert [c["counted"] for c in play.session.turn_changes() if c.get("stat") == "Health"] == [False]
    play.session.set_change_counted(wound["id"], True)
    assert 69 < float(play.stat("Health")) < 71


def test_a_sale_pays_for_what_is_bought_whatever_the_order(play):
    play("You sell the ring, then buy the sword.", [("player", "Coin", -80), ("player", "Coin", 40)],
         [{"entity_id": "player", "item_id": "long_sword", "action": "add"}])
    assert (play.stat("Coin"), play.owned()) == ("10", {"long_sword": 1})


def test_an_object_in_a_bag_is_corrected_in_a_copy_too(play):
    from axiom.saves import fork_save

    play("You take a bag.", objects=[{"entity_id": "player", "item_id": "bag", "action": "add", "is_container": True}])
    play("The key goes in.", objects=[{"entity_id": "player", "item_id": "tin_key", "action": "add", "container_name": "bag"}])
    session = play.session
    from axiom.turn_changes import set_change_counted, turn_changes
    copy = fork_save(session.db_path, session.save_id, at_turn=2)
    [key] = turn_changes(session.db_path, copy)
    assert key["to_name"]
    set_change_counted(session.db_path, copy, key["id"], False)


def test_an_absurd_wait_does_not_turn_the_clock_off(play):
    session, llm = play.session, play.session._llm
    turn = ScriptedTurnResponse(["Ages go by."], {"state_changes": [], "elapsed_minutes": 2000000 * 525600})
    llm.__init__([turn, turn])
    session.take_turn("I wait")
    assert not session.kernel_registry.get_faulted_mods()


def test_what_a_mod_settles_is_shown_and_not_corrected_alone(play):
    from axiom.turn_changes import ChangeError

    play("The rain falls.")
    with __import__("axiom.schema", fromlist=["x"]).get_connection(play.session.db_path) as conn, conn:
        conn.execute("INSERT INTO Event_Log (save_id, turn_id, event_type, target_entity, payload) VALUES (?, 1, 'stat_change', 'player', ?);",
                     (play.session.save_id, '{"entity_id": "player", "stat_key": "Coin", "delta": -5, "source": "community.market"}'))
    [change] = [c for c in play.session.turn_changes() if c.get("stat") == "Coin"]
    assert not change["can_change"]
    with pytest.raises(ChangeError):
        play.session.set_change_counted(change["id"], False)


def test_an_object_taken_by_another_says_whose_it_is(play):
    [change] = play("Maela takes the key.", objects=[{"entity_id": "maela", "item_id": "brass_key", "action": "add"}])
    assert change["holder_id"] == "maela" and change["to_name"]


def test_a_death_is_told_once_to_the_player_and_to_the_narrator(play):
    from axiom.schema import get_connection
    from axiom.session import player_just_died

    db, save = play.session.db_path, play.session.save_id
    with get_connection(db) as conn, conn:
        conn.execute("INSERT INTO Rules (rule_id, priority, conditions, actions, target_entity) VALUES ('penniless', 5, ?, ?, 'player');",
                     ('{"operator": "AND", "clauses": [{"stat": "Coin", "comparator": "<=", "value": 0}]}',
                      '[{"type": "trigger_event", "event": "Player_Death"}]'))
    play("You give all you have.", [("player", "Coin", -50)])
    assert player_just_died(db, save, 1)
    play("You float above.")
    assert not player_just_died(db, save, 2)
    with get_connection(db) as conn:
        hints = [r[0] for r in conn.execute("SELECT turn_id FROM Event_Log WHERE event_type = 'correction_hint' AND payload LIKE '%DIED%';")]
    assert hints == [1]
