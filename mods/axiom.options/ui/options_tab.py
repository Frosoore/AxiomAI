"""The options of the mods, in the settings of the desktop application."""

from __future__ import annotations

import copy
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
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
from mods.axiom.ui.qt.ui.theme import look
from mods.axiom.ui.qt.ui.widgets.switch import Switch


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
        layout.setSpacing(12)
        layout.addWidget(look(intro, "muted"))
        self._cards = QHBoxLayout()
        layout.addLayout(self._cards)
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
        self._area.setFrameShape(QFrame.Shape.NoFrame)
        self._area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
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
        self._show_cards(table)
        for name in table["profiles"]:
            self._profiles.addItem(tr(f"options_profile_{name}"), name)
        for name in table["own_profiles"]:
            self._profiles.addItem(name, name)
        self._profiles.setCurrentIndex(self._profiles.findData(table["profile"]))
        self._delete_btn.setEnabled(table["profile"] in table["own_profiles"])
        self._changed.setVisible(table["changed"])
        page = QWidget()
        rows = QVBoxLayout(page)
        rows.setContentsMargins(0, 0, 14, 0)
        rows.setSpacing(10)
        for option in table["options"]:
            title = tr(option["title_key"], default=option["title"])
            row = QHBoxLayout()
            row.setSpacing(14)
            field = self._field(option, title)
            field.setObjectName(option["id"])
            loses = tr(option["loses_key"], default=option["loses"])
            told = tr("options_without" if option["type"] == "bool" else "options_reduced", loses=loses) if loses else ""
            saves = ", ".join(tr(f"options_saves_{s}", default=s) for s in option["saves"])
            field.setToolTip(told or title)
            words = QVBoxLayout()
            words.setSpacing(2)
            label = QLabel(title)
            label.setToolTip(option["mod_name"])
            about = look(QLabel(told), "muted")
            about.setTextFormat(Qt.PlainText)
            about.setWordWrap(True)
            words.addWidget(label)
            words.addWidget(about)
            gain = look(QLabel(saves), "muted")
            gain.setWordWrap(True)
            gain.setFixedWidth(150)
            gain.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            if option["type"] == "bool":
                row.addWidget(field)
                row.addLayout(words, 1)
            else:
                row.addLayout(words, 1)
                row.addWidget(field)
            row.addWidget(gain)
            rows.addLayout(row)
            rows.addWidget(look(QFrame(), "line"))
        rows.addStretch()
        # The list is made again after each click: the eye and the keyboard stay where they were.
        bar = self._area.verticalScrollBar()
        at, old = bar.value(), self._area.widget()
        focused = next((f.objectName() for f in old.findChildren(QWidget) if f.hasFocus() and f.objectName()), "") if old else ""
        self._area.setWidget(page)
        page.adjustSize()
        bar.setValue(at)
        if focused and (field := page.findChild(QWidget, focused)) is not None:
            field.setFocus()

    def _show_cards(self, table: dict[str, Any]) -> None:
        """The profiles side by side; those of the player are in the list below only."""
        while self._cards.count():
            old = self._cards.takeAt(0).widget()
            old.hide()
            old.deleteLater()
        for name in table["profiles"]:
            card = look(QPushButton(f"{tr(f'options_profile_{name}')}\n{tr(f'options_profile_{name}_d')}"), "choice")
            card.setCheckable(True)
            card.setChecked(name == table["profile"])
            card.setToolTip(tr("options_intro"))
            card.clicked.connect(lambda _=False, name=name: self._do("set_profile", name))
            self._cards.addWidget(card, 1)

    def _field(self, option: dict[str, Any], title: str) -> QWidget:
        def choose(value: Any) -> None:
            self._do("set_value", option["id"], value)

        if option["type"] == "bool":
            field: QWidget = Switch()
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
