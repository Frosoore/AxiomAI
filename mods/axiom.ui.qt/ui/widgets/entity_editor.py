"""
ui/widgets/entity_editor.py

Visual entity and stat editor for the Creator Studio.
Uses a spreadsheet-like grid for direct entity management.
"""

from __future__ import annotations

import uuid
from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
    QHeaderView,
    QAbstractItemView,
    QMenu,
    QInputDialog,
    QApplication,
    QTextEdit,
    QPlainTextEdit,
)
from core.localization import tr
from ..theme import look
from .record_view import Field, RecordView, cell_text
from .table_context import selected_rows, set_cell_widget


class EntityEditorWidget(QWidget):
    """Spreadsheet-like entity builder for the Creator Studio."""

    # Canonical keys
    _ENTITY_TYPES: list[str] = ["player", "npc", "faction", "world"]

    # Emits (mode: str, custom_text: str|None)
    # mode is "auto" (from lore) or "custom"
    populate_requested = Signal(str, object)
    changed = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._entities_data: list[dict] = []
        self._stat_defs: list[dict] = []
        self._selected_row: int = -1
        self._setup_ui()

    def _setup_ui(self) -> None:
        # --- LEFT: ENTITY TABLE ---
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        
        # Input Row (Write before Add)
        input_group = QHBoxLayout()
        self._in_id = QLineEdit()
        self._in_id.setPlaceholderText(tr("id"))
        self._in_id.setToolTip("Unique identifier for the entity (e.g., 'hero_01')")
        self._in_id.returnPressed.connect(self._on_add_clicked)

        self._in_type = QComboBox()
        for etype in self._ENTITY_TYPES:
            self._in_type.addItem(tr(f"entity_{etype}"), etype)
        self._in_type.setToolTip("The category of entity (affects AI behavior)")
        
        self._in_name = QLineEdit()
        self._in_name.setPlaceholderText(tr("name"))
        self._in_name.setToolTip("Display name of the entity")
        self._in_name.returnPressed.connect(self._on_add_clicked)
        
        self._add_btn = QPushButton(f"{tr('add')} +")
        look(self._add_btn, "primary")
        self._add_btn.setToolTip("Add this entity to the universe (Enter)")
        self._add_btn.clicked.connect(self._on_add_clicked)

        input_group.addWidget(self._in_id, 2)
        input_group.addWidget(self._in_type, 2)
        input_group.addWidget(self._in_name, 3)
        input_group.addWidget(self._add_btn, 1)
        left_layout.addLayout(input_group)

        # Entity Table
        self._table = QTableWidget(0, 4)
        self._table.setHorizontalHeaderLabels([
            tr("id"), tr("type"), tr("name"), tr("description")
        ])
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self._table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self._table.setColumnWidth(0, 120)
        self._table.setColumnWidth(1, 90)
        self._table.setColumnWidth(2, 190)
        self._table.setSelectionBehavior(QAbstractItemView.SelectItems)
        self._table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self._table.setAlternatingRowColors(True)
        self._table.currentCellChanged.connect(lambda r, c, pr, pc: self._on_row_selected())
        self._table.itemChanged.connect(self._on_item_changed)
        left_layout.addWidget(self._table)

        self._del_btn = QPushButton(tr("delete"))
        self._del_btn.setToolTip(f"{tr('delete_entity_tooltip')} (Del)")
        self._del_btn.clicked.connect(self._on_delete_entity)
        left_layout.addWidget(self._del_btn)

        # --- RIGHT: STATS FOR SELECTED ENTITY ---
        self._stats_group = QGroupBox(tr("initial_stats"))
        stats_layout = QVBoxLayout(self._stats_group)

        self._stats_table = QTableWidget(0, 2)
        self._stats_table.setHorizontalHeaderLabels([tr("stat_name"), tr("initial_value")])
        self._stats_table.horizontalHeader().setStretchLastSection(True)
        self._stats_table.setColumnWidth(0, 130)
        self._stats_table.setSelectionBehavior(QAbstractItemView.SelectItems)
        stats_layout.addWidget(self._stats_table)

        stat_btn_row = QHBoxLayout()
        self._add_stat_btn = QPushButton(f"{tr('add_stat')} +")
        self._add_stat_btn.setToolTip("Add a single custom stat row")
        
        self._add_all_stats_btn = QPushButton(f"{tr('bulk_add_stats')}...")
        self._add_all_stats_btn.setToolTip("Open a dialog to select multiple stats to add at once")
        
        self._rem_stat_btn = QPushButton(tr("remove_stat"))
        self._rem_stat_btn.setToolTip("Remove the selected stat from this entity")
        
        stat_btn_row.addWidget(self._add_stat_btn)
        stat_btn_row.addWidget(self._add_all_stats_btn)
        stat_btn_row.addWidget(self._rem_stat_btn)
        stats_layout.addLayout(stat_btn_row)

        self._add_stat_btn.clicked.connect(lambda: self._on_add_stat_row())
        self._add_all_stats_btn.clicked.connect(self._on_add_all_stats)
        self._rem_stat_btn.clicked.connect(self._on_remove_stat_row)

        self._stats_table.setMinimumHeight(200)
        self._stats_table.verticalHeader().hide()
        self._stats_table.verticalHeader().setDefaultSectionSize(38)
        self.view = RecordView(
            self._table, left, "web_tab_people",
            (Field("name", 2), Field("type", 1, "choice"), Field("description", 3, "text"),
             Field("studio_code", 0, advanced=True)),
            self._on_add_clicked, self._on_delete_entity,
            title=lambda row: cell_text(self._table, row, 2),
            about=lambda row: cell_text(self._table, row, 3),
            side=lambda row: cell_text(self._table, row, 1),
            extra=(self._stats_group,),
            about_key="web_cr_people_d",
            wide_form=True,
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
        
        self._in_id.setPlaceholderText(tr("id"))
        self._in_name.setPlaceholderText(tr("name"))
        
        # Translate the add row combo
        current_in_type = self._in_type.currentData()
        self._in_type.blockSignals(True)
        self._in_type.clear()
        for etype in self._ENTITY_TYPES:
            self._in_type.addItem(tr(f"entity_{etype}"), etype)
        idx = self._in_type.findData(current_in_type)
        if idx >= 0:
            self._in_type.setCurrentIndex(idx)
        self._in_type.blockSignals(False)
        
        self._table.setHorizontalHeaderLabels([
            tr("id"), tr("type"), tr("name"), tr("description")
        ])
        
        # Translate all row combos
        for r in range(self._table.rowCount()):
            w = self._table.cellWidget(r, 1)
            if isinstance(w, QComboBox):
                current_data = w.currentData()
                w.blockSignals(True)
                w.clear()
                for etype in self._ENTITY_TYPES:
                    w.addItem(tr(f"entity_{etype}"), etype)
                idx = w.findData(current_data)
                if idx >= 0:
                    w.setCurrentIndex(idx)
                w.blockSignals(False)
        
        self._stats_group.setTitle(tr("initial_stats"))
        self._add_stat_btn.setText(f"{tr('add_stat')} +")
        self._add_all_stats_btn.setText(f"{tr('bulk_add_stats')}...")
        self._rem_stat_btn.setText(tr("remove_stat"))
        self._stats_table.setHorizontalHeaderLabels([tr("stat_name"), tr("initial_value")])
        self.view.retranslate()

    @Slot(list)
    def populate(self, entities: list[dict]) -> None:
        """Load entity data into the table."""
        self._table.blockSignals(True)
        self._table.setRowCount(0)
        self._entities_data = [dict(e) for e in entities] # Deepish copy
        
        for ent in self._entities_data:
            self._add_entity_row(ent)
        
        self._table.blockSignals(False)
        if self._table.rowCount() > 0:
            self._table.setCurrentCell(0, 2) # Select name of first entity

    @Slot(list)
    def set_stat_definitions(self, stat_defs: list[dict]) -> None:
        self._stat_defs = stat_defs

    def collect_data(self) -> list[dict]:
        """Gather data from tables back into a list of dicts."""
        self._sync_stats_from_ui()
        # Ensure description and other fields in _entities_data are up to date from table
        for r in range(self._table.rowCount()):
            # Find in data (matching by original position or ID)
            if r < len(self._entities_data):
                it_id = self._table.item(r, 0)
                it_type_widget = self._table.cellWidget(r, 1)
                it_name = self._table.item(r, 2)
                it_desc = self._table.item(r, 3)
                if it_id: self._entities_data[r]["entity_id"] = it_id.text().strip()
                if isinstance(it_type_widget, QComboBox):
                    self._entities_data[r]["entity_type"] = it_type_widget.currentData()
                if it_name: self._entities_data[r]["name"] = it_name.text().strip()
                if it_desc: self._entities_data[r]["description"] = it_desc.text().strip()
        return self._entities_data

    # ------------------------------------------------------------------
    # Implementation
    # ------------------------------------------------------------------

    def _add_entity_row(self, ent: dict) -> None:
        row = self._table.rowCount()
        self._table.insertRow(row)
        
        it_id = QTableWidgetItem(ent.get("entity_id", ""))
        it_id.setIcon(self.style().standardIcon(self.style().StandardPixmap.SP_FileDialogDetailedView))
        
        etype = ent.get("entity_type", "npc")
        type_combo = QComboBox()
        for t in self._ENTITY_TYPES:
            type_combo.addItem(tr(f"entity_{t}"), t)
        if type_combo.findData(etype) < 0:
            type_combo.addItem(etype, etype)  # a type of this universe
        type_combo.setCurrentIndex(type_combo.findData(etype))
        type_combo.currentIndexChanged.connect(self._on_type_combo_changed)
        
        it_name = QTableWidgetItem(ent.get("name", ""))
        it_desc = QTableWidgetItem(ent.get("description", ""))
        
        self._table.setItem(row, 0, it_id)
        set_cell_widget(self._table, row, 1, type_combo)
        self._table.setItem(row, 2, it_name)
        self._table.setItem(row, 3, it_desc)

    def _on_type_combo_changed(self, index: int) -> None:
        combo = self.sender()
        if not isinstance(combo, QComboBox):
            return
        # Find which row this combo belongs to
        for r in range(self._table.rowCount()):
            if self._table.cellWidget(r, 1) is combo:
                if r < len(self._entities_data):
                    self._entities_data[r]["entity_type"] = combo.currentData()
                break
        self.changed.emit()

    @Slot()
    def _on_add_clicked(self) -> None:
        """Create entity from input row."""
        eid = self._in_id.text().strip() or f"entity_{uuid.uuid4().hex[:6]}"
        name = self._in_name.text().strip() or tr("entity_npc").upper()
        etype = self._in_type.currentData()
        
        new_ent = {
            "entity_id": eid,
            "entity_type": etype,
            "name": name,
            "description": "",
            "stats": {}
        }
        self._entities_data.append(new_ent)
        self._add_entity_row(new_ent)
        self._in_id.clear()
        self._in_name.clear()
        self._in_id.setFocus() # Task 6: Return focus to start
        self._table.setCurrentCell(self._table.rowCount()-1, 2)
        self.changed.emit()

    @Slot()
    def _on_row_selected(self) -> None:
        """Load stats for the selected entity."""
        self._sync_stats_from_ui()
        row = self._table.currentRow()
        self._selected_row = row
        
        self._stats_table.setRowCount(0)
        if row < 0 or row >= len(self._entities_data):
            return
            
        ent = self._entities_data[row]
        stats = ent.get("stats", {})
        for k, v in stats.items():
            self._add_stat_row_with_data(k, v)

    @Slot()
    def _on_add_stat_row(self) -> None:
        """Add a blank stat row to the selected entity."""
        self._add_stat_row_with_data("", "")
        self.changed.emit()

    def _add_stat_row_with_data(self, key: str, value: str) -> None:
        r = self._stats_table.rowCount()
        self._stats_table.insertRow(r)
        
        key_combo = QComboBox()
        stat_names = [s["name"] for s in self._stat_defs]
        if key and key not in stat_names:
            stat_names.insert(0, key)
        key_combo.addItems(stat_names)
        key_combo.setCurrentText(key)
        set_cell_widget(self._stats_table, r, 0, key_combo)
        key_combo.currentTextChanged.connect(lambda t: self._update_stat_value_widget(r, t))
        
        self._update_stat_value_widget(r, key, value)

    def _update_stat_value_widget(self, row: int, stat_name: str, initial_val: str = None) -> None:
        sdef = next((s for s in self._stat_defs if s["name"] == stat_name), None)
        if not sdef:
            set_cell_widget(self._stats_table, row, 1, QLineEdit(str(initial_val or "")))
            return

        vtype = sdef.get("value_type", "numeric")
        params = sdef.get("parameters", {})
        if vtype == "numeric":
            spin = QDoubleSpinBox()
            spin.setRange(float(params.get("min", -999999)), float(params.get("max", 999999)))
            
            # Robust conversion
            try:
                if initial_val in (None, "", "{}"):
                    val = float(params.get("min", 0))
                else:
                    val = float(initial_val)
            except (ValueError, TypeError):
                val = float(params.get("min", 0))
                
            spin.setValue(val)
            if initial_val not in (None, "", "{}"):
                # The box rounds and clamps: what the user did not touch is saved as it was.
                spin.setProperty("untouched", [spin.value(), str(initial_val)])
            set_cell_widget(self._stats_table, row, 1, spin)
        elif vtype == "categorical":
            cb = QComboBox()
            options = list(params.get("options", []))
            if initial_val and initial_val not in options:
                options.insert(0, initial_val)
            cb.addItems(options)
            if initial_val in options: cb.setCurrentText(initial_val)
            set_cell_widget(self._stats_table, row, 1, cb)

    def _sync_stats_from_ui(self) -> None:
        """Save current stats table into the active entity dict."""
        if self._selected_row < 0 or self._selected_row >= len(self._entities_data):
            return
            
        stats = {}
        for r in range(self._stats_table.rowCount()):
            key_w = self._stats_table.cellWidget(r, 0)
            val_w = self._stats_table.cellWidget(r, 1)
            
            key = key_w.currentText() if isinstance(key_w, QComboBox) else ""
            if isinstance(val_w, QDoubleSpinBox):
                number, untouched = val_w.value(), val_w.property("untouched")
                if untouched and untouched[0] == number: val = untouched[1]
                else: val = str(int(number)) if number.is_integer() else str(number)
            elif isinstance(val_w, QComboBox): val = val_w.currentText()
            else: val = val_w.text() if hasattr(val_w, "text") else ""
            
            if key: stats[key] = val
        self._entities_data[self._selected_row]["stats"] = stats

    @Slot()
    def _on_add_all_stats(self) -> None:
        if self._selected_row < 0: return
        
        from PySide6.QtWidgets import QDialog, QListWidget, QListWidgetItem, QVBoxLayout, QDialogButtonBox
        
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("select_stats"))
        dlg.resize(300, 400)
        dlg_layout = QVBoxLayout(dlg)
        
        list_w = QListWidget()
        existing_keys = [self._stats_table.cellWidget(r, 0).currentText() 
                         for r in range(self._stats_table.rowCount()) 
                         if isinstance(self._stats_table.cellWidget(r, 0), QComboBox)]
        
        for sdef in self._stat_defs:
            it = QListWidgetItem(sdef["name"])
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Unchecked if sdef["name"] in existing_keys else Qt.Checked)
            list_w.addItem(it)
            
        dlg_layout.addWidget(list_w)
        
        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        dlg_layout.addWidget(btns)
        
        if dlg.exec() == QDialog.Accepted:
            for i in range(list_w.count()):
                it = list_w.item(i)
                if it.checkState() == Qt.Checked and it.text() not in existing_keys:
                    self._add_stat_row_with_data(it.text(), "")
            self.changed.emit()

    @Slot()
    def _on_remove_stat_row(self) -> None:
        for r in reversed(selected_rows(self._stats_table)):
            self._stats_table.removeRow(r)
        self.changed.emit()

    @Slot()
    def _on_delete_entity(self) -> None:
        self._sync_stats_from_ui()
        rows = selected_rows(self._table)
        if not rows:
            return
        # Block signals: removeRow would fire currentCellChanged and make
        # _on_row_selected flush the old stats into the wrong entity.
        self._table.blockSignals(True)
        for r in reversed(rows):
            if r < len(self._entities_data):
                del self._entities_data[r]
            self._table.removeRow(r)
        self._table.blockSignals(False)
        self._selected_row = -1
        if self._table.rowCount():
            self._table.setCurrentCell(min(rows[0], self._table.rowCount() - 1), 2)
        self._on_row_selected()
        self.changed.emit()

    def context_targets(self):
        return [
            (self._table, self._on_delete_entity),
            (self._stats_table, self._on_remove_stat_row),
        ]

    def context_add(self, under=None) -> None:
        if under is not None and self._stats_group.isAncestorOf(under):
            self._on_add_stat_row()
        else:
            self._on_add_clicked()

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        """Handle bulk editing: if multiple cells are selected, apply change to all."""
        if self._table.signalsBlocked():
            return

        selected = self._table.selectedItems()
        if len(selected) > 1 and item in selected:
            self._table.blockSignals(True)
            new_text = item.text()
            col = item.column()
            for other in selected:
                if other != item and other.column() == col:
                    # Check if it's the 'type' column (readonly-ish)
                    if col == 1: continue 
                    other.setText(new_text)
            self._table.blockSignals(False)

        self.changed.emit()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Delete:
            focus_widget = QApplication.focusWidget()
            if isinstance(focus_widget, (QLineEdit, QTextEdit, QPlainTextEdit)):
                super().keyPressEvent(event)
                return

            if self._stats_table.hasFocus() or self._stats_table.isAncestorOf(focus_widget):
                if selected_rows(self._stats_table):
                    self._on_remove_stat_row()
                    return
            else:
                if selected_rows(self._table):
                    self._on_delete_entity()
                    return
            super().keyPressEvent(event)
        elif event.key() == Qt.Key_Return or event.key() == Qt.Key_Enter:
            # If focusing an input field, trigger add
            if self._in_id.hasFocus() or self._in_name.hasFocus():
                self._on_add_clicked()
            else:
                super().keyPressEvent(event)
        else:
            super().keyPressEvent(event)

