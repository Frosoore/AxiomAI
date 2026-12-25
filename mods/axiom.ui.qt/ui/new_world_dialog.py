"""ui/new_world_dialog.py — a new world, one question at a time. Only the name is needed."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QStackedWidget, QVBoxLayout, QWidget,
)

from core.localization import tr

from .theme import look

#: (title, what it is for, its fields). A field: (name, label, "line" | "text" | "check").
STEPS = (
    ("new_world_step_name", "new_world_free", (("name", "web_cr_name", "line"), ("description", "web_cr_desc", "text"))),
    ("new_world_step_world", "web_cr_world_d", (("world", "", "text"),)),
    ("new_world_step_place", "web_cr_opening_d", (("place", "new_world_place", "line"), ("opening", "web_cr_opening", "text"))),
    ("new_world_step_person", "new_world_person_d", (("person", "name", "line"), ("who", "new_world_who", "text"))),
    ("new_world_step_count", "web_cr_stats_d", (("health", "new_world_with_health", "check"), ("money", "new_world_with_money", "check"))),
)


class NewWorldDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("web_create_world"))
        self.setMinimumWidth(560)
        layout = QVBoxLayout(self)
        self._where = look(QLabel(), "muted")
        layout.addWidget(self._where)
        self._pages = QStackedWidget()
        layout.addWidget(self._pages, 1)
        self.fields: dict[str, Any] = {}
        for title, about, fields in STEPS:
            self._pages.addWidget(self._page(title, about, fields))
        self.fields["health"].setChecked(True)

        buttons = QHBoxLayout()
        cancel = QPushButton(tr("cancel"))
        cancel.clicked.connect(self.reject)
        self._back = QPushButton(tr("new_world_back"))
        self._back.clicked.connect(lambda: self._go(-1))
        self._next = look(QPushButton(), "primary")
        self._next.setDefault(True)
        self._next.clicked.connect(lambda: self._go(1))
        buttons.addWidget(cancel)
        buttons.addStretch()
        buttons.addWidget(self._back)
        buttons.addWidget(self._next)
        layout.addLayout(buttons)
        self.fields["name"].textChanged.connect(self._refresh)
        self._refresh()

    def _page(self, title: str, about: str, fields: tuple) -> QWidget:
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(look(QLabel(tr(title)), "heading"))
        hint = look(QLabel(tr(about)), "muted")
        hint.setWordWrap(True)
        box.addWidget(hint)
        for name, label, kind in fields:
            if kind == "check":
                field: QWidget = QCheckBox(tr(label))
            else:
                if label:
                    box.addWidget(QLabel(tr(label)))
                field = QLineEdit() if kind == "line" else QPlainTextEdit()
                field.setAccessibleName(tr(label or title))
            if kind == "text":
                field.setTabChangesFocus(True)
                field.setMinimumHeight(110)
            box.addWidget(field)
            self.fields[name] = field
        box.addStretch()
        return page

    def _go(self, way: int) -> None:
        step = self._pages.currentIndex() + way
        if step == self._pages.count():
            self.accept()
            return
        self._pages.setCurrentIndex(step)
        self.fields[STEPS[step][2][0][0]].setFocus(Qt.FocusReason.OtherFocusReason)
        self._refresh()

    def _refresh(self) -> None:
        step = self._pages.currentIndex()
        self._where.setText(tr("new_world_step", step=step + 1, count=len(STEPS)))
        self._back.setVisible(step > 0)
        self._next.setText(tr("web_create_world" if step == len(STEPS) - 1 else "new_world_next"))
        self._next.setEnabled(bool(self.fields["name"].text().strip()))

    def reject(self) -> None:
        """Escape, the cross or Cancel: nothing typed is lost without a question."""
        if any(isinstance(said, str) and said for said in self.answers().values()) and QMessageBox.question(
                self, self.windowTitle(), tr("web_drop_typed_q")) != QMessageBox.StandardButton.Yes:
            return
        super().reject()

    def answers(self) -> dict[str, Any]:
        return {name: field.isChecked() if isinstance(field, QCheckBox)
                else field.text().strip() if isinstance(field, QLineEdit) else field.toPlainText().strip()
                for name, field in self.fields.items()}
