"""
ui/widgets/lore_book_editor.py

Visual editor for the Lore_Book table in the Creator Studio.
Uses a spreadsheet-like grid for direct lore management and managed categories.
"""

from __future__ import annotations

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
    QMenu,
    QInputDialog,
    QMessageBox,
    QApplication,
    QTextEdit,
    QPlainTextEdit,
)
from core.localization import tr
from ..theme import look
from .record_view import Field, RecordView, cell_text
from .table_context import selected_rows, set_cell_widget


class LoreBookEditorWidget(QWidget):
    """Spreadsheet-like lore builder for the Creator Studio."""

    populate_requested = Signal(str, object)
    changed = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._entries: list[dict] = []
        self._categories: list[str] = ["General", "Faction", "Location", "Character", "Magic"]
        self._setup_ui()

    def _setup_ui(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)

        # Input Row (Write before Add)
        input_group = QHBoxLayout()
        
        self._in_category = QComboBox()
        self._in_category.addItems(self._categories)
        self._in_category.setEditable(False)
        self._in_category.setToolTip("Select the category for the new lore entry")
        
        self._add_cat_btn = QPushButton("+")
        self._add_cat_btn.setToolTip(tr("add_category_tooltip"))
        self._add_cat_btn.setFixedWidth(40)
        self._add_cat_btn.clicked.connect(self._on_add_category)
        
        self._in_name = QLineEdit()
        self._in_name.setPlaceholderText(tr("name"))
        self._in_name.setToolTip("Title or subject of the lore entry")
        self._in_name.returnPressed.connect(self._on_add_clicked)
        
        self._add_btn = QPushButton(f"{tr('add')} +")
        look(self._add_btn, "primary")
        self._add_btn.setToolTip("Add this entry to the lore book (Enter)")
        self._add_btn.clicked.connect(self._on_add_clicked)

        input_group.addWidget(self._in_category, 2)
        input_group.addWidget(self._add_cat_btn, 0)
        input_group.addWidget(self._in_name, 4)
        input_group.addWidget(self._add_btn, 1)
        layout.addLayout(input_group)

        # Lore Table
        self._table = QTableWidget(0, 4)
        self._table.setHorizontalHeaderLabels([
            tr("web_cr_category"), tr("name"), tr("web_cr_content"), tr("web_cr_keywords")
        ])
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self._table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self._table.setColumnWidth(0, 100)
        self._table.setColumnWidth(1, 200)
        self._table.setSelectionBehavior(QAbstractItemView.SelectItems)
        self._table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self._table.setAlternatingRowColors(True)
        self._table.itemChanged.connect(self._on_item_changed)
        layout.addWidget(self._table)

        # Bottom Actions
        bottom_row = QHBoxLayout()
        self._del_btn = QPushButton(tr("delete"))
        self._del_btn.setToolTip(f"{tr('delete_lore_tooltip')} (Del)")
        bottom_row.addWidget(self._del_btn)
        
        bottom_row.addStretch()
        
        self._populate_btn = QPushButton(tr("web_cr_ai"))
        self._populate_btn.clicked.connect(lambda: self.populate_requested.emit("lore", None))
        
        layout.addLayout(bottom_row)

        self._del_btn.clicked.connect(self._on_delete_clicked)

        self._new_cat_btn = look(QPushButton(tr("studio_new_category")), "link")
        self._new_cat_btn.clicked.connect(self._on_add_category)
        self.view = RecordView(
            self._table, page, "web_cr_lore",
            (Field("name", 1), Field("web_cr_category", 0, "choice"), Field("web_cr_content", 2, "text"),
             Field("web_cr_keywords", 3)),
            self._on_add_clicked, self._on_delete_clicked,
            title=lambda row: cell_text(self._table, row, 1),
            about=lambda row: cell_text(self._table, row, 2),
            side=lambda row: cell_text(self._table, row, 0),
            head=(self._populate_btn,),
            extra=(self._new_cat_btn,),
            about_key="web_cr_lore_d",
        )
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.view)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def retranslate_ui(self) -> None:
        self._add_btn.setText(f"{tr('add')} +")
        self._del_btn.setText(tr("delete"))
        self._in_name.setPlaceholderText(tr("name"))
        self._add_cat_btn.setText("+")
        self._add_cat_btn.setToolTip(tr("add_category_tooltip"))
        self._table.setHorizontalHeaderLabels([
            tr("web_cr_category"), tr("name"), tr("web_cr_content"), tr("web_cr_keywords")
        ])
        self._populate_btn.setText(tr("web_cr_ai"))
        self._new_cat_btn.setText(tr("studio_new_category"))
        self.view.retranslate()

    def populate(self, entries: list[dict]) -> None:
        """Load lore data into the table."""
        self._table.blockSignals(True)
        self._table.setRowCount(0)
        self._entries = [dict(e) for e in entries]
        
        # Collect unique categories
        for e in self._entries:
            cat = e.get("category", "General")
            if cat and cat not in self._categories:
                self._categories.append(cat)
        self._refresh_category_combos()

        for ent in self._entries:
            self._add_lore_row(ent)
        
        self._table.blockSignals(False)

    def collect_data(self) -> list[dict]:
        """Gather data from table back into a list of dicts."""
        data = []
        for r in range(self._table.rowCount()):
            cat_w = self._table.cellWidget(r, 0)
            category = cat_w.currentText() if isinstance(cat_w, QComboBox) else "General"
            
            name = self._table.item(r, 1).text().strip()
            content = self._table.item(r, 2).text().strip()
            
            eid = self._table.item(r, 1).data(Qt.UserRole) or uuid.uuid4().hex
            
            data.append({
                "entry_id": eid,
                "category": category,
                "name": name,
                "content": content,
                "keywords": self._table.item(r, 3).text().strip(),
            })
        return data

    # ------------------------------------------------------------------
    # Implementation
    # ------------------------------------------------------------------

    def _add_lore_row(self, ent: dict) -> None:
        row = self._table.rowCount()
        self._table.insertRow(row)
        
        cat_combo = QComboBox()
        cat_combo.addItems(self._categories)
        cat_combo.setCurrentText(ent.get("category", "General"))
        set_cell_widget(self._table, row, 0, cat_combo)
        cat_combo.currentTextChanged.connect(lambda _: self.changed.emit())
        
        it_name = QTableWidgetItem(ent.get("name", ""))
        it_name.setData(Qt.UserRole, ent.get("entry_id", uuid.uuid4().hex))
        it_name.setIcon(self.style().standardIcon(self.style().StandardPixmap.SP_FileDialogDetailedView))
        
        it_desc = QTableWidgetItem(ent.get("content", ""))
        
        self._table.setItem(row, 1, it_name)
        self._table.setItem(row, 2, it_desc)
        self._table.setItem(row, 3, QTableWidgetItem(str(ent.get("keywords") or "")))

    @Slot()
    def _on_add_clicked(self) -> None:
        cat = self._in_category.currentText()
        name = self._in_name.text().strip() or tr("studio_new_entry")
        
        new_ent = {
            "entry_id": uuid.uuid4().hex,
            "category": cat,
            "name": name,
            "content": ""
        }
        self._add_lore_row(new_ent)
        self._in_name.clear()
        self._table.setCurrentCell(self._table.rowCount()-1, 2)
        self.changed.emit()

    @Slot()
    def _on_add_category(self) -> None:
        text, ok = QInputDialog.getText(self, tr("studio_new_category"), tr("web_cr_category"))
        if ok and text.strip():
            cat = text.strip()
            if cat not in self._categories:
                self._categories.append(cat)
                self._refresh_category_combos()
                self._in_category.setCurrentText(cat)
                for row in range(self._table.rowCount()):
                    self._table.cellWidget(row, 0).addItem(cat)
            if self._table.currentRow() >= 0:
                self._table.cellWidget(self._table.currentRow(), 0).setCurrentText(cat)
                self.view.show_row()

    def _refresh_category_combos(self) -> None:
        self._in_category.clear()
        self._in_category.addItems(self._categories)
        # We don't refresh table combos as it's destructive, but new rows will have it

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
        if self._table.signalsBlocked():
            return

        selected = self._table.selectedItems()
        if len(selected) > 1 and item in selected:
            self._table.blockSignals(True)
            new_text = item.text()
            col = item.column()
            for other in selected:
                if other != item and other.column() == col:
                    # Category column uses widgets, so we handle only columns 1 and 2
                    if other.column() > 0:
                        other.setText(new_text)
            self._table.blockSignals(False)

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
            if self._in_name.hasFocus():
                self._on_add_clicked()
            else:
                super().keyPressEvent(event)
        else:
            super().keyPressEvent(event)

