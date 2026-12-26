"""mods/axiom.help_system/ui/guide.py

The tutorials on the desktop: the list, then a small card that stays beside the real application,
leads to the right screen and draws a frame around the button in question.

The window must offer ``screen_now() -> str`` and ``show_screen(name) -> bool``.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication, QDialog, QFrame, QHBoxLayout, QLabel, QMessageBox, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from axiom.config import load_config
from core.localization import tr
from . import help_system
from mods.axiom.help_system.tutorials import TUTORIALS, done, fill, mark_done

_LOOK = """
QFrame#guide { background: #1e1e2e; border: 1px solid #89b4fa; border-radius: 12px; }
QFrame#guide QLabel { background: transparent; border: none; }
"""


def _look(widget: Any, name: str) -> Any:
    widget.setProperty("look", name)
    return widget


class TutorialsDialog(QDialog):
    """What does the player want to learn? ``chosen`` is the tutorial picked."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.chosen = ""
        self.setWindowTitle(tr("tuto_title"))
        self.setMinimumSize(620, 560)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(10)
        intro = _look(QLabel(tr("tuto_intro")), "muted")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        page = QWidget()
        rows = QVBoxLayout(page)
        rows.setContentsMargins(0, 0, 8, 0)
        rows.setSpacing(8)
        seen = done(load_config())
        self.buttons: dict[str, QPushButton] = {}
        for name, steps in TUTORIALS.items():
            mark = "✓ " if name in seen else ""
            button = _look(QPushButton(
                f"{mark}{tr(f'tuto_{name}_t')}   ·   {tr('tuto_steps', count=len(steps))}\n{tr(f'tuto_{name}_d')}".replace("&", "&&")), "choice")
            button.clicked.connect(lambda _=False, name=name: self._choose(name))
            rows.addWidget(button)
            self.buttons[name] = button
        rows.addStretch()
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setWidget(page)
        layout.addWidget(area, 1)
        close = QPushButton(tr("close"))
        close.clicked.connect(self.reject)
        layout.addWidget(close, 0, Qt.AlignmentFlag.AlignRight)

    def _choose(self, name: str) -> None:
        self.chosen = name
        self.accept()


class _Ring(QWidget):
    """A frame around a button; clicks go through it."""

    def __init__(self) -> None:
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor("#f9e2af"), 3))
        painter.drawRoundedRect(self.rect().adjusted(2, 2, -2, -2), 8, 8)


