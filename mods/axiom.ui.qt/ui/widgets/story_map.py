"""ui/widgets/story_map.py

The map the player knows, drawn as places joined by paths. The positions written by the author
are a guide only: many places of a world share the same point, so they are moved apart.
"""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import QToolTip, QWidget

_HERE, _SEEN, _HEARD = QColor("#89b4fa"), QColor("#a6adc8"), QColor("#6c7086")
_PATH, _TEXT, _BACK = QColor("#585b70"), QColor("#cdd6f4"), QColor("#11111b")


def around(places: list[dict], here: str) -> dict[str, QPointF]:
    """``here`` in the middle, its neighbours around it, each near its true direction."""
    centre = next((p for p in places if p["id"] == here), None)
    others = [p for p in places if p["id"] != here]
    if centre is None:
        return {}
    step = 2 * math.pi / max(1, len(others))
    angles = [
        (math.atan2(p["y"] - centre["y"], p["x"] - centre["x"]) if (p["x"], p["y"]) != (centre["x"], centre["y"])
         else i * step, p["id"]) for i, p in enumerate(others)]
    angles.sort()
    turned = [a for a, _ in angles]
    least = min(math.radians(70), step)
    for _ in range(60):  # near names would hide one another
        for i in range(len(turned) if len(turned) > 1 else 0):
            j = (i + 1) % len(turned)
            lack = least - (turned[j] - turned[i] + (2 * math.pi if j == 0 else 0))
            if lack > 0:
                turned[i] -= lack / 2
                turned[j] += lack / 2
    found = {here: QPointF(0, 0)}
    found.update({place_id: QPointF(math.cos(a), math.sin(a)) for a, (_, place_id) in zip(turned, angles, strict=True)})
    return found


def spread(places: list[dict], width: float, height: float, gap: float = 1.0) -> dict[str, QPointF]:
    """Every place where the author put it, then moved until none hides another."""
    if not places:
        return {}
    xs, ys = [p["x"] for p in places], [p["y"] for p in places]
    wide, high = (max(xs) - min(xs)) or 1.0, (max(ys) - min(ys)) or 1.0
    points = []
    for i, p in enumerate(places):  # a different nudge for each: two places may share one point
        nudge = QPointF(math.cos(2.4 * i), math.sin(2.4 * i))
        points.append(QPointF((p["x"] - min(xs)) / wide * width, (p["y"] - min(ys)) / high * height) + nudge)
    room_x, room_y = min(150.0, 0.95 * width / math.sqrt(len(places))) * gap, min(74.0, 0.8 * height / math.sqrt(len(places))) * gap
    for _ in range(200):
        moved = False
        for i in range(len(points)):
            for j in range(i + 1, len(points)):
                apart = points[j] - points[i]
                dx, dy = apart.x() / room_x, apart.y() / room_y
                far = math.hypot(dx, dy)
                if far >= 1:
                    continue
                push = (1 - far) / 2 / (far or 1)
                shift = QPointF((dx or 0.01) * push * room_x, (dy or 0.01) * push * room_y)
                points[i] -= shift
                points[j] += shift
                moved = True
        points = [QPointF(min(max(p.x(), 0.0), width), min(max(p.y(), 0.0), height)) for p in points]
        if not moved:
            break
    return {p["id"]: point for p, point in zip(places, points, strict=True)}


