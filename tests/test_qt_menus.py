"""The windows of the settings and of the mods: pages on the left, a switch per mod."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, Qt

import axiom.paths
from axiom.config import AppConfig, load_config, save_config
from axiom.kernel.loader import get_kernel_registry, is_mod_enabled, reset_kernel_registry


@pytest.fixture
def kernel(tmp_path):
    axiom.paths.configure(config_dir=tmp_path / "c", data_dir=tmp_path / "d")
    save_config(AppConfig(language="en"))
    reset_kernel_registry()
    get_kernel_registry(load_config())
    yield
    reset_kernel_registry()
    axiom.paths.reset()


def _pages(nav):
    return [nav.item(i).text() for i in range(nav.count()) if nav.item(i).flags() & Qt.ItemFlag.ItemIsSelectable]


def test_settings_pages_are_a_list_and_every_page_is_in_it(qtbot, kernel):
    from mods.axiom.ui.qt.ui.settings_dialog import SettingsDialog
    dialog = SettingsDialog(load_config())
    qtbot.addWidget(dialog)
    assert dialog._tabs.tabBar().isHidden()
    assert len(_pages(dialog._nav)) == dialog._tabs.count()
    row = next(i for i in range(dialog._nav.count()) if dialog._nav.item(i).text() == "My characters")
    dialog._nav.setCurrentRow(row)
    assert dialog._tabs.currentWidget() is dialog._persona_editor


def test_searching_a_setting_opens_its_page(qtbot, kernel):
    from mods.axiom.ui.qt.ui.settings_dialog import SettingsDialog
    dialog = SettingsDialog(load_config())
    qtbot.addWidget(dialog)
    everything = _pages(dialog._nav)
    dialog._search.setText(dialog._wallpaper_label.text())
    assert len(_pages(dialog._nav)) == 1 and dialog._tabs.currentWidget() is dialog._ui_widget
    dialog._search.setText("no such setting")
    assert _pages(dialog._nav) == []
    dialog._search.clear()
    assert _pages(dialog._nav) == everything


def test_a_page_of_an_unknown_mod_is_listed(qtbot, kernel):
    from PySide6.QtWidgets import QLabel, QTabWidget

    from mods.axiom.ui.qt.ui.widgets.side_nav import SideNav
    tabs = QTabWidget()
    qtbot.addWidget(tabs)
    tabs.addTab(QLabel("a"), "Known")
    nav = SideNav(tabs, (("", ("known",)),), lambda w: "known" if w.text() == "a" else "other")
    qtbot.addWidget(nav)
    tabs.addTab(QLabel("b"), "Dice")
    nav.sync()
    assert _pages(nav) == ["Known", "Dice"]


def test_technical_mods_are_folded_but_found_by_a_search(qtbot, kernel):
    from mods.axiom.ui.qt.ui.mods_dialog import ModsDialog
    dialog = ModsDialog()
    qtbot.addWidget(dialog)
    rows = dialog._mod_list

    def shown():
        return {rows.item(i).data(Qt.UserRole)[0].id for i in range(rows.count()) if not rows.item(i).isHidden()}

    assert "axiom.inventory" in shown() and "axiom.providers" not in shown()
    dialog._search_input.setText("axiom.providers")
    assert shown() == {"axiom.providers"}
    dialog._search_input.clear()
    dialog._technical_btn.setChecked(True)
    assert "axiom.turn" in shown()


def test_the_switch_of_a_row_turns_the_mod_off(qtbot, kernel):
    from mods.axiom.ui.qt.ui.mods_dialog import ModsDialog
    from mods.axiom.ui.qt.ui.widgets.mod_row import ON
    dialog = ModsDialog()
    qtbot.addWidget(dialog)
    dialog.show()
    rows = dialog._mod_list

    def row():
        return next(rows.item(i) for i in range(rows.count())
                    if rows.item(i).data(Qt.UserRole)[0].id == "axiom.illustrations")

    def click(x):
        area = rows.visualItemRect(row())
        qtbot.mouseClick(rows.viewport(), Qt.LeftButton, pos=QPoint(x, area.bottom() - 25))

    click(200)  # on the name: only shows it
    assert dialog._current_manifest.id == "axiom.illustrations" and row().data(ON)
    click(25)
    assert not is_mod_enabled("axiom.illustrations", load_config()) and not row().data(ON)
    qtbot.keyClick(rows, Qt.Key_Space)
    assert is_mod_enabled("axiom.illustrations", load_config()) and row().data(ON)


def test_cancel_asks_only_when_something_would_be_lost(qtbot, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from axiom.config import load_config
    from mods.axiom.ui.qt.ui.new_world_dialog import NewWorldDialog
    from mods.axiom.ui.qt.ui.settings_dialog import SettingsDialog

    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a: asked.append(1) or QMessageBox.StandardButton.No)
    settings = SettingsDialog(load_config())
    qtbot.addWidget(settings)
    settings.show()
    settings.reject()
    assert not asked and not settings.isVisible()
    settings.show()
    settings._nav.search("zzzz")
    assert settings._nav.count() == 1  # "nothing found"
    settings.collect_config = lambda: "changed"
    settings.reject()
    assert asked and settings.isVisible()

    asked.clear()
    world = NewWorldDialog()
    qtbot.addWidget(world)
    world.show()
    world.reject()
    assert not asked
    world.show()
    world.fields["name"].setText("Harbour")
    world.reject()
    assert asked and world.isVisible()
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes)
    world.reject()
    settings.reject()
    assert not world.isVisible() and not settings.isVisible()
