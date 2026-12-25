"""The options of the mods, the profiles, and the short instructions (TICKET-173)."""

import json
from pathlib import Path

import pytest

from axiom.config import AppConfig, load_config
from axiom.kernel import loader
from axiom.options import option_value
from mods.axiom.options.main import OptionsService, check_entry
from mods.axiom.turn.economy import cut, short_background
from tests.test_turn_changes import play  # noqa: F401  (fixture)

WORLD = "axiom.turn:world"


@pytest.fixture
def registry():
    return loader.bootstrap_all_mods()


@pytest.fixture
def options(registry) -> OptionsService:
    return registry.get_service("options")


def test_automatic_follows_the_ai(options):
    local, online = AppConfig(), AppConfig(llm_backend="venice", venice_api_key="k")
    of = lambda cfg: {o["id"]: o["value"] for o in options.table(cfg)["options"]}  # noqa: E731
    assert of(local)[WORLD] == "minimum" and of(online)[WORLD] == "all"
    assert of(online)["axiom.turn:second_reading"] is True


def test_a_choice_is_kept_and_a_profile_forgets_it(options):
    options.set_profile("full")
    options.set_value(WORLD, "main")
    assert option_value(WORLD, "?") == "main" and options.table()["changed"]
    options.set_value(WORLD, "all")
    assert load_config().mod_settings["axiom.options"]["values"] == {}  # back to the profile: nothing to keep
    options.set_value(WORLD, "main")
    options.set_profile("light")
    assert option_value(WORLD, "?") == "minimum" and not options.table()["changed"]


def test_a_profile_of_the_player(options):
    options.set_profile("light")
    options.set_value("axiom.turn:history", 9)
    options.save_profile("Vieux portable")
    options.set_profile("full")
    options.set_profile("Vieux portable")
    assert (option_value("axiom.turn:history", 0), option_value(WORLD, "?")) == (9, "minimum")
    options.delete_profile("Vieux portable")
    assert options.profile() == "auto"
    for name in ("light", " "):
        with pytest.raises(ValueError):
            options.save_profile(name)


def test_an_option_that_makes_no_sense_is_refused(options):
    for value in ("everything", None, 3):
        with pytest.raises(ValueError):
            options.set_value(WORLD, value)
    with pytest.raises(ValueError):
        options.set_value("axiom.turn:history", 500)
    for entry in ({}, {"name": "x", "title": "X"}, {"name": "x", "title": "X", "normal": "text"},
                  {"name": "x", "title": "X", "normal": True, "light": "no"}):
        with pytest.raises(ValueError):
            check_entry(entry)


def test_a_mod_with_a_wrong_option_stops_alone(registry, options):
    registry.add_to_slot("axiom.options:entries", "test.wrong", {"name": "x"})
    registry.add_to_slot("axiom.options:entries", "test.right", {"name": "x", "title": "X", "normal": True, "light": False})
    try:
        options.set_profile("light")
        assert option_value("test.right:x", True) is False
        assert "test.wrong" in registry.get_faulted_mods() and option_value("test.wrong:x", "normal") == "normal"
    finally:
        registry.purge_mod("test.right")
        registry.purge_mod("test.wrong")


def test_without_the_mod_everything_is_normal(registry):
    registry.unregister_service("options", "axiom.options")
    assert option_value(WORLD, "all") == "all"


def test_every_official_option_is_translated(options):
    for option in options.table(AppConfig())["options"]:
        for file in Path("mods", option["mod_id"], "locales").glob("*.json"):
            texts = json.loads(file.read_text(encoding="utf-8"))
            assert texts.get(option["title_key"]) and texts.get(option["loses_key"]), (file, option["id"])


def test_the_short_background_keeps_what_the_scene_needs():
    text = "\n\n".join([
        "You narrate Myria.", "THE DEEP PAST. " + "Long ago. " * 60, "HIGHPORT. A harbour city.",
        "THE FAR EMPIRE. " + "Far away. " * 60, "NARRATOR RULES: never lie.", "Give 5 Coin for a day of work."])
    short = short_background(text, 200, {"highport"}, {"coin"})
    for kept in ("You narrate Myria.", "A harbour city.", "never lie", "5 Coin"):
        assert kept in short
    assert "Long ago. Long ago." not in short and "THE DEEP PAST; THE FAR EMPIRE" in short
    assert short_background(text, 10_000, set(), set()) == text
    assert cut("One. Two. Three.", 10) == "One. Two." and cut("Short", 10) == "Short"


def test_light_instructions_are_much_shorter_and_the_game_goes_on(play):  # noqa: F811
    options = play.session.kernel_registry.get_service("options")
    asked = []
    llm = play.session._llm
    complete = llm.complete
    llm.complete = lambda messages, *a, **k: (asked.append(messages), complete(messages, *a, **k))[1]
    sizes = {}
    for profile in ("full", "light"):
        options.set_profile(profile)
        asked.clear()
        play("The hero spends a coin.", [("player", "Coin", -1)])
        sizes[profile] = sum(len(m["content"]) for m in asked[0])
        told = asked[0][0]["content"]
        assert "The Gilded Compass" in told and "Highport" in told and "Coin" in told
    assert sizes["light"] < 0.7 * sizes["full"], sizes
    assert play.stat("Coin") == "48"


def test_a_shorter_history_leaves_the_rest_to_the_memory(play):  # noqa: F811
    from mods.axiom.turn.economy import last_turns

    options = play.session.kernel_registry.get_service("options")
    history = [{"role": r, "content": str(i)} for i in range(15) for r in ("user", "assistant")]
    options.set_profile("light")
    assert len(last_turns(history)) == 12
    options.set_profile("full")
    assert last_turns(history) is history


def test_the_settings_tab(qtbot, registry, options):
    from mods.axiom.options.ui.options_tab import OptionsTab

    tab = OptionsTab()
    qtbot.addWidget(tab)
    tab.load_from_config(AppConfig())
    tab._do("set_profile", "light")
    tab._do("set_value", WORLD, "all")
    assert not tab._changed.isHidden()
    assert tab.collect_config() == {"profile": "light", "values": {WORLD: "all"}}
    assert options.profile() == "auto"  # nothing is saved before the player says so
