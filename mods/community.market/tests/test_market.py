"""Unit tests of community.market."""

import importlib.util
from pathlib import Path

from axiom.testing.mod_fakes import FakeContext, fake_turn, stat_changes

_spec = importlib.util.spec_from_file_location("market_main", Path(__file__).parents[1] / "main.py")
market = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(market)


def test_one_buys_what_one_can_pay_and_sells_what_one_has():
    held, gain, _told = market.settle({"iron": 3}, {}, 25, {"iron": 10})
    assert (held, gain) == ({"iron": 2}, -20)
    assert market.settle({"iron": -5}, held, 0, {"iron": 12})[:2] == ({"iron": 0}, 24)
    assert market.settle({"iron": 1}, {}, 5, {"iron": 10}) == ({}, 0, [])


def test_prices_depend_on_the_turn_only():
    assert market.next_prices(market.START, "s", 4) == market.next_prices(market.START, "s", 4)


def test_an_order_is_paid_with_the_turn():
    ctx = FakeContext()
    market.init(ctx)
    turn = fake_turn(all_stats={"player": {"Gold": "50"}})
    buy = next(b for b in ctx.slots["axiom.ui.web:action_button"] if b["id"].endswith("buy.iron"))
    buy["on_click"](turn)
    assert not stat_changes(turn)
    ctx.run_hook("axiom.step:after_step", turn)
    assert stat_changes(turn) == {"Gold": -10} and ctx.store.get(turn, "goods") == {"iron": 1}
    assert "×1" in ctx.slots["axiom.ui.web:side_panel"][0]["render"](turn)
