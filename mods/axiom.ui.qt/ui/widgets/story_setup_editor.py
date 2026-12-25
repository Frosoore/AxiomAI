"""
ui/widgets/story_setup_editor.py

Visual editor for universe story setup questions in the Creator Studio.
Allows creators to define initialization questions for players.
"""

from __future__ import annotations

import json
import uuid
from PySide6.QtCore import Qt, Slot, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
    QHeaderView,
    QAbstractItemView,
    QSpinBox,
    QApplication,
    QTextEdit,
    QPlainTextEdit,
)
from core.localization import tr
from ..theme import look
from .record_view import Field, RecordView, json_lines, cell_text
from .table_context import selected_rows, set_cell_widget


class StorySetupEditorWidget(QWidget):
    """Spreadsheet-like editor for story setup questions."""

    _TYPES: list[str] = ["text", "single_choice", "multi_choice"]

    changed = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._setup_data: list[dict] = []
        self._setup_ui()

    def _setup_ui(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)

        # Input Row
        input_group = QHBoxLayout()
        
        self._in_id = QLineEdit()
        self._in_id.setPlaceholderText(tr("setup_tag_placeholder"))
        self._in_id.setToolTip("The ID used for @id replacements in the first message.")
        
        self._in_question = QLineEdit()
        self._in_question.setPlaceholderText(tr("setup_question_placeholder"))
        self._in_question.setToolTip("The question shown to the player.")
        
        self._in_type = QComboBox()
        self._fill_types(self._in_type)
        
        self._add_btn = QPushButton(f"{tr('add')} +")
        look(self._add_btn, "primary")
        self._add_btn.clicked.connect(self._on_add_clicked)

        input_group.addWidget(self._in_id, 1)
        input_group.addWidget(self._in_question, 3)
        input_group.addWidget(self._in_type, 1)
        input_group.addWidget(self._add_btn, 1)
        layout.addLayout(input_group)

        # Questions Table
        self._table = QTableWidget(0, 6)
        self._table.setHorizontalHeaderLabels([
            "ID", tr("question"), "Type", tr("answer_choices"), tr("max_choices"), tr("priority")
        ])
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self._table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self._table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self._table.setAlternatingRowColors(True)
        self._table.itemChanged.connect(self._on_item_changed)
        layout.addWidget(self._table)

        # Delete Button
        self._del_btn = QPushButton(tr("delete"))
        self._del_btn.clicked.connect(self._on_delete_clicked)
        layout.addWidget(self._del_btn)

        self.view = RecordView(
            self._table, page, "web_cr_questions",
            (Field("web_cr_question", 1), Field("type", 2, "choice"), Field("studio_answers", 3, "lines"),
             Field("max_choices", 4, "number", advanced=True), Field("priority", 5, "number", advanced=True, beside=True),
             Field("setup_tag_placeholder", 0, advanced=True)),
            self._on_add_clicked, self._on_delete_clicked,
            title=lambda row: cell_text(self._table, row, 1) or cell_text(self._table, row, 0),
            about=lambda row: " · ".join(json_lines(cell_text(self._table, row, 3)).splitlines()),
            side=lambda row: cell_text(self._table, row, 2),
            about_key="web_cr_questions_d",
        )
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.view)

    def _fill_types(self, combo: QComboBox) -> None:
        for kind, key in zip(self._TYPES, ("web_cr_q_text", "web_cr_q_single", "web_cr_q_multi"), strict=True):
            combo.addItem(tr(key), kind)

    def retranslate_ui(self) -> None:
        self._in_id.setPlaceholderText(tr("setup_tag_placeholder"))
        self._in_question.setPlaceholderText(tr("setup_question_placeholder"))
        self._add_btn.setText(f"{tr('add')} +")
        self._del_btn.setText(tr("delete"))
        self._table.setHorizontalHeaderLabels([
            "ID", tr("question"), 
            tr("type"), 
            tr("answer_choices"), tr("max_choices"), tr("priority")
        ])
        for combo in (self._in_type, *(self._table.cellWidget(r, 2) for r in range(self._table.rowCount()))):
            for i, key in enumerate(("web_cr_q_text", "web_cr_q_single", "web_cr_q_multi")):
                combo.setItemText(i, tr(key))
        self.view.retranslate()

    @Slot(list)
    def populate(self, setup_data: list[dict]) -> None:
        self._table.blockSignals(True)
        self._table.setRowCount(0)
        self._setup_data = [dict(s) for s in setup_data]
        
        for s in self._setup_data:
            self._add_row(s)
            
        self._table.blockSignals(False)

    def collect_data(self) -> list[dict]:
        data = []
        for r in range(self._table.rowCount()):
            setup_id = self._table.item(r, 0).text().strip()
            if not setup_id: continue
            
            # Read from widgets in Type column
            type_w = self._table.cellWidget(r, 2)
            stype = type_w.currentData() if isinstance(type_w, QComboBox) else "text"
            
            try:
                options = json.loads(self._table.item(r, 3).text().strip() or "[]")
            except:
                options = []

            data.append({
                "setup_id": setup_id,
                "question": self._table.item(r, 1).text().strip(),
                "type": stype,
                "options": options,
                "max_selections": int(self._table.item(r, 4).text().strip() or 1),
                "priority": int(self._table.item(r, 5).text().strip() or 0)
            })
        return data

    def _add_row(self, s: dict) -> None:
        row = self._table.rowCount()
        self._table.insertRow(row)
        
        self._table.setItem(row, 0, QTableWidgetItem(s.get("setup_id", "")))
        self._table.setItem(row, 1, QTableWidgetItem(s.get("question", "")))
        
        type_combo = QComboBox()
        self._fill_types(type_combo)
        type_combo.setCurrentIndex(max(0, type_combo.findData(s.get("type", "text"))))
        type_combo.currentIndexChanged.connect(lambda _: self.changed.emit())
        set_cell_widget(self._table, row, 2, type_combo)
        
        self._table.setItem(row, 3, QTableWidgetItem(json.dumps(s.get("options", []), ensure_ascii=False)))
        self._table.setItem(row, 4, QTableWidgetItem(str(s.get("max_selections", 1))))
        self._table.setItem(row, 5, QTableWidgetItem(str(s.get("priority", 0))))

    @Slot()
    def _on_add_clicked(self) -> None:
        sid = self._in_id.text().strip() or f"setup_{uuid.uuid4().hex[:6]}"
        
        new_s = {
            "setup_id": sid,
            "question": self._in_question.text().strip(),
            "type": self._in_type.currentData(),
            "options": [],
            "max_selections": 1,
            "priority": 0
        }
        self._add_row(new_s)
        self._in_id.clear()
        self._in_question.clear()
        self.changed.emit()

    @Slot()
    def _on_delete_clicked(self) -> None:
        for r in reversed(selected_rows(self._table)):
            self._table.removeRow(r)
        self.changed.emit()

    def context_targets(self):
        return [(self._table, self._on_delete_clicked)]

    def context_add(self, under=None) -> None:
        self._on_add_clicked()

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        self.changed.emit()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Delete:
            focus_widget = QApplication.focusWidget()
            if isinstance(focus_widget, (QLineEdit, QTextEdit, QPlainTextEdit)):
                super().keyPressEvent(event)
                return
            if selected_rows(self._table):
                self._on_delete_clicked()
                return
            super().keyPressEvent(event)
        elif event.key() == Qt.Key_Return or event.key() == Qt.Key_Enter:
            if self._in_id.hasFocus() or self._in_question.hasFocus():
                self._on_add_clicked()
            else:
                super().keyPressEvent(event)
        else:
            super().keyPressEvent(event)

