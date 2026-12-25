"""community.market - prices that move, and orders carried out at the next turn.

A click never writes the money itself: it leaves an order, and the turn settles it with everything
else. Going back a turn then gives back the money, the goods and the prices together.
"""

from __future__ import annotations

import random
from typing import Any

from axiom.kernel.context import ModContext

START = {"iron": 10, "silk": 25, "spice": 40}
_NAMES = {"iron": "Iron", "silk": "Silk", "spice": "Spice"}
#: The first of these stats that the player has is their money.
_MONEY = ("gold", "coins", "coin", "money", "credits", "silver", "shillings")


def _text(key: str, default: str, **values: Any) -> str:
    try:
        from core.localization import tr
    except ImportError:  # the engine used without the app
        return default.format(**values)
    return tr(key, default=default, **values)


def good_name(good: str) -> str:
    return _text(f"market_{good}", _NAMES[good])


def next_prices(prices: dict[str, int], seed: str, turn: int) -> dict[str, int]:
    """The same game and turn give the same prices: playing a turn again does not change them."""
    dice = random.Random(f"{seed}:{turn}")
    return {good: max(1, round(price * dice.uniform(0.8, 1.25))) for good, price in prices.items()}


def settle(orders: dict[str, int], goods: dict[str, int], money: float, prices: dict[str, int]) -> tuple[dict[str, int], int, list[str]]:
    """What is held after the orders, the money won or spent, and what was done, in words."""
    held, gain, told = dict(goods), 0, []
    for good, wanted in orders.items():
        price = prices[good]
        can = int((money + gain) // price) if wanted > 0 else held.get(good, 0)
        count = min(abs(wanted), max(0, can)) * (1 if wanted > 0 else -1)
        if count:
            held[good] = held.get(good, 0) + count
            gain -= count * price
            told.append(f"{count:+d} {good_name(good)} ({price})")
    return held, gain, told


def money_of(stats: dict[str, Any]) -> tuple[str, float]:
    """Name of the stat that counts the money, and how much; ("", 0) in a world without money."""
    for key, value in stats.items():
        if key.lower() in _MONEY:
            try:
                return key, float(value)
            except (TypeError, ValueError):
                return "", 0.0
    return "", 0.0


def init(ctx: ModContext) -> None:
    store = ctx.store

    def after_step(turn_ctx: Any) -> None:
        prices = store.get(turn_ctx, "prices", START)
        orders = store.get(turn_ctx, "orders", {})
        if orders:
            player = turn_ctx.player_entity_id
            stat, money = money_of(turn_ctx.all_stats.get(player, {}))
            held, gain, told = settle(orders, store.get(turn_ctx, "goods", {}), money, prices)
            store.set(turn_ctx, "goods", held)
            store.set(turn_ctx, "orders", {})
            nothing = _text("market_none", "nothing: not enough money or goods") if stat else _text(
                "market_no_money", "nothing: your character has no money in this world")
            store.set(turn_ctx, "told", ", ".join(told) or nothing)
            if stat and gain:
                turn_ctx.write_batch.stage_event(
                    "stat_change", {"entity_id": player, "stat_key": stat, "delta": gain, "source": "community.market"}, target_entity=player)
        store.set(turn_ctx, "prices", next_prices(prices, turn_ctx.save_id, turn_ctx.turn_id))

    def panel(session: Any) -> str:
        prices, goods, orders = (store.get(session, key, default) for key, default in (
            ("prices", START), ("goods", {}), ("orders", {})))
        lines = []
        for good, price in prices.items():
            line = f"{good_name(good)}: {price}   ×{goods.get(good, 0)}"
            lines.append(line + (f"   ({orders[good]:+d})" if orders.get(good) else ""))
        told = store.get(session, "told", "")
        return "\n".join(lines + ([_text("market_last", "Last orders: {told}", told=told)] if told else []))

    def order(good: str, count: int):
        def click(session: Any) -> str:
            orders = store.get(session, "orders", {})
            orders[good] = orders.get(good, 0) + count
            store.set(session, "orders", {k: v for k, v in orders.items() if v})
            return _text("market_noted", "Order for the next turn: {order}", order=f"{orders[good]:+d} {good_name(good)}")
        return click

    ctx.contribute_slot("axiom.turn:prompt_sections", lambda turn_ctx: {
        "position": "system",
        "text": "MARKET PRICES (coins): " + ", ".join(
            f"{_NAMES[good]} {price}" for good, price in store.get(turn_ctx, "prices", START).items())})
    ctx.contribute_slot("axiom.ui.web:side_panel", {
        "id": "community.market", "title": lambda: _text("market_title", "Market"), "render": panel})
    for place, good in enumerate(START):
        for key, words, count in (("buy", "Buy: {good}", 1), ("sell", "Sell: {good}", -1)):
            ctx.contribute_slot("axiom.ui.web:action_button", {
                "id": f"community.market.{key}.{good}", "order": 10 + place, "on_click": order(good, count),
                "label": lambda key=key, words=words, good=good: _text(f"market_{key}", words, good=good_name(good))})
    ctx.register_hook("axiom.step:after_step", after_step)
