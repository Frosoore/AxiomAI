"""ui/widgets/record_view.py

A table of the Creator Studio seen as a list and a form: names on the left, one record on the
right. The table stays the only place where the data is, and can be shown again to edit many rows
at once; the list and the form read and write its cells.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from PySide6.QtCore import QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from core.localization import tr

from ..theme import ShortLabel, look
from .advanced_section import AdvancedSection


@dataclass(frozen=True)
class Field:
    """A cell of the row in the form. ``kind``: ``line``, ``text``, ``number``, ``choice`` (the
    choices of the cell itself), ``lines`` (a JSON list, one line each). ``beside``: on the line of the field above."""

    label: str
    column: int
    kind: str = "line"
    advanced: bool = False
    beside: bool = False


def json_lines(cell: str) -> str:
    """``["a", "b"]`` as two lines; anything else as it is."""
    try:
        values = json.loads(cell or "[]")
    except ValueError:
        return cell
    simple = isinstance(values, list) and all(isinstance(v, str) and "\n" not in v for v in values)
    return "\n".join(values) if simple else cell


def lines_json(text: str) -> str:
    try:
        if isinstance(json.loads(text), list):
            return text  # the list itself, too rich for lines
    except ValueError:
        pass
    return json.dumps([line.strip() for line in text.splitlines() if line.strip()], ensure_ascii=False)


def cell_text(table: QTableWidget, row: int, column: int) -> str:
    """What a cell shows ("" while the row is being built)."""
    widget, item = table.cellWidget(row, column), table.item(row, column)
    return widget.currentText() if isinstance(widget, QComboBox) else item.text() if item is not None else ""


class _Rows(QStyledItemDelegate):
    def __init__(self, view: RecordView) -> None:
        super().__init__(view)
        self._view = view

    def sizeHint(self, _option, _index) -> QSize:  # noqa: N802
        return QSize(160, 56)

    def paint(self, painter: QPainter, option, index) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = QRect(option.rect)
        current = self._view.table.currentRow() == index.row()
        if current or option.state & QStyle.StateFlag.State_Selected:
            focused = current and option.state & QStyle.StateFlag.State_HasFocus
            painter.setPen(QPen(QColor("#f9e2af"), 1) if focused else Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#313244"))
            painter.drawRoundedRect(QRectF(area).adjusted(2, 2, -2, -2), 8, 8)
        small, bold = QFont(option.font), QFont(option.font)
        small.setPointSizeF(max(8.0, option.font.pointSizeF() - 2))
        bold.setBold(True)
        side = self._view.side(index.row())
        painter.setFont(small)
        painter.setPen(QColor("#a6adc8"))
        painter.drawText(area.adjusted(0, 0, -14, 0), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, side)
        taken = QFontMetrics(small).horizontalAdvance(side) + 12 if side else 0
        text = area.adjusted(14, 8, -14 - taken, -8)
        about = " ".join(self._view.about(index.row()).split())
        painter.drawText(text, Qt.AlignmentFlag.AlignBottom,
                         QFontMetrics(small).elidedText(about, Qt.TextElideMode.ElideRight, text.width()))
        painter.setFont(bold)
        painter.setPen(QColor("#cdd6f4"))
        painter.drawText(text, Qt.AlignmentFlag.AlignTop if about else Qt.AlignmentFlag.AlignVCenter,
                         QFontMetrics(bold).elidedText(
                             self._view.title(index.row()) or "…", Qt.TextElideMode.ElideRight, text.width()))
        painter.restore()


class RecordView(QWidget):
    """``page`` holds ``table`` and is shown by "As a table"."""

    shown = Signal(int)  # the row now in the form, -1 for none

    def __init__(
        self,
        table: QTableWidget,
        page: QWidget,
        title_key: str,
        fields: Sequence[Field],
        add: Callable[[], None],
        delete: Callable[[], None],
        title: Callable[[int], str],
        about: Callable[[int], str] = lambda _row: "",
        side: Callable[[int], str] = lambda _row: "",
        head: Sequence[QWidget] = (),
        extra: Sequence[QWidget] = (),
        advanced_extra: Sequence[QWidget] = (),
        about_key: str = "",
        wide_form: bool = False,
    ) -> None:
        super().__init__()
        self.table, self.title, self.about, self.side = table, title, about, side
        self._title_key, self._about_key, self._add = title_key, about_key, add
        self._filling = False
        self._fields: list[tuple[Field, QLabel, QWidget]] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        self._title = look(QLabel(), "heading")
        self._count = look(QLabel(), "muted")
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setMaximumWidth(180)
        self.search.textChanged.connect(self._filter)
        self.table_btn = look(QPushButton(), "link")
        self.table_btn.setCheckable(True)
        self.table_btn.toggled.connect(self._show_table)
        self.add_btn = look(QPushButton(), "primary")
        self.add_btn.clicked.connect(self._on_add)
        bar.addWidget(self._title)
        bar.addWidget(self._count)
        bar.addStretch()
        bar.addWidget(self.search, 1)
        for widget in (*head, self.table_btn, self.add_btn):
            bar.addWidget(widget)
        layout.addLayout(bar)
        self._about = look(QLabel(), "muted")
        self._about.setWordWrap(True)
        self._about.setVisible(bool(about_key))
        layout.addWidget(self._about)

        self.list = QListView()
        self.list.setModel(table.model())
        self.list.setSelectionModel(table.selectionModel())
        self.list.setModelColumn(fields[0].column)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setItemDelegate(_Rows(self))
        look(self.list, "rows")
        left = look(QFrame(), "card")
        self._pages = QStackedWidget()
        self._pages.addWidget(self.list)
        self._pages.addWidget(page)
        QVBoxLayout(left).addWidget(self._pages)

        form_page = look(QFrame(), "card")
        form = QVBoxLayout(form_page)
        form.setContentsMargins(18, 14, 18, 16)
        top = QHBoxLayout()
        self._name = look(ShortLabel(), "name")
        self.delete_btn = look(QPushButton(), "danger")
        self.delete_btn.clicked.connect(delete)
        top.addWidget(self._name, 1)
        top.addWidget(self.delete_btn)
        form.addLayout(top)
        self._advanced = AdvancedSection(title_key="studio_advanced")
        deep = QVBoxLayout()
        line: QHBoxLayout | None = None
        for field in fields:
            box = QVBoxLayout()
            box.setSpacing(4)
            label, widget = QLabel(), self._widget(field)
            label.setBuddy(widget)
            box.addWidget(label)
            box.addWidget(widget)
            if not field.beside or line is None:
                line = QHBoxLayout()
                (deep if field.advanced else form).addLayout(line)
            line.addLayout(box, 1)
            self._fields.append((field, label, widget))
        for widget in extra:
            form.addWidget(widget)
        for widget in advanced_extra:
            deep.addWidget(widget)
        self._advanced.form.addRow(deep)
        form.addWidget(self._advanced)
        self._advanced.setVisible(bool(advanced_extra) or any(f.advanced for f in fields))
        form.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(form_page)
        self._form = scroll

        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(left)
        split.addWidget(scroll)
        split.setHandleWidth(12)
        split.setSizes([480, 520] if wide_form else [560, 420])
        layout.addWidget(split, 1)

        self._first = QTimer(self)  # once the rows are all there
        self._first.setSingleShot(True)
        self._first.timeout.connect(self._choose_first)

        # The signals of the model come even while the editor silences those of the table.
        model = table.model()
        for signal in (model.rowsInserted, model.rowsRemoved, model.modelReset):
            signal.connect(self._rows_changed)
        model.dataChanged.connect(self._data_changed)
        table.selectionModel().currentChanged.connect(lambda _new, _old: self.show_row())
        self.retranslate()
        self.show_row()

    def retranslate(self) -> None:
        self._title.setText(tr(self._title_key))
        self._about.setText(tr(self._about_key) if self._about_key else "")
        self.search.setPlaceholderText(tr("studio_search"))
        self.table_btn.setText(tr("studio_as_cards" if self.table_btn.isChecked() else "studio_as_table"))
        self.table_btn.setToolTip(tr("studio_as_table_tip"))
        self.add_btn.setText(tr("add"))
        self.delete_btn.setText(tr("delete"))
        self._advanced.retranslate()
        for field, label, _widget in self._fields:
            label.setText(tr(field.label))
        self.list.viewport().update()

    # ------------------------------------------------------------------
    # The list
    # ------------------------------------------------------------------

    def _rows_changed(self, *_args) -> None:
        self._count.setText(str(self.table.rowCount()))
        if self.search.text():
            self._filter()
        self.show_row()
        self._first.start(0)

    def _choose_first(self) -> None:
        if self.table.currentRow() < 0 < self.table.rowCount():
            self.table.setCurrentCell(0, self._fields[0][0].column)

    def _filter(self, _text: str = "") -> None:
        wanted = self.search.text().strip().lower()
        for row in range(self.table.rowCount()):
            words = f"{self.title(row)} {self.about(row)} {self.side(row)}".lower()
            self.list.setRowHidden(row, bool(wanted) and wanted not in words)

    def _on_add(self) -> None:
        self.search.clear()
        self._add()
        last = self.table.rowCount() - 1
        self.table.setCurrentCell(last, self._fields[0][0].column)
        self.list.scrollTo(self.table.model().index(last, self.list.modelColumn()))
        first = self._fields[0][2]
        first.setFocus()
        if isinstance(first, QLineEdit):
            first.selectAll()

    def _show_table(self, on: bool) -> None:
        self._pages.setCurrentIndex(1 if on else 0)
        self.search.setVisible(not on)
        self.retranslate()

    # ------------------------------------------------------------------
    # The form
    # ------------------------------------------------------------------

    def _widget(self, field: Field) -> QWidget:
        if field.kind in ("text", "lines"):
            text = QPlainTextEdit()
            text.setMinimumHeight(110)
            text.setTabChangesFocus(True)
            text.textChanged.connect(lambda: self._write(
                field, text.toPlainText() if field.kind == "text" else lines_json(text.toPlainText())))
            return text
        if field.kind == "choice":
            combo = QComboBox()
            combo.currentIndexChanged.connect(lambda index: self._write(field, index))
            return combo
        if field.kind == "number":
            spin = QSpinBox()
            spin.setRange(-999999, 999999)
            spin.valueChanged.connect(lambda value: self._write(field, value))
            return spin
        line = QLineEdit()
        line.textEdited.connect(lambda value: self._write(field, value))
        return line

    def _write(self, field: Field, value: object) -> None:
        row = self.table.currentRow()
        if self._filling or row < 0:
            return
        cell = self.table.cellWidget(row, field.column)
        self._filling = True  # the form already shows it
        try:
            if isinstance(cell, QComboBox):
                cell.setCurrentIndex(int(value))
            elif isinstance(cell, QSpinBox):
                cell.setValue(int(value))
            elif self.table.item(row, field.column) is not None:
                # One record at a time: the table copies an edit to every selected cell.
                self.table.selectionModel().select(
                    self.table.model().index(row, field.column),
                    self.table.selectionModel().SelectionFlag.ClearAndSelect)
                self.table.item(row, field.column).setText(str(value))
        finally:
            self._filling = False
        self.refresh()
        if field.kind == "choice":
            self.shown.emit(row)  # what else the form shows may depend on it

    def refresh(self) -> None:
        """The name above the form and the rows of the list, after an edit."""
        row = self.table.currentRow()
        self._name.setText(self.title(row) if row >= 0 else "")
        self._name.update()
        self.list.viewport().update()

    def _data_changed(self, first, last, _roles=()) -> None:
        if not self._filling and first.row() <= self.table.currentRow() <= last.row():
            self.show_row()
        self.list.viewport().update()

    def show_row(self) -> None:
        """Fill the form with the current row."""
        row = self.table.currentRow()
        self._form.widget().setEnabled(row >= 0)
        self._filling = True
        try:
            for field, _label, widget in self._fields:
                cell = self.table.cellWidget(row, field.column) if row >= 0 else None
                item = self.table.item(row, field.column) if row >= 0 else None
                text = item.text() if item is not None else ""
                if field.kind == "lines":
                    text = json_lines(text)
                if isinstance(widget, QComboBox):
                    widget.clear()
                    if isinstance(cell, QComboBox):
                        for i in range(cell.count()):
                            widget.addItem(cell.itemText(i), cell.itemData(i))
                        widget.setCurrentIndex(cell.currentIndex())
                elif isinstance(widget, QSpinBox):
                    if isinstance(cell, QSpinBox):
                        widget.setRange(cell.minimum(), cell.maximum())
                        widget.setValue(cell.value())
                    else:
                        widget.setValue(int(text) if text.lstrip("-").isdigit() else 0)
                elif isinstance(widget, QPlainTextEdit):
                    if widget.toPlainText() != text:
                        widget.setPlainText(text)
                elif widget.text() != text:
                    widget.setText(text)
        finally:
            self._filling = False
        self.refresh()
        self.shown.emit(row)
