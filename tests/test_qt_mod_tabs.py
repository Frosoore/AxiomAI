"""The Qt tabs of the mods, official ones included, come from the slots only (TICKET-124)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from PySide6.QtWidgets import QLabel, QWidget

from axiom.config import AppConfig
from axiom.kernel.loader import get_kernel_registry
from core.localization import get_translations_dict
from mods.axiom.ui.qt.ui.constants_sidebar import ConstantsSidebar
from mods.axiom.ui.qt.ui.settings_dialog import SettingsDialog


@pytest.fixture
def registry():
    return get_kernel_registry(AppConfig())


def _ids(tabs):
    return [getattr(tabs.widget(i), "tab_id", "") or getattr(tabs.widget(i), "widget_id", "")
            for i in range(tabs.count())]


def test_sidebar_shows_the_views_of_the_mods(qtbot, registry):
    sidebar = ConstantsSidebar(config=AppConfig())
    qtbot.addWidget(sidebar)
    assert _ids(sidebar._tabs) == ["", "inventory", "timeline"]
    sidebar.refresh_inventory({"hero": [{"name": "Lantern", "quantity": 2, "rarity": "rare"}]})
    sidebar.refresh_timeline([{"in_game_time": 60, "turn_id": 3, "description": "The gate opens."}])
    texts = [label.text() for label in sidebar.findChildren(QLabel)]
    assert "<b>Lantern</b>" in texts and "The gate opens." in texts


def test_a_mod_turned_on_during_the_game_adds_its_tab(qtbot, registry):
    class Late(QWidget):
        widget_id = "late"

    sidebar = ConstantsSidebar(config=AppConfig())
    qtbot.addWidget(sidebar)
    registry.add_to_slot("axiom.ui.qt:sidebar_widget", "axiom.help_system", Late)
    try:
        sidebar.update_mod_visibility(AppConfig())
        assert _ids(sidebar._tabs)[-1] == "late"
    finally:
        registry.remove_slot_contribution("axiom.ui.qt:sidebar_widget", "axiom.help_system")
    sidebar.update_mod_visibility(AppConfig())
    assert "late" not in _ids(sidebar._tabs)


def test_settings_of_a_mod_are_kept_with_the_mod(qtbot, registry):
    class Own(QWidget):
        tab_id = "own"

        def load_from_config(self, config):
            self.speed = config.mod_settings.get("axiom.time", {}).get("speed", 1)

        def collect_config(self):
            return {"speed": self.speed + 1}

    class Broken(QWidget):
        def collect_config(self):
            raise RuntimeError("boom")

    registry.add_to_slot("axiom.ui.qt:settings_tab", "axiom.time", Own)
    registry.add_to_slot("axiom.ui.qt:settings_tab", "axiom.help_system", Broken)
    config = AppConfig(language="fr", mod_settings={"axiom.time": {"speed": 4}, "x.y": {"enabled": False}})
    dialog = SettingsDialog(config)
    qtbot.addWidget(dialog)
    assert _ids(dialog._tabs)[:2] == ["universal_llm", "cloud_llm"]
    out = dialog.collect_config()
    assert out.mod_settings == {"axiom.time": {"speed": 5}, "x.y": {"enabled": False}}
    assert out.language == "fr" and config.mod_settings["axiom.time"]["speed"] == 4


def test_browse_models_works(qtbot, registry, monkeypatch):
    """The button of the old dialog raised a TypeError."""
    import mods.axiom.providers.ui.providers_settings_tabs as tabs

    class Backend:
        def list_models(self):
            return ["b", "a"]

    monkeypatch.setattr(tabs, "build_llm_from_config", lambda cfg: Backend())
    dialog = SettingsDialog(AppConfig(llm_backend="openai", openai_api_key="k"))
    qtbot.addWidget(dialog)
    cloud = dialog.mod_tab("cloud_llm")
    seen = []
    monkeypatch.setattr(cloud, "_pick_model", lambda entries: seen.append(entries) or "b")
    cloud._browse_models()
    qtbot.waitUntil(lambda: bool(seen), timeout=5000)
    assert seen == [[("a", "a"), ("b", "b")]]
    assert dialog.collect_config().openai_model == "b"
    qtbot.waitUntil(cloud._model_worker.isFinished, timeout=5000)


def test_every_text_of_the_qt_code_exists(monkeypatch):
    """TICKET-107: a key missing from en.toml is shown raw, or its text never translated."""
    known = get_translations_dict()
    tutorials = json.loads(Path("mods/axiom.help_system/locales/en.json").read_text(encoding="utf-8"))
    missing = []
    for path in [*Path("mods").rglob("*.py"), *Path("workers").rglob("*.py")]:
        source = path.read_text(encoding="utf-8")
        assert 'in tr("ready")' not in source, path  # always false: hid the translations
        missing += [
            f"{path}: {key}" for key in re.findall(r"""(?<![\w.])tr\(\s*["'](\w+)["']""", source)
            if key not in known["en"] and key not in tutorials
        ]
    assert not missing
    for lang, texts in known.items():
        assert not [k for k in ("select_model", "quantity", "recommended_mods_warning") if k not in texts], lang


def test_the_provider_changes_only_when_the_player_changes_it(qtbot, registry):
    def saved(backend, *tabs):
        dialog = SettingsDialog(AppConfig(llm_backend=backend))
        qtbot.addWidget(dialog)
        for tab in tabs:
            dialog._tabs.setCurrentWidget(dialog.mod_tab(tab))
        return dialog.collect_config().llm_backend

    assert saved("someone.else") == "someone.else"  # provided by another mod
    assert saved("gemini", "living_memory") == "gemini" and saved("universal") == "universal"
    assert saved("someone.else", "cloud_llm") == "someone.else"  # looking is not choosing
    assert saved("gemini", "universal_llm") == "gemini"


def test_a_faulty_tab_does_not_block_the_settings(qtbot, registry):
    class Focus(QWidget):
        def wants_focus(self, config):
            raise RuntimeError("boom")

    registry.add_to_slot("axiom.ui.qt:settings_tab", "axiom.help_system", Focus)
    registry.add_to_slot("axiom.ui.qt:settings_tab", "axiom.sillytavern", ("Built", QLabel("x")))
    dialog = SettingsDialog(AppConfig())
    qtbot.addWidget(dialog)
    assert "Built" not in [dialog._tabs.tabText(i) for i in range(dialog._tabs.count())]
    assert dialog.mod_tab("cloud_llm") is not None
