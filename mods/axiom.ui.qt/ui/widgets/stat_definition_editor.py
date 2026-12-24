"""
ui/widgets/stat_definition_editor.py

Visual editor for Stat Definitions in the Creator Studio.
Uses a spreadsheet-like grid for direct editing and keyboard navigation.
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
    QVBoxLayout,
    QWidget,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QAbstractItemView,
    QMessageBox,
    QApplication,
    QTextEdit,
    QPlainTextEdit,
)
from core.localization import tr
from .table_context import selected_rows, set_cell_widget

try:
    from axiom.presets import STAT_PRESETS
except ImportError:
    STAT_PRESETS = {}


class StatDefinitionEditorWidget(QWidget):
    """Spreadsheet-like builder for the Creator Studio Stats tab."""

    changed = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._setup_ui()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)

        # Header & Presets
        top_row = QHBoxLayout()
        self._header = QLabel(f"<b>{tr('stats')}</b>")
        top_row.addWidget(self._header)
        top_row.addStretch()

        self._preset_combo = QComboBox()
        self._preset_combo.addItems(list(STAT_PRESETS.keys()))
        self._preset_btn = QPushButton(tr("apply_preset"))
        self._preset_btn.setToolTip(tr("apply_preset_tooltip"))
        top_row.addWidget(self._preset_combo)
        top_row.addWidget(self._preset_btn)
        self._preset_btn.clicked.connect(self._on_apply_preset)
        layout.addLayout(top_row)

        # Input Row (Write before Add)
        input_group = QHBoxLayout()
        self._id_input = QLineEdit()
        self._id_input.setPlaceholderText(f"{tr('stat')} ID")
        self._id_input.setToolTip("Unique internal key for the stat (e.g., 'str', 'hp')")
        self._id_input.returnPressed.connect(self._on_add_clicked)

        self._name_input = QLineEdit()
        self._name_input.setPlaceholderText(tr("name"))
        self._name_input.setToolTip("User-friendly name of the stat")
        self._name_input.returnPressed.connect(self._on_add_clicked)

        self._type_combo = QComboBox()
        self._type_combo.addItem(tr("numeric"), "numeric")
        self._type_combo.addItem(tr("categorical"), "categorical")
        self._type_combo.setToolTip("Numeric (0-100) or Categorical (List of options)")
        
        self._add_btn = QPushButton(f"{tr('add')} +")
        self._add_btn.setStyleSheet("background-color: #27ae60; font-weight: bold;")
        self._add_btn.setToolTip("Add this stat definition to the universe (Enter)")
        
        input_group.addWidget(self._id_input, 2)
        input_group.addWidget(self._name_input, 3)
        input_group.addWidget(self._type_combo, 2)
        input_group.addWidget(self._add_btn, 1)
        layout.addLayout(input_group)

        self._add_btn.clicked.connect(self._on_add_clicked)

        # Main Table
        self._table = QTableWidget(0, 5)
        self._table.setHorizontalHeaderLabels([
            tr("id"), tr("name"), tr("type"), tr("description"), tr("options")
        ])
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self._table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self._table.setColumnWidth(0, 120)
        self._table.setColumnWidth(1, 150)
        self._table.setColumnWidth(2, 140)
        self._table.setSelectionBehavior(QAbstractItemView.SelectItems)
        self._table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self._table.setAlternatingRowColors(True)
        self._table.itemChanged.connect(self._on_item_changed)
        layout.addWidget(self._table)

        # Bottom Actions
        bottom_row = QHBoxLayout()
        self._del_btn = QPushButton(tr("delete"))
        self._del_btn.setToolTip(f"{tr('delete_stat_tooltip')} (Del)")
        bottom_row.addWidget(self._del_btn)
        bottom_row.addStretch()
        layout.addLayout(bottom_row)

        self._del_btn.clicked.connect(self._on_delete_stat)

    @Slot(list)
    def populate(self, stats: list[dict]) -> None:
        """Populate the table from a list of stat definitions."""
        self._table.blockSignals(True)
        self._table.setRowCount(0)
        for s in stats:
            self._add_row(s)
        self._table.blockSignals(False)

    def collect_data(self) -> list[dict]:
        """Return the current table state as a list of stat definitions."""
        stats = []
        for row in range(self._table.rowCount()):
            item_id = self._table.item(row, 0)
            item_name = self._table.item(row, 1)
            item_desc = self._table.item(row, 3)
            item_params = self._table.item(row, 4)

            sid = item_id.text().strip() if item_id else ""
            name = item_name.text().strip() if item_name else ""
            desc = item_desc.text().strip() if item_desc else ""
            params_raw = item_params.text().strip() if item_params else ""

            type_widget = self._table.cellWidget(row, 2)
            if isinstance(type_widget, QComboBox):
                vtype = type_widget.currentData() or "numeric"
            else:
                item_type = self._table.item(row, 2)
                vtype_display = item_type.text().strip() if item_type else ""
                vtype = "numeric" if vtype_display == tr("numeric") else "categorical"
            
            # The cell only shows the bounds or the options: the other settings (start value,
            # temporary stat...) are kept as loaded.
            loaded = (item_id.data(Qt.UserRole) if item_id else None) or {}
            params = {k: v for k, v in loaded.items() if k not in ("min", "max", "options")}
            if vtype == "numeric":
                for part in params_raw.split(","):
                    key, _, value = part.partition(":")
                    key = key.strip().lower()
                    if key not in ("min", "max"):
                        continue
                    try:
                        number = float(value)
                    except ValueError:
                        number = loaded.get(key)  # unreadable: what it was, if anything
                    if number is not None:
                        params[key] = int(number) if float(number).is_integer() else number
            else:
                options = [o.strip() for o in params_raw.split(",") if o.strip()]
                params["options"] = options

            stats.append({
                "stat_id": sid,
                "name": name,
                "description": desc,
                "value_type": vtype,
                "parameters": params
            })
        return stats

    def retranslate_ui(self) -> None:
        """Refresh all UI text for the current language."""
        self._header.setText(f"<b>{tr('stats')}</b>")
        self._add_btn.setText(f"{tr('add')} +")
        self._del_btn.setText(tr("delete"))
        self._preset_btn.setText(tr("apply_preset"))
        
        self._id_input.setPlaceholderText(f"{tr('stat')} ID")
        self._name_input.setPlaceholderText(tr("name"))
        
        # Update input type combo
        current_in = self._type_combo.currentData() or ("numeric" if self._type_combo.currentIndex() == 0 else "categorical")
        self._type_combo.blockSignals(True)
        self._type_combo.clear()
        self._type_combo.addItem(tr("numeric"), "numeric")
        self._type_combo.addItem(tr("categorical"), "categorical")
        idx = self._type_combo.findData(current_in)
        if idx >= 0:
            self._type_combo.setCurrentIndex(idx)
        self._type_combo.blockSignals(False)

        # Update all row type combos
        for r in range(self._table.rowCount()):
            w = self._table.cellWidget(r, 2)
            if isinstance(w, QComboBox):
                cur_data = w.currentData()
                w.blockSignals(True)
                w.clear()
                w.addItem(tr("numeric"), "numeric")
                w.addItem(tr("categorical"), "categorical")
                c_idx = w.findData(cur_data)
                if c_idx >= 0:
                    w.setCurrentIndex(c_idx)
                w.blockSignals(False)

        self._table.setHorizontalHeaderLabels([
            tr("id"), tr("name"), tr("type"), tr("description"), tr("options")
        ])

    def _add_row(self, stat: dict | None = None) -> None:
        row = self._table.rowCount()
        self._table.insertRow(row)

        if not stat:
            stat = {
                "stat_id": f"stat_{uuid.uuid4().hex[:6]}",
                "name": tr("new_stat"),
                "value_type": "numeric",
                "description": "",
                "parameters": {"min": 0, "max": 100}
            }

        it_id = QTableWidgetItem(stat.get("stat_id", ""))
        it_id.setData(Qt.UserRole, dict(stat.get("parameters") or {}))
        it_id.setIcon(self.style().standardIcon(self.style().StandardPixmap.SP_FileDialogDetailedView))
        it_name = QTableWidgetItem(stat.get("name", ""))
        
        vtype = stat.get("value_type", "numeric")
        type_combo = QComboBox()
        type_combo.addItem(tr("numeric"), "numeric")
        type_combo.addItem(tr("categorical"), "categorical")
        idx = type_combo.findData(vtype)
        if idx >= 0:
            type_combo.setCurrentIndex(idx)
        type_combo.currentIndexChanged.connect(self._on_type_combo_changed)
        
        it_desc = QTableWidgetItem(stat.get("description", ""))
        
        params = stat.get("parameters", {})
        if vtype == "numeric":
            from core.localization import fmt_num
            params_str = ", ".join(f"{k}:{fmt_num(params[k])}" for k in ("min", "max") if k in params)
        else:
            params_str = ", ".join(params.get("options", []))
        it_params = QTableWidgetItem(params_str)

        self._table.setItem(row, 0, it_id)
        self._table.setItem(row, 1, it_name)
        set_cell_widget(self._table, row, 2, type_combo)
        self._table.setItem(row, 3, it_desc)
        self._table.setItem(row, 4, it_params)

    @Slot(int)
    def _on_type_combo_changed(self, index: int) -> None:
        combo = self.sender()
        if not isinstance(combo, QComboBox):
            return
        row = -1
        for r in range(self._table.rowCount()):
            if self._table.cellWidget(r, 2) is combo:
                row = r
                break
        if row < 0:
            return

        new_type = combo.currentData()
        item_params = self._table.item(row, 4)
        if item_params:
            txt = item_params.text().strip()
            if new_type == "numeric" and not ("min:" in txt or "max:" in txt):
                self._table.blockSignals(True)
                item_params.setText("min:0, max:100")
                self._table.blockSignals(False)
            elif new_type == "categorical" and ("min:" in txt or "max:" in txt):
                self._table.blockSignals(True)
                item_params.setText("")
                self._table.blockSignals(False)
        self.changed.emit()

    @Slot()
    def _on_add_clicked(self) -> None:
        """Add new stat using data from the input row."""
        sid = self._id_input.text().strip()
        name = self._name_input.text().strip()
        vtype = self._type_combo.currentData() or ("numeric" if self._type_combo.currentIndex() == 0 else "categorical")

        if not sid:
            sid = f"stat_{uuid.uuid4().hex[:6]}"
        if not name:
            name = tr("new_stat")

        new_stat = {
            "stat_id": sid,
            "name": name,
            "value_type": vtype,
            "description": "",
            "parameters": {"min": 0, "max": 100} if vtype == "numeric" else {"options": []}
        }
        self._add_row(new_stat)
        self._id_input.clear()
        self._name_input.clear()
        self.changed.emit()

    @Slot()
    def _on_delete_stat(self) -> None:
        """Remove the selected row(s)."""
        rows = selected_rows(self._table)
        for r in reversed(rows):
            self._table.removeRow(r)
        if rows:
            self.changed.emit()

    def context_targets(self):
        return [(self._table, self._on_delete_stat)]

    def context_add(self, under=None) -> None:
        self._on_add_clicked()

    @Slot()
    def _on_apply_preset(self) -> None:
        """Add all stats from the selected preset pack."""
        preset_name = self._preset_combo.currentText()
        if preset_name not in STAT_PRESETS:
            return

        for stat_template in STAT_PRESETS[preset_name]:
            new_stat = {
                "stat_id": uuid.uuid4().hex[:6],
                "name": stat_template["name"],
                "description": stat_template.get("description", ""),
                "value_type": stat_template["value_type"],
                "parameters": stat_template.get("parameters", {})
            }
            self._add_row(new_stat)
        self.changed.emit()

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
                    # Column 2 is 'type' which is locked
                    if other.column() != 2:
                        other.setText(new_text)
            self._table.blockSignals(False)

        self.changed.emit()

    def keyPressEvent(self, event) -> None:
        """Handle shortcuts for Add and Delete."""
        if event.key() == Qt.Key_Delete:
            focus_widget = QApplication.focusWidget()
            if isinstance(focus_widget, (QLineEdit, QTextEdit, QPlainTextEdit)):
                super().keyPressEvent(event)
                return
            if selected_rows(self._table):
                self._on_delete_stat()
                return
            super().keyPressEvent(event)
        elif event.key() == Qt.Key_Return or event.key() == Qt.Key_Enter:
            if self._id_input.hasFocus() or self._name_input.hasFocus():
                self._on_add_clicked()
            else:
                super().keyPressEvent(event)
        else:
            super().keyPressEvent(event)

