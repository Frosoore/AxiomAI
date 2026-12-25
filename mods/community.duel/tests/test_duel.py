"""Unit tests of community.duel."""

import importlib.util
from pathlib import Path

from axiom.testing.mod_fakes import FakeContext, fake_turn

_spec = importlib.util.spec_from_file_location("duel_main", Path(__file__).parents[1] / "main.py")
duel = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(duel)


def test_the_dice_of_a_turn_do_not_change():
    assert duel.roll("s", 3) == duel.roll("s", 3)
    assert len({duel.roll("s", turn) for turn in range(20)}) > 5


def test_the_narrator_is_told_who_wins():
    assert "loses" in duel.told(2, 5) and "wins" in duel.told(6, 1)


def test_only_a_fight_is_recorded():
    ctx = FakeContext()
    duel.init(ctx)
    turn = fake_turn()
    for answer in (False, None, "yes", 1):
        ctx.answer_field("duel", answer, turn)
    show = ctx.slots["axiom.turn:final_text_filter"][0]
    assert show("Rain.", turn) == "Rain."
    ctx.answer_field("duel", True, turn)
    assert "🎲" in show("A fight.", turn)
