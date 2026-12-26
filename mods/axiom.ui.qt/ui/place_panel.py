"""ui/place_panel.py

Where the player is, on the game screen: a small map, the ways out, and the whole known map in a
window. Going somewhere only writes the action: the player may change it before it is sent, and
the engine makes the journey as long as the place is still named (``travel_to``).
"""

from __future__ import annotations

from html import escape
from typing import Any

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout, QWidget

from core.localization import fmt_num, tr

from .help_bridge import doc
from .theme import look
from .widgets.story_map import StoryMap

_SHOWN_WAYS = 6


def duration(minutes: float) -> str:
    """"45 min", "5 h", "12 days"."""
    if minutes < 60:
        return tr("web_minutes", count=round(minutes))
    if minutes < 2880:
        return tr("web_hours", count=fmt_num(round(minutes / 60, 1)))
    return tr("web_days", count=round(minutes / 1440))


def distance(place: dict[str, Any]) -> str:
    """"12 km · 3 h"; "" when no path leads there from here."""
    km, minutes = place.get("distance_km"), place.get("minutes")
    return " · ".join(filter(None, (f"{fmt_num(km)} km" if km else "", duration(minutes) if minutes else "")))


class _WayButton(QPushButton):
    """A place and how far it is. A long name is cut, not the column: the time stays in sight."""

    def __init__(self, name: str, far: str) -> None:
        super().__init__()
        self._name, self._far = name, f"   {far}" if far else ""
        self.setAccessibleName(name + self._far)
        self._fit()

    def minimumSizeHint(self) -> QSize:
        return QSize(80, super().minimumSizeHint().height())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        room = self.width() - 28 - self.fontMetrics().horizontalAdvance(self._far)
        name = self.fontMetrics().elidedText(self._name, Qt.TextElideMode.ElideRight, max(room, 40))
        self.setText((name + self._far).replace("&", "&&"))


class PlacePanel(QFrame):
    travel_requested = Signal(str, str)  # id and name of the place

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        look(self, "card")
        self._data: dict[str, Any] = {"here": "", "places": [], "links": []}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 14)
        layout.setSpacing(8)
        head = QHBoxLayout()
        self._title = look(QLabel(tr("web_where")), "heading")
        self._open_btn = look(doc(QPushButton(tr("map_enlarge")), "tabletop.map"), "link")
        self._open_btn.clicked.connect(self.open_map)
        head.addWidget(self._title, 1)
        head.addWidget(self._open_btn)
        layout.addLayout(head)
        self._map = doc(StoryMap(), "tabletop.map")
        self._map.place_clicked.connect(self._on_place)
        layout.addWidget(self._map)
        self._go_label = look(QLabel(tr("web_go_to")), "muted")
        layout.addWidget(self._go_label)
        self._ways = QVBoxLayout()
        self._ways.setSpacing(6)
        layout.addLayout(self._ways)

    def retranslate_ui(self) -> None:
        self._title.setText(tr("web_where"))
        self._open_btn.setText(tr("map_enlarge"))
        self._go_label.setText(tr("web_go_to"))
        self.show_map(self._data)

    def show_map(self, data: dict[str, Any]) -> None:
        """Nothing to show in a world without places."""
        self._data = data
        self._map.show_map(data)
        self.setVisible(any(p["state"] == "here" for p in data["places"]))
        while self._ways.count():
            item = self._ways.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        ways = sorted((p for p in data["places"] if p["distance_km"] is not None), key=lambda p: p["distance_km"])
        for place in ways[:_SHOWN_WAYS]:
            far = distance(place)
            button = doc(_WayButton(place["name"], far), "tabletop.travel")
            button.setToolTip(f"<b>{escape(place['name'])}</b><br>{button.toolTip()}")
            look(button, "way")
            button.clicked.connect(lambda _=False, p=place: self.travel_requested.emit(p["id"], p["name"]))
            self._ways.addWidget(button)
        if not ways:
            none = look(QLabel(tr("web_no_way")), "muted")
            none.setWordWrap(True)
            self._ways.addWidget(none)

    def _on_place(self, place_id: str) -> None:
        place = next((p for p in self._data["places"] if p["id"] == place_id), None)
        if place and place["state"] != "here":
            self.travel_requested.emit(place["id"], place["name"])

    def open_map(self) -> None:
        dialog = MapDialog(self._data, self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.chosen():
            self._on_place(dialog.chosen()["id"])


class MapDialog(QDialog):
    """All the places the player knows. Accepted when they choose to go to one."""

    def __init__(self, data: dict[str, Any], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("tab_map"))
        self.resize(1040, 640)
        self._data = data
        self._place: dict[str, Any] | None = None
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(14)
        self.map = doc(StoryMap(whole=True), "tabletop.map")
        self.map.show_map(data)
        self.map.place_clicked.connect(self.choose)
        layout.addWidget(self.map, 1)

        card = look(QFrame(), "card")
        card.setFixedWidth(280)
        side = QVBoxLayout(card)
        side.setContentsMargins(16, 14, 16, 16)
        side.setSpacing(10)
        self._name = look(QLabel(), "name")
        self._state = look(QLabel(), "muted")
        for label in (self._name, self._state):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            side.addWidget(label)
        self._list = doc(QListWidget(), "tabletop.map")  # the same places, for the keyboard
        for place in sorted(self.map.shown_places(), key=lambda p: p["name"].lower()):
            item = QListWidgetItem(place["name"])
            item.setData(Qt.ItemDataRole.UserRole, place["id"])
            self._list.addItem(item)
        self._list.currentItemChanged.connect(lambda item, _old: self.choose(item.data(Qt.ItemDataRole.UserRole)))
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        side.addWidget(self._list, 1)
        self.go_btn = look(doc(QPushButton(tr("map_go")), "tabletop.travel"), "primary")
        self.go_btn.clicked.connect(self.accept)
        close = QPushButton(tr("close"))
        close.clicked.connect(self.reject)
        side.addWidget(self.go_btn)
        side.addWidget(close)
        layout.addWidget(card)
        self.choose(data["here"])

    def chosen(self) -> dict[str, Any] | None:
        return self._place

    def choose(self, place_id: str) -> None:
        self._place = next((p for p in self._data["places"] if p["id"] == place_id), None)
        self.map.choose(place_id)
        for i in range(self._list.count()):
            if self._list.item(i).data(Qt.ItemDataRole.UserRole) == place_id and self._list.currentRow() != i:
                self._list.setCurrentRow(i)
        self.go_btn.setVisible(bool(self._place) and self._place["state"] != "here")
        if self._place is None:
            return
        place = self._place
        self._name.setText(place["name"])
        way = "" if place["state"] == "here" else distance(place)
        self._state.setText(" · ".join(filter(None, (place["area"], tr(f"map_{place['state']}"), way))))
