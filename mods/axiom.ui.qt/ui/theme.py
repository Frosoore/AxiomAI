"""mods/axiom.ui.qt/ui/theme.py

The few looks shared by every screen. The colours are in the style sheet of the application
(``main.py``), which reads the property ``look`` of a widget.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QDateTime, QLocale, Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QLabel, QWidget

from core.localization import tr

_MODES = {"Companion": "companion", "Hardcore": "hardcore", "Multiplayer": "multiplayer"}


def look(widget: Any, name: str) -> Any:
    """Give ``widget`` a look: ``primary``, ``danger``, ``link``, ``quiet``, ``card``, ``accent``,
    ``title``, ``heading``, ``name`` or ``muted``."""
    if widget.property("look") != name:
        widget.setProperty("look", name)
        if isinstance(widget, QWidget):  # a look changed after the widget was shown
            widget.style().unpolish(widget)
            widget.style().polish(widget)
    return widget


class ShortLabel(QLabel):
    """One line cut with "…" when there is no room; the whole text is then in its tooltip."""

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.drawText(self.rect(), int(self.alignment()), self.fontMetrics().elidedText(
            self.text(), Qt.TextElideMode.ElideRight, self.width()))

    def is_cut(self) -> bool:
        return self.fontMetrics().horizontalAdvance(self.text()) > self.width()


def short_date(iso: str | None) -> str:
    """A date of the engine (UTC) in the words of the player's language; "" when unreadable."""
    text = str(iso or "").replace(" ", "T")
    date = QDateTime.fromString(text[:19], Qt.DateFormat.ISODate)
    if not date.isValid():
        return ""
    if text.endswith("Z") or "+" in text[19:]:
        date = QDateTime.fromString(text[:19] + "Z", Qt.DateFormat.ISODate).toLocalTime()
    from axiom.config import load_config
    locale = QLocale(load_config().language)
    return f"{locale.toString(date.date(), 'd MMM yyyy')}, {locale.toString(date.time(), 'HH:mm')}"


def save_summary(save: dict) -> str:
    """One line about a game, as on the site: mode, turn, last played."""
    mode = _MODES.get(save.get("difficulty") or "")
    turn = tr("turn_fmt", count=save["turn_id"]) if save.get("turn_id") is not None else ""
    return " · ".join(filter(None, (tr(mode) if mode else "", turn, short_date(save.get("last_updated")))))
