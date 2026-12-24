"""Interface defects found while playing through the Qt window as a beginner."""

from PySide6.QtWidgets import QMessageBox

from core.localization import set_language, tr


def test_populate_offers_map_and_everything(qtbot):
    from mods.axiom.ui.qt.ui.widgets.populate_tab import PopulateTabWidget

    tab = PopulateTabWidget()
    qtbot.addWidget(tab)
    asked = []
    tab.populate_requested.connect(lambda targets, *_: asked.append(targets))
    tab._check_all.click()
    tab._start_btn.click()
    assert "map" in asked[0] and len(asked[0]) == 7
    tab._check_map.setChecked(False)
    assert not tab._check_all.isChecked()


def test_mod_descriptions_do_not_rename_the_apps_description_label():
    set_language("en")
    assert tr("description") == "Description"


def test_ai_errors_are_told_in_plain_words():
    from workers.llm_errors import friendly_llm_error

    set_language("en")
    assert friendly_llm_error("HTTP 401 Unauthorized") == tr("err_bad_key")
    assert friendly_llm_error("Connection refused") == tr("err_unreachable")


def test_creator_asks_before_dropping_unsaved_edits(qtbot, monkeypatch):
    from mods.axiom.ui.qt.ui.creator_studio_view import CreatorStudioView

    view = CreatorStudioView()
    qtbot.addWidget(view)
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(1) or QMessageBox.No)
    view._snapshot = repr(view._collect())
    assert view.confirm_leave() and not asked
    view._lore_edit.setPlainText("changed")
    assert not view.confirm_leave() and asked


def test_map_places_without_positions_are_not_stacked(qtbot):
    from mods.axiom.ui.qt.ui.widgets.map_editor import MapEditorWidget

    editor = MapEditorWidget()
    qtbot.addWidget(editor)
    places = [{"location_id": str(i), "name": f"p{i}", "scale": "zone", "parent_id": None,
               "description": "", "x": 0, "y": 0} for i in range(3)]
    editor.populate(places, [])
    locations, _ = editor.collect_data()
    assert len({(p["x"], p["y"]) for p in locations}) == 3


def test_populate_targets_run_one_after_the_other(monkeypatch, tmp_path):
    import axiom.populate as populate
    from workers.db_tasks import RunPopulateTask

    order = []
    fakes = {name: (lambda name: lambda *a, **k: order.append(name))(name)
             for name in populate.POPULATE_TARGETS}
    monkeypatch.setattr(populate, "POPULATE_TARGETS", fakes)
    RunPopulateTask(str(tmp_path / "u.db"), ["map", "meta", "lore"]).execute()
    assert order == ["meta", "lore", "map"]


def test_mod_panels_and_buttons_show_on_the_desktop(qtbot, monkeypatch):
    from types import SimpleNamespace

    from PySide6.QtWidgets import QLabel, QPushButton

    from axiom.kernel import registry as kernel_registry
    from mods.axiom.ui.qt.ui.mod_extensions import ModExtensionsBox

    pressed = []
    slots = {
        "axiom.ui.web:side_panel": [("m", {"id": "p", "title": "Bell", "render": lambda s: f"<b>{s.turn_id}</b>"})],
        "axiom.ui.web:action_button": [("m", {"id": "b", "label": "Ring & wait",
                                              "on_click": lambda s: pressed.append(s.save_id) or "Ding"})],
    }
    fake = SimpleNamespace(get_slot_entries=lambda name: slots.get(name, []), report_fault=lambda *a: None)
    monkeypatch.setattr(kernel_registry, "get_active_registry", lambda: fake)
    box = ModExtensionsBox()
    qtbot.addWidget(box)
    told = []
    box.action_done.connect(told.append)
    box.refresh("u.db", "save", 3)
    assert "<b>3</b>" in [label.text() for label in box.widget().findChildren(QLabel)]  # text, not markup
    box.widget().findChildren(QPushButton)[0].click()
    assert pressed == ["save"] and told == ["Ding"]


def test_stats_with_a_maximum_get_a_gauge(qtbot):
    from PySide6.QtWidgets import QProgressBar

    from mods.axiom.ui.qt.ui.constants_sidebar import ConstantsSidebar

    sidebar = ConstantsSidebar()
    qtbot.addWidget(sidebar)
    sidebar.refresh([{"entity_id": "player", "name": "Ysa", "entity_type": "player",
                      "stats": {"Health": "40", "Coin": "7"}, "gauges": {"Health": (0.0, 100.0)}}])
    assert [bar.value() for bar in sidebar.findChildren(QProgressBar)] == [40]
