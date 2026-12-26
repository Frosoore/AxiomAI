"""ui/widgets/mod_row.py - one mod in the list of the manager: a switch, its name, one sentence."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QModelIndex, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QStyle, QStyledItemDelegate

from .switch import paint_switch

HEADING, ON, ABOUT, SIDE = (Qt.ItemDataRole.UserRole + n for n in range(1, 5))
_LEFT, _HEAD, _ROW = 64, 34, 58


class ModRow(QStyledItemDelegate):
    """The first row of a group carries its heading, so that every row of the list is a mod."""

    switched = Signal(QModelIndex)

    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        return QSize(200, _ROW + (_HEAD if index.data(HEADING) else 0))

    def paint(self, painter: QPainter, option, index) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = QRect(option.rect)
        small = QFont(option.font)
        small.setPointSizeF(max(8.0, option.font.pointSizeF() - 2))
        bold = QFont(option.font)
        bold.setBold(True)
        if index.data(HEADING):
            heading = QFont(small)
            heading.setBold(True)
            painter.setFont(heading)
            painter.setPen(QColor("#a6adc8"))
            painter.drawText(area.adjusted(12, 8, -12, 0), Qt.AlignmentFlag.AlignTop, index.data(HEADING))
            area.setTop(area.top() + _HEAD)
        if option.state & QStyle.StateFlag.State_Selected:
            painter.setPen(QPen(QColor("#f9e2af"), 1) if option.state & QStyle.StateFlag.State_HasFocus else Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#313244"))
            painter.drawRoundedRect(QRectF(area).adjusted(2, 2, -2, -2), 8, 8)
        on = bool(index.data(ON))
        paint_switch(painter, QRectF(12, area.center().y() - 9, 36, 20), on)
        side = index.data(SIDE) or ""
        painter.setFont(small)
        side_width = QFontMetrics(small).horizontalAdvance(side) + 12 if side else 0
        painter.setPen(QColor("#f9e2af"))
        painter.drawText(area.adjusted(0, 0, -12, 0), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, side)
        text = area.adjusted(_LEFT, 9, -12 - side_width, -9)
        painter.setPen(QColor("#a6adc8"))
        painter.drawText(text, Qt.AlignmentFlag.AlignBottom, QFontMetrics(small).elidedText(
            index.data(ABOUT) or "", Qt.TextElideMode.ElideRight, text.width()))
        painter.setFont(bold)
        painter.setPen(QColor("#cdd6f4" if on else "#a6adc8"))
        painter.drawText(text, Qt.AlignmentFlag.AlignTop, QFontMetrics(bold).elidedText(
            index.data(Qt.ItemDataRole.DisplayRole) or "", Qt.TextElideMode.ElideRight, text.width()))
        painter.restore()

    def editorEvent(self, event, _model, option, index) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Space:
            self.switched.emit(index)
            return True
        clicked = event.type() == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton
        top = option.rect.top() + (_HEAD if index.data(HEADING) else 0)
        if clicked and event.position().x() < _LEFT - 8 and event.position().y() > top:
            self.switched.emit(index)
            return True
        return False
