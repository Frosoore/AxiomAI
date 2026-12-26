"""First launch: all the mods, the minimum, or one by one (DOC §4.4, TICKET-153)."""

import argparse

import pytest

from axiom import paths
from axiom.config import AppConfig, load_config, save_config
from axiom.kernel.loader import (
    bootstrap_all_mods,
    choose_mods,
    get_kernel_registry,
    interface_unavailable_message,
    is_mod_active,
)

BASE = {"axiom.minimal_chat", "axiom.providers", "axiom.cli", "axiom.ui.web", "axiom.ui.qt"}


def _active(registry):
    return {m for m, s in registry.load_state.statuses.items() if s.is_loaded}


def test_the_minimum_is_a_chat_and_an_ai_at_every_launch():
    config = AppConfig()
    turned_off = choose_mods(config, "minimal")
    assert "axiom.world" in turned_off and "community.survival" not in turned_off
    registry = bootstrap_all_mods(config=config)
    assert _active(registry) <= BASE and {"axiom.minimal_chat", "axiom.providers"} <= _active(registry)


def test_everything_comes_back_and_examples_stay_off():
    config = AppConfig()
    choose_mods(config, "minimal")
    choose_mods(config, "all")
    active = _active(bootstrap_all_mods(config=config))
    assert "axiom.turn" in active and not active & {"axiom.minimal_chat", "community.survival"}
    with pytest.raises(ValueError):
        choose_mods(config, "some")


@pytest.mark.parametrize("choice", ["all", "minimal", "choose"])
def test_qt_choice_is_saved_and_applied_at_once(qtbot, monkeypatch, choice):
    from mods.axiom.ui.qt.ui import first_mods_dialog as dialog

    get_kernel_registry(AppConfig())
    monkeypatch.setattr(dialog.FirstModsDialog, "exec", lambda self: self.buttons[choice].click())
    assert not paths.get_settings_file().exists()
    assert dialog.ask_first_mods() == choice
    assert paths.get_settings_file().exists()
    assert is_mod_active("axiom.world") is (choice != "minimal")
    assert is_mod_active("axiom.minimal_chat") is (choice == "minimal")
    assert interface_unavailable_message("axiom.ui.qt") is None


@pytest.mark.parametrize("answer, world", [("2", False), ("", True), ("1", True)])
def test_the_terminal_asks_once(monkeypatch, answer, world):
    from axiom.cli import play

    asked = []
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    monkeypatch.setattr("sys.stdout.isatty", lambda: True, raising=False)
    monkeypatch.setattr("builtins.input", lambda prompt: asked.append(prompt) or answer)
    play._ask_mods_on_first_launch()
    play._ask_mods_on_first_launch()
    assert len(asked) == 1
    assert ("axiom.world" in _active(bootstrap_all_mods(config=load_config()))) is world


def test_preset_command():
    from axiom.cli.mods_cmd import run_mods_preset

    save_config(AppConfig(language="fr"))
    assert run_mods_preset(argparse.Namespace(choice="minimal")) == 0
    config = load_config()
    assert config.language == "fr" and config.mod_settings["axiom.world"] == {"enabled": False}
