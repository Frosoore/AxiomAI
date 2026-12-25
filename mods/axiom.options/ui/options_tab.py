"""The options of the mods, in the settings of the desktop application."""

from __future__ import annotations

import copy
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from axiom.config import AppConfig
from core.localization import tr
from mods.axiom.options.main import MOD_ID


class OptionsTab(QWidget):
    """Edits a copy of the settings; ``collect_config`` gives it back when the player saves."""

    tab_id = "options"
    title_key = "options_tab"
    order = 52
    help_ref = "settings.tab_options"

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._config = AppConfig()
        layout = QVBoxLayout(self)
        intro = QLabel(tr("options_intro"))
        intro.setWordWrap(True)
        layout.addWidget(intro)
        row = QHBoxLayout()
        self._profiles = QComboBox()
        self._profiles.setToolTip(tr("options_intro"))
        self._profiles.activated.connect(lambda _i: self._do("set_profile", self._profiles.currentData()))
        self._save_btn = QPushButton(tr("options_save_as"))
        self._save_btn.clicked.connect(self._save_as)
        self._delete_btn = QPushButton(tr("options_delete"))
        self._delete_btn.clicked.connect(lambda: self._do("delete_profile", self._profiles.currentData()))
        for button in (self._save_btn, self._delete_btn):
            button.setToolTip(button.text())
        row.addWidget(QLabel(tr("options_profile")))
        row.addWidget(self._profiles, 1)
        row.addWidget(self._save_btn)
        row.addWidget(self._delete_btn)
        layout.addLayout(row)
        self._changed = QLabel(tr("options_changed"))
        layout.addWidget(self._changed)
        self._area = QScrollArea()
        self._area.setWidgetResizable(True)
        layout.addWidget(self._area, 1)

    @staticmethod
    def _service() -> Any:
        from axiom.kernel.registry import get_active_registry
        registry = get_active_registry()
        return registry.get_service("options") if registry is not None else None

    def load_from_config(self, config: Any) -> None:
        self._config = copy.deepcopy(config)
        self._show()

    def collect_config(self) -> dict[str, Any]:
        mine = self._config.mod_settings.get(MOD_ID) or {}
        return {k: mine[k] for k in ("profile", "values", "profiles") if k in mine}

    def _do(self, action: str, *args: Any) -> None:
        getattr(self._service(), action)(*args, config=self._config)
        self._show()

    def _save_as(self) -> None:
        name, ok = QInputDialog.getText(self, tr("options_save_as"), tr("options_name"))
        if ok and name.strip():
            try:
                self._do("save_profile", name)
            except ValueError:
                self._save_as()  # a reserved name: ask again

    def _show(self) -> None:
        service = self._service()
        if service is None:
            return
        table = service.table(self._config)
        self._profiles.clear()
        for name in table["profiles"]:
            self._profiles.addItem(tr(f"options_profile_{name}"), name)
        for name in table["own_profiles"]:
            self._profiles.addItem(name, name)
        self._profiles.setCurrentIndex(self._profiles.findData(table["profile"]))
        self._delete_btn.setEnabled(table["profile"] in table["own_profiles"])
        self._changed.setVisible(table["changed"])
        page = QWidget()
        rows = QVBoxLayout(page)
        for option in table["options"]:
            title = tr(option["title_key"], default=option["title"])
            row = QHBoxLayout()
            label = QLabel(f"<b>{title}</b>")
            label.setToolTip(option["mod_name"])
            row.addWidget(label, 1)
            field = self._field(option, title)
            row.addWidget(field)
            rows.addLayout(row)
            loses = tr(option["loses_key"], default=option["loses"])
            told = tr("options_without" if option["type"] == "bool" else "options_reduced", loses=loses) if loses else ""
            saves = ", ".join(tr(f"options_saves_{s}", default=s) for s in option["saves"])
            field.setToolTip(told or title)
            about = QLabel(" ".join(t for t in (told, f"({saves})" if saves else "") if t))
            about.setWordWrap(True)
            about.setTextFormat(Qt.PlainText)
            rows.addWidget(about)
        rows.addStretch()
        self._area.setWidget(page)

    def _field(self, option: dict[str, Any], title: str) -> QWidget:
        def choose(value: Any) -> None:
            self._do("set_value", option["id"], value)

        if option["type"] == "bool":
            field: QWidget = QCheckBox()
            field.setChecked(option["value"])
            field.clicked.connect(choose)
        elif option["type"] == "choice":
            field = QComboBox()
            for choice in option["choices"]:
                field.addItem(tr(f"options_choice_{choice}", default=str(choice)), choice)
            field.setCurrentIndex(field.findData(option["value"]))
            field.activated.connect(lambda _i, f=field: choose(f.currentData()))
        else:
            field = QSpinBox()
            entry = self._service().entries()[option["id"]]
            field.setRange(int(entry.get("min", 0)), int(entry.get("max", 9999)))
            field.setValue(int(option["value"]))
            field.editingFinished.connect(lambda f=field, old=option["value"]: f.value() != old and choose(f.value()))
        field.setAccessibleName(title)
        return field
