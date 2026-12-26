"""A block of settings that stays folded until the player asks for it."""

from __future__ import annotations

from PySide6.QtWidgets import QFormLayout, QPushButton, QVBoxLayout, QWidget

from core.localization import tr
from ..help_bridge import doc
from ..theme import look


class AdvancedSection(QWidget):
    """A "Advanced options" toggle above a folded form (``self.form``)."""

    def __init__(self, parent: QWidget | None = None, title_key: str = "advanced_options") -> None:
        super().__init__(parent)
        self._title_key = title_key
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.toggle = look(doc(QPushButton(), "settings.advanced"), "link")
        self.toggle.setCheckable(True)
        self.content = QWidget()
        self.form = QFormLayout(self.content)
        self.form.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.toggle)
        layout.addWidget(self.content)
        self.toggle.toggled.connect(self._apply)
        self._apply(False)

    def _apply(self, opened: bool) -> None:
        self.content.setVisible(opened)
        self.retranslate()

    def retranslate(self) -> None:
        arrow = "▾" if self.toggle.isChecked() else "▸"
        self.toggle.setText(f"{arrow} {tr(self._title_key)}")
