"""The desktop's home and "new game" screens: going on with a game, starting one."""

from types import SimpleNamespace

from PySide6.QtWidgets import QPushButton

from core.localization import set_language, tr


def _save(save_id, turn, played, name="Ysa", mode="Normal"):
    return {"save_id": save_id, "player_name": name, "difficulty": mode, "turn_id": turn,
            "last_updated": f"2026-06-{played:02d}T10:00:00", "created_at": "2026-06-01T10:00:00"}


def _hub(qtbot):
    from mods.axiom.ui.qt.ui.hub_view import HubView

    asked = []
    window = SimpleNamespace(show_setup=lambda path, saves=False: asked.append(("setup", path, saves)),
                             resume_game=lambda path, save: asked.append(("resume", path, save["save_id"])),
                             on_status_update=lambda *a: None)
    hub = HubView(main_window=window)
    qtbot.addWidget(hub)
    return hub, asked


def _worlds():
    return [
        {"name": "Aster", "db_path": "/a", "description": "", "last_updated": "", "difficulty": "Normal", "saves": [_save("old", 2, 3)]},
        {"name": "Brume", "db_path": "/b", "description": "", "last_updated": "", "difficulty": "Normal", "saves": [_save("last", 12, 9), _save("x", 1, 2), _save("y", 1, 1)]},
        {"name": "Cendre", "db_path": "/c", "description": "", "last_updated": "", "difficulty": "Normal", "saves": []},
    ]


def test_home_offers_the_last_game_first(qtbot):
    set_language("en")
    hub, asked = _hub(qtbot)
    hub._on_library_loaded(_worlds())
    assert not hub._resume_card.isHidden()
    hub._on_resume_last()
    assert asked == [("resume", "/b", "last")]


def test_home_without_any_game_has_no_resume_band(qtbot):
    hub, _ = _hub(qtbot)
    hub._on_library_loaded([w for w in _worlds() if not w["saves"]])
    assert hub._resume_card.isHidden()


def test_card_shows_two_games_and_a_link_to_the_others(qtbot):
    from mods.axiom.ui.qt.ui.widgets.universe_card import UniverseCard

    set_language("en")
    card = UniverseCard("/b", "Brume", "", "Normal", saves=_worlds()[1]["saves"])
    qtbot.addWidget(card)
    resumed, listed = [], []
    card.resume_requested.connect(lambda path, save: resumed.append(save["save_id"]))
    card.saves_requested.connect(listed.append)
    buttons = card.findChildren(QPushButton)
    going_on = [b for b in buttons if b.text() == tr("web_continue_game")]
    assert len(going_on) == 2
    going_on[0].click()
    assert resumed == ["last"]
    next(b for b in buttons if "3" in b.text()).click()
    assert listed == ["/b"]


def test_new_game_uses_the_name_and_the_description_typed(qtbot):
    from mods.axiom.ui.qt.ui.setup_view import SetupView

    view = SetupView(main_window=None)
    qtbot.addWidget(view)
    view._on_personas_loaded([{"name": "Ysa", "description": "A smith."}])
    view._on_persona_chosen(1)
    assert view._new_player_name.text() == "Ysa"
    assert view._persona_edit.toPlainText() == "A smith."


def test_menu_bar_says_whether_an_ai_is_connected(qtbot, no_first_launch):
    from mods.axiom.ui.qt.ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    window._hub_view.ai_checked.emit(True)
    assert window._ai_pill.text() == tr("ai_connected")
    window.retranslate_ui()  # the menus are built again
    assert window._ai_pill.text() == tr("ai_connected") and not window._ai_pill.isHidden()
    window._hub_view.ai_checked.emit(False)
    assert window._ai_pill.text() == tr("web_ai_none")


def test_the_window_opens_on_a_system_without_sound(monkeypatch):
    """Some Linux systems lack a library that Qt needs for sounds: the game must open all the same."""
    import sys

    from mods.axiom.ui.qt.ui import main_window

    monkeypatch.setitem(sys.modules, "mods.axiom.ui.qt.ui.ambiance_manager", None)  # its import fails
    window = main_window.MainWindow()
    try:
        assert isinstance(window._ambiance_manager, main_window._Silence)
        window.update_audio_ambiance("forest")
        assert window._sound_on is False
    finally:
        window.deleteLater()