class GuideCard(QFrame):
    """One step at a time, in a corner of whatever window is in front."""

    def __init__(self, window: Any, tutorial: str) -> None:
        super().__init__(window)
        self._window, self._tutorial, self._index = window, tutorial, 0
        self.setObjectName("guide")
        self.setStyleSheet(_LOOK)
        self.setFixedWidth(400)
        self._ring = _Ring()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 14)
        layout.setSpacing(8)
        head = QHBoxLayout()
        self._where = _look(QLabel(), "muted")
        self._where.setWordWrap(True)
        head.addWidget(self._where, 1)
        close = _look(QPushButton("×"), "link")
        close.setAccessibleName(tr("close"))
        close.clicked.connect(self.finish)
        head.addWidget(close)
        layout.addLayout(head)
        self._title = _look(QLabel(), "heading")
        self._title.setWordWrap(True)
        layout.addWidget(self._title)
        self._text = QLabel()
        self._text.setTextFormat(Qt.TextFormat.PlainText)
        self._text.setWordWrap(True)
        layout.addWidget(self._text)
        self._show_btn = _look(QPushButton(tr("tuto_show")), "primary")
        self._show_btn.clicked.connect(self._show_me)
        layout.addWidget(self._show_btn)
        row = QHBoxLayout()
        self._list_btn = _look(QPushButton(tr("tuto_list")), "link")
        self._list_btn.clicked.connect(self._back_to_list)
        row.addWidget(self._list_btn)
        row.addStretch()
        self._back_btn = QPushButton(tr("tour_back"))
        self._back_btn.clicked.connect(lambda: self._go(-1))
        row.addWidget(self._back_btn)
        self._next_btn = QPushButton()
        self._next_btn.clicked.connect(lambda: self._go(1))
        row.addWidget(self._next_btn)
        layout.addLayout(row)
        self._timer = QTimer(self)  # the windows open, close and move under the card
        self._timer.setInterval(150)
        self._timer.timeout.connect(self.follow)
        self._tell()
        self._timer.start()
        self.follow()

    @property
    def step(self) -> tuple[str, str, str]:
        return TUTORIALS[self._tutorial][self._index]

    def _tell(self) -> None:
        name = self.step[0]
        steps = TUTORIALS[self._tutorial]
        self._where.setText(
            f"{tr(f'tuto_{self._tutorial}_t')} · {tr('tour_step_fmt', current=self._index + 1, total=len(steps))}")
        self._title.setText(tr(f"tuto_{self._tutorial}_{name}_t"))
        self._text.setText(fill(tr(f"tuto_{self._tutorial}_{name}"), tr))
        self._back_btn.setEnabled(self._index > 0)
        self._next_btn.setText(tr("tour_finish" if self._index == len(steps) - 1 else "tour_next"))
        self._fit()

    def _fit(self) -> None:
        height = self.layout().heightForWidth(self.width())
        if height != self.height():
            self.setFixedHeight(height)

    def _go(self, way: int) -> None:
        self._index += way
        if self._index == len(TUTORIALS[self._tutorial]):
            mark_done(self._tutorial)
            self._index -= 1
            self._back_to_list()
            return
        self._tell()
        self.follow()

    def _show_me(self) -> None:
        # Opening a window waits for it to close: after this click, not during it.
        QTimer.singleShot(0, self._window, lambda screen=self.step[1]: self._lead(screen))

    def _lead(self, screen: str) -> None:
        if not self._window.show_screen(screen) and screen == "tabletop":
            self._text.setText(tr("tuto_none"))
            self._fit()

    def _back_to_list(self) -> None:
        window = self._window
        self.finish()
        QTimer.singleShot(0, window, lambda: open_tutorials(window))

    def finish(self) -> None:
        self._timer.stop()
        for widget in (self._ring, self):
            widget.hide()
            widget.setParent(None)
            widget.deleteLater()
        if _card.get("card") is self:
            _card.clear()

    # -- following the application ----------------------------------------

    def _host(self) -> QWidget:
        front = QApplication.activeModalWidget()
        if front is None or isinstance(front, QMessageBox) or front.width() < 500 or front is self._window:
            return self._window
        return front

    def follow(self) -> None:
        """Move to the window in front, surround the button of the step, keep out of its way."""
        host = self._host()
        if self.parentWidget() is not host:
            self.setParent(host)
            self._ring.setParent(host)
            if isinstance(host, QDialog):  # it may be destroyed as soon as it closes
                host.finished.connect(self._leave, Qt.ConnectionType.UniqueConnection)
            self.show()
        elif self._ring.parentWidget() is not host:
            self._ring.setParent(host)
        _name, screen, ref = self.step
        there = self._window.screen_now() == screen
        if self._show_btn.isHidden() != there:
            self._show_btn.setHidden(there)
        self._fit()  # the font may have changed with the window
        target = help_system.find_on_screen(ref, host) if there and ref else None
        self._ring.setVisible(target is not None)
        if target is not None:
            self._ring.setGeometry(target.adjusted(-6, -6, 6, 6))
            self._ring.raise_()
        self.move(self._corner(host, target))
        self.raise_()

    def _leave(self, _result: int = 0) -> None:
        self.setParent(self._window)
        self._ring.setParent(self._window)
        self._ring.hide()
        self.show()

    def _corner(self, host: QWidget, target: QRect | None) -> QPoint:
        """Bottom left (the buttons that confirm are on the right), or the first corner where
        the card does not hide the button."""
        right, down = host.width() - self.width() - 18, host.height() - self.height() - 40
        corners = [QPoint(18, down), QPoint(right, 60), QPoint(18, 60), QPoint(right, down)]
        free = (c for c in corners if target is None or not QRect(c, self.size()).intersects(target.adjusted(-12, -12, 12, 12)))
        return next(free, corners[0])


_card: dict[str, GuideCard] = {}


def open_tutorials(window: Any) -> None:
    """The list, then the tutorial chosen."""
    if not help_system.is_help_system_enabled():
        return
    if _card:
        _card["card"].finish()
    dialog = TutorialsDialog(window)
    if dialog.exec() and dialog.chosen:
        start(window, dialog.chosen)


def start(window: Any, tutorial: str) -> GuideCard:
    if _card:
        _card["card"].finish()
    _card["card"] = GuideCard(window, tutorial)
    _card["card"].show()
    return _card["card"]
