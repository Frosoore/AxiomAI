"""ui/mod_extensions.py

The panels and buttons mods contribute to the game screen (slots
``axiom.ui.web:side_panel`` and ``axiom.ui.web:action_button``), as the web page
shows them: plain text only, a mod never brings HTML or widgets of its own here.
"""

from __future__ import annotations

from types import SimpleNamespace

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from axiom.logger import logger
from core.localization import tr


def _web_slots():
    """The web mod's reading of its own slots (ordering, faulty mods), on the live registry."""
    from axiom.kernel.registry import get_active_registry

    registry = get_active_registry()
    if registry is None:
        return None
    try:
        from mods.axiom.ui.web.main import WebUIService
    except ImportError:
        return None
    return WebUIService(registry)


def game_view(db_path: str, save_id: str, turn_id: int) -> SimpleNamespace:
    """What ``render(session)`` and ``on_click(session)`` receive: the game being played."""
    # ``take_turn`` is how ``ctx.store`` tells a session from a turn in progress.
    return SimpleNamespace(db_path=db_path, save_id=save_id, turn_id=turn_id, take_turn=lambda *a, **k: None)


class ModExtensionsBox(QScrollArea):
    """Panels then buttons; hidden while no mod brings any."""

    #: A button was pressed: what to tell the player (the game may have changed).
    action_done = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._game = None
        self._busy = lambda: False
        self.hide()

    def refresh(self, db_path: str = "", save_id: str = "", turn_id: int = 0, busy=None) -> None:
        self._game = (db_path, save_id, turn_id) if db_path and save_id else None
        if busy is not None:
            self._busy = busy
        web = _web_slots() if self._game else None
        panels = web.render_side_panels(game_view(*self._game)) if web else []
        buttons = web.get_action_buttons() if web else []

        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(2, 2, 2, 2)
        for panel in panels:
            title = QLabel(panel["title"])
            title.setTextFormat(Qt.PlainText)
            title.setWordWrap(True)
            title.setStyleSheet("font-weight: bold; color: #89b4fa;")
            text = QLabel(panel["text"])
            text.setTextFormat(Qt.PlainText)
            text.setWordWrap(True)
            layout.addWidget(title)
            layout.addWidget(text)
        for button in buttons:
            widget = QPushButton(button["label"].replace("&", "&&"))
            widget.clicked.connect(lambda _=False, action=button["id"]: self.run(action))
            layout.addWidget(widget)
        layout.addStretch()
        self.setWidget(content)  # deletes the previous one
        self.setVisible(bool(panels or buttons))

    def run(self, action_id: str) -> None:
        web = _web_slots()
        if web is None or self._game is None:
            return
        if self._busy():  # the mod would write in the middle of a turn
            self.action_done.emit(tr("working"))
            return
        try:
            message = web.run_action(action_id, game_view(*self._game))
        except Exception as exc:  # the mod is already disabled and named in the log
            logger.warning("Mod button '%s' failed: %s", action_id, exc)
            message = tr("mod_action_failed")
        self.action_done.emit(message)
