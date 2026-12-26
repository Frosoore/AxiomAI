"""A stand-in for the game, for the unit tests of a mod: no save, no AI, no other mod.

    from axiom.testing.mod_fakes import FakeContext, fake_turn

    ctx = FakeContext()
    main.init(ctx)
    ctx.store.values["hunger"] = 50
    turn = fake_turn(elapsed_minutes=60)
    ctx.run_hook("axiom.step:after_step", turn)
    assert ctx.store.values["hunger"] == 48
"""

from __future__ import annotations

import copy
import json
from types import SimpleNamespace
from typing import Any, Callable

from axiom.turn_batch import TurnWriteBatch


class FakeStore:
    """`ctx.store` in memory; `values` holds what the mod saved."""

    def __init__(self) -> None:
        self.values: dict[str, Any] = {}

    def get(self, turn_ctx: Any, key: str, default: Any = None) -> Any:
        return copy.deepcopy(self.values[key]) if key in self.values else default

    def set(self, turn_ctx: Any, key: str, value: Any) -> None:
        self.values[key] = json.loads(json.dumps(value))  # JSON only, as in a real save

    def delete(self, turn_ctx: Any, key: str) -> None:
        self.values.pop(key, None)

    def get_at(self, db_path: str, save_id: str, key: str, default: Any = None, **_kw: Any) -> Any:
        return self.get(None, key, default)

    def set_at(self, db_path: str, save_id: str, key: str, value: Any, **_kw: Any) -> None:
        self.set(None, key, value)

    def delete_at(self, db_path: str, save_id: str, key: str, **_kw: Any) -> None:
        self.delete(None, key)

    def list_keys(self, db_path: str, save_id: str, **_kw: Any) -> list[str]:
        return sorted(self.values)


class FakeJournal:
    """`ctx.journal` in memory; `events` holds the (type, payload) emitted."""

    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []
        self._reducers: dict[str, tuple[Callable[[Any, dict[str, Any]], Any], Any]] = {}

    def register_reducer(self, name: str, reducer: Callable[[Any, dict[str, Any]], Any], initial: Any = None) -> None:
        self._reducers[name] = (reducer, initial)

    def emit(self, turn_ctx: Any, event_type: str, payload: dict[str, Any] | None = None, *, target: str = "") -> None:
        self.events.append((event_type, dict(payload or {})))

    def emit_at(self, db_path: str, save_id: str, event_type: str, payload: Any = None, **_kw: Any) -> None:
        self.emit(None, event_type, payload)

    def state_at(self, db_path: str, save_id: str, name: str, **_kw: Any) -> Any:
        return self.state(None, name)

    def state(self, turn_ctx: Any, name: str) -> Any:
        reducer, state = self._reducers[name]
        for step, (event_type, payload) in enumerate(self.events, 1):
            state = reducer(state, {"type": event_type, "payload": payload, "step": step, "target": ""})
        return state


class FakeContext:
    """The `ctx` given to `init`. What the mod registers is in `hooks`, `slots` and `services`."""

    def __init__(self, mod_id: str = "test.mod") -> None:
        self.mod_id = mod_id
        self.store = FakeStore()
        self.journal = FakeJournal()
        self.hooks: dict[str, list[Callable[..., Any]]] = {}
        self.slots: dict[str, list[Any]] = {}
        self.services: dict[str, Any] = {}
        self.config: dict[str, Any] = {}
        self.cleanups: list[Callable[[], Any]] = []

    def register_hook(self, hook_name: str, callback: Callable[..., Any]) -> None:
        self.hooks.setdefault(hook_name, []).append(callback)

    def contribute_slot(self, slot_name: str, contribution: Any) -> None:
        self.slots.setdefault(slot_name, []).append(contribution)

    def declare_slot(self, slot_name: str, rule: Any = None) -> None:
        self.slots.setdefault(slot_name, [])

    def get_slot(self, slot_name: str) -> list[Any]:
        return self.slots.get(slot_name, [])

    def get_slot_entries(self, slot_name: str) -> list[tuple[str, Any]]:
        return [(self.mod_id, contribution) for contribution in self.get_slot(slot_name)]

    def apply_slot_chain(self, slot_name: str, value: Any, *args: Any, **kwargs: Any) -> Any:
        for contribution in self.get_slot(slot_name):
            value = contribution(value, *args, **kwargs)
        return value

    def get_faulted_mods(self) -> dict[str, str]:
        return {}

    def report_fault(self, mod_id: str, where: str, err: Exception) -> None:
        raise err  # in the game the mod is turned off; a test must see it

    def on_cleanup(self, callback: Callable[[], Any]) -> None:
        self.cleanups.append(callback)

    def register_service(self, service_name: str, service: Any) -> None:
        self.services[service_name] = service

    def get_service(self, service_name: str) -> Any | None:
        return self.services.get(service_name)

    def spawn_job(self, target: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        target(*args, **kwargs)

    def is_mod_active(self, mod_id: str) -> bool:
        return True

    def should_stop(self) -> bool:
        return False

    def patch(self, *_args: Any, **_kwargs: Any) -> None:
        """Patches need the real game: nothing happens here."""

    def run_hook(self, hook_name: str, *args: Any) -> list[Any]:
        """Call what the mod registered on a hook."""
        return [callback(*args) for callback in self.hooks.get(hook_name, [])]

    invoke_hook = run_hook

    def prompt_text(self, turn_ctx: Any) -> str:
        """All the text the mod adds to the prompt of the narrator."""
        texts = []
        for section in self.slots.get("axiom.turn:prompt_sections", []):
            value = section(turn_ctx) if callable(section) else section
            for part in value if isinstance(value, list) else [value]:
                if part:
                    texts.append(str(part["text"] if isinstance(part, dict) else part[2] if isinstance(part, tuple) else part))
        return "\n".join(texts)

    def answer_field(self, name: str, value: Any, turn_ctx: Any) -> None:
        """Give the mod a value the AI wrote for one of its `axiom.turn:output_fields`."""
        for field in self.slots.get("axiom.turn:output_fields", []):
            if field["name"] == name:
                field["handler"](value, turn_ctx)
                return
        raise KeyError(f"The mod asks no output field named {name!r}")


def fake_turn(**values: Any) -> SimpleNamespace:
    """A turn of one hour with a player in good health; every attribute can be given."""
    turn = SimpleNamespace(
        save_id="save", turn_id=1, player_entity_id="player", user_input="I wait", narrative_text="",
        elapsed_minutes=60, total_mins=480, db_path="",
        all_stats={"player": {"Health": "100", "Location": "start"}},
        applied_changes=[], write_batch=TurnWriteBatch(),
    )
    turn.__dict__.update(values)
    turn.base_stats = lambda entity_id: dict(turn.all_stats.get(entity_id) or {})
    if "new_time" not in values:
        turn.new_time = turn.total_mins + turn.elapsed_minutes
    return turn


def stat_changes(turn_ctx: Any) -> dict[str, float]:
    """Sum of the `stat_change` events a mod added to the turn, per stat."""
    totals: dict[str, float] = {}
    for event in turn_ctx.write_batch.events:
        event_type, payload = (event["event_type"], event["payload"]) if isinstance(event, dict) else (event[2], event[4])
        if event_type == "stat_change":
            totals[payload["stat_key"]] = totals.get(payload["stat_key"], 0) + payload["delta"]
    return totals
