"""ui/widgets/switch.py - a check box drawn as a switch: on or off at a glance."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QCheckBox

_WIDTH, _HEIGHT = 36, 20


def paint_switch(painter: QPainter, track: QRectF, on: bool, focused: bool = False) -> None:
    painter.setPen(QPen(QColor("#f9e2af"), 1.5) if focused else Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#89b4fa" if on else "#45475a"))
    painter.drawRoundedRect(track, track.height() / 2, track.height() / 2)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#11111b" if on else "#a6adc8"))
    size = track.height() - 6
    painter.drawEllipse(QRectF(track.right() - size - 3 if on else track.left() + 3, track.top() + 3, size, size))


class Switch(QCheckBox):
    """Its text, if any, is for the readers of screens: write the label beside it."""

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(_WIDTH + 4, _HEIGHT + 4)

    minimumSizeHint = sizeHint  # noqa: N815

    def hitButton(self, pos: QPoint) -> bool:  # noqa: N802
        return self.rect().contains(pos)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setOpacity(1.0 if self.isEnabled() else 0.45)
        paint_switch(painter, QRectF(2, (self.height() - _HEIGHT) / 2, _WIDTH, _HEIGHT), self.isChecked(), self.hasFocus())