class StoryMap(QWidget):
    """``whole=False``: the place and its neighbours. ``whole=True``: all the player knows."""

    place_clicked = Signal(str)

    def __init__(self, parent: QWidget | None = None, *, whole: bool = False) -> None:
        super().__init__(parent)
        self._whole = whole
        self._data: dict[str, Any] = {"here": "", "places": [], "links": []}
        self._points: dict[str, QPointF] = {}
        self._chosen = ""
        self.setMouseTracking(True)
        self.setMinimumHeight(420 if whole else 150)

    def show_map(self, data: dict[str, Any]) -> None:
        self._data = data
        self._arrange()

    def choose(self, place_id: str) -> None:
        self._chosen = place_id
        self.update()

    def shown_places(self) -> list[dict]:
        if self._whole:
            return self._data["places"]
        return [p for p in self._data["places"] if p["state"] == "here" or p["distance_km"] is not None]

    def _arrange(self) -> None:
        places = self.shown_places()
        width, height = max(80.0, self.width() - 130.0), max(50.0, self.height() - 60.0)
        if self._whole:
            many = math.sqrt(len(places) or 1)  # a few places stay together in the middle
            used, high = min(width, 230 * many), min(height, 130 * many)
            corner = QPointF(65 + (width - used) / 2, 24 + (height - high) / 2)
            self._points = {k: v + corner for k, v in spread(places, used, high).items()}
        else:
            middle = QPointF(self.width() / 2, self.height() / 2 - 6)
            self._points = {k: middle + QPointF(v.x() * width / 2, v.y() * height / 2)
                            for k, v in around(places, self._data["here"]).items()}
        self.update()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._arrange()

    def place_at(self, point: QPointF) -> dict | None:
        near = [(math.hypot(p.x() - point.x(), p.y() - point.y()), k) for k, p in self._points.items()]
        found = min(near, default=(99.0, ""))
        return next((p for p in self._data["places"] if p["id"] == found[1]), None) if found[0] <= 20 else None

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        place = self.place_at(event.position())
        self.setCursor(Qt.CursorShape.PointingHandCursor if place else Qt.CursorShape.ArrowCursor)
        if place:
            QToolTip.showText(event.globalPosition().toPoint(), place["name"], self)
        else:
            QToolTip.hideText()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        place = self.place_at(event.position())
        if place and event.button() == Qt.MouseButton.LeftButton:
            self.place_clicked.emit(place["id"])

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_BACK)
        painter.drawRoundedRect(QRectF(self.rect()), 8, 8)
        places = {p["id"]: p for p in self.shown_places()}
        for link in self._data["links"]:
            a, b = self._points.get(link["from"]), self._points.get(link["to"])
            if a is None or b is None or (not self._whole and self._data["here"] not in (link["from"], link["to"])):
                continue
            dashed = "heard" in (places[link["from"]]["state"], places[link["to"]]["state"])
            painter.setPen(QPen(_PATH, 2, Qt.PenStyle.DashLine if dashed else Qt.PenStyle.SolidLine))
            painter.drawLine(a, b)
        font = painter.font()
        font.setPointSizeF(max(8.0, self.font().pointSizeF() - (1 if self._whole else 2)))
        painter.setFont(font)
        metrics = QFontMetricsF(font)
        for place_id, place in places.items():
            point = self._points[place_id]
            here, heard = place["state"] == "here", place["state"] == "heard"
            size = 9 if here else 6
            colour = _HERE if here else _HEARD if heard else _SEEN
            if here or place_id == self._chosen:
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(QColor("#f9e2af") if place_id == self._chosen else _HERE, 1.5))
                painter.drawEllipse(point, size + 5, size + 5)
            painter.setPen(QPen(colour, 2))
            painter.setBrush(_BACK if heard else colour)
            painter.drawEllipse(point, size, size)
            if here and not self._whole:
                continue  # its name is at the top of the story
            name = metrics.elidedText(place["name"], Qt.TextElideMode.ElideRight, 140 if self._whole else 110)
            wide = metrics.horizontalAdvance(name)
            left = min(max(point.x() - wide / 2, 4.0), self.width() - wide - 4.0)
            box = QRectF(left, point.y() + size + 6, wide, metrics.height())
            painter.fillRect(box.adjusted(-2, 0, 2, 0), QColor(17, 17, 27, 200))  # a path may cross the name
            painter.setPen(_TEXT if not heard else _SEEN)
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, name)
