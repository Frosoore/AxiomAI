"""Unit tests for community.survival."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from axiom.kernel.context import ModContext
from axiom.kernel.manifest import parse_manifest_file
from axiom.kernel.registry import KernelRegistry


def test_community_survival_initialization() -> None:
    """Verify that community.survival initializes properly in an isolated ModContext."""
    mod_root = Path(__file__).resolve().parent.parent
    manifest = parse_manifest_file(mod_root / "mod.toml")

    assert manifest.id == "community.survival"
    assert manifest.axiom_api == 1
    assert "axiom.turn:prompt_sections" in manifest.contributes.slots
    assert "axiom.step:response_parsed" in manifest.contributes.hooks

    spec = importlib.util.spec_from_file_location("mod_main", mod_root / "main.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    registry = KernelRegistry()
    ctx = ModContext(manifest, registry)
    module.init(ctx)
    assert len(registry.get_slot_contributions("axiom.turn:prompt_sections")) == 1
    assert registry.has_hook("axiom.step:response_parsed")

    # Clean up and ensure unregistration (Rule D11)
    ctx.cleanup()
    assert len(registry.get_slot_contributions("axiom.turn:prompt_sections")) == 0
    assert not registry.has_hook("axiom.step:response_parsed")


def _main():
    spec = importlib.util.spec_from_file_location("survival_main", Path(__file__).resolve().parent.parent / "main.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_sleep_and_waiting_are_not_exertion() -> None:
    main = _main()
    body = {"food": 0, "water": 0, "awake": 17 * 60}
    night = main.next_body(body, 8 * 60, {"hours_slept": 8})
    assert night == {"food": 4 * 60, "water": 4 * 60, "awake": 0}
    waiting = main.next_body(main.next_body(body, 60, {}), 60, {})
    assert waiting["awake"] == 19 * 60 and main.level("awake", waiting["awake"]) == 1


def test_meals_and_drinks_count_and_the_player_is_told_once() -> None:
    main = _main()
    start = {"food": 7 * 60, "water": 7 * 60, "awake": 0}
    hungry = main.next_body(start, 120, {})
    assert len(main.warnings(start, hungry)) == 2
    assert main.warnings(hungry, main.next_body(hungry, 30, {})) == []
    fed = main.next_body(hungry, 30, {"ate": True, "drank": True})
    assert fed["food"] == 0 and fed["water"] == 0
    assert "Food  ●●●  not hungry" in main.render_panel(fed)


def test_a_wrong_report_changes_nothing() -> None:
    main = _main()
    body = {"food": 0, "water": 0, "awake": 0}
    assert main.next_body(body, 60, {"hours_slept": "a lot", "ate": "yes"}) == {"food": 60, "water": 60, "awake": 60}
