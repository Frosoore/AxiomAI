"""
ui/widgets/universe_card.py

One world of the library: its name, its last games and a single large button. What is used
less often (edit, export, delete) is in the menu of the card.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QVBoxLayout,
)

from core.localization import tr

from ..help_bridge import doc
from ..theme import look, save_summary


class UniverseCard(QFrame):
    """A card in the Hub library grid representing one universe.

    Signals:
        play_requested(str):   "New game" was clicked.
        saves_requested(str):  The list of the games of this world is asked for.
        resume_requested(str, dict): "Continue" was clicked on a game.
        export_requested(str), edit_requested(str), delete_requested(str): from the menu.
    """

    play_requested = Signal(str)
    saves_requested = Signal(str)
    resume_requested = Signal(str, dict)
    export_requested = Signal(str)
    edit_requested = Signal(str)
    delete_requested = Signal(str)

    _SHOWN_SAVES = 2
    _SHOWN_TEXT = 220

    def __init__(
        self,
        db_path: str,
        universe_name: str,
        last_updated: str,
        difficulty: str,
        description: str = "",
        saves: list[dict] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._db_path = db_path
        self._universe_name = universe_name
        self._last_updated = last_updated
        self._difficulty = difficulty
        self._description = description
        self._saves = list(saves or [])
        self._resume_btns: list[QPushButton] = []
        self._setup_ui()

    def _setup_ui(self) -> None:
        """Build the card layout."""
        look(self, "card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 18)
        layout.setSpacing(10)

        head = QHBoxLayout()
        self._title_label = look(QLabel(self._universe_name), "name")
        self._title_label.setTextFormat(Qt.TextFormat.PlainText)
        self._title_label.setWordWrap(True)
        head.addWidget(self._title_label, 1)
        self._menu_btn = look(doc(QPushButton("•••"), "hub.card_menu"), "quiet")
        self._menu_btn.setAccessibleName(tr("web_more"))
        menu = QMenu(self._menu_btn)
        self._edit_action = menu.addAction(tr("web_edit_world"))
        self._export_action = menu.addAction(tr("web_share_world"))
        menu.addSeparator()
        self._delete_action = menu.addAction(tr("web_delete_world"))
        self._menu_btn.clicked.connect(
            lambda: menu.exec(self._menu_btn.mapToGlobal(self._menu_btn.rect().bottomLeft())))
        head.addWidget(self._menu_btn, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(head)

        if self._description:
            text = self._description
            if len(text) > self._SHOWN_TEXT:
                text = text[:self._SHOWN_TEXT].rsplit(" ", 1)[0] + "…"
            self._desc_label = look(QLabel(text), "muted")
            self._desc_label.setTextFormat(Qt.TextFormat.PlainText)
            self._desc_label.setWordWrap(True)
            self._desc_label.setToolTip(self._description)
            layout.addWidget(self._desc_label)
        layout.addStretch()

        for i, save in enumerate(self._saves[:self._SHOWN_SAVES]):
            layout.addWidget(self._save_row(save, first=i == 0))
        self._saves_btn = look(doc(QPushButton(self._saves_text()), "hub.card_saves"), "link")
        self._saves_btn.setVisible(bool(self._saves))
        layout.addWidget(self._saves_btn, 0, Qt.AlignmentFlag.AlignLeft)

        self._play_btn = doc(QPushButton(tr("web_new_game")), "hub.card_play")
        if not self._saves:
            look(self._play_btn, "primary")
        layout.addWidget(self._play_btn)

        self._saves_btn.clicked.connect(lambda: self.saves_requested.emit(self._db_path))
        self._play_btn.clicked.connect(lambda: self.play_requested.emit(self._db_path))
        self._export_action.triggered.connect(lambda: self.export_requested.emit(self._db_path))
        self._edit_action.triggered.connect(lambda: self.edit_requested.emit(self._db_path))
        self._delete_action.triggered.connect(lambda: self.delete_requested.emit(self._db_path))

    def _save_row(self, save: dict, *, first: bool) -> QFrame:
        row = look(QFrame(), "row")
        line = QHBoxLayout(row)
        line.setContentsMargins(12, 8, 8, 8)
        texts = QVBoxLayout()
        texts.setSpacing(0)
        name = QLabel(save.get("player_name", ""))
        name.setTextFormat(Qt.TextFormat.PlainText)
        texts.addWidget(name)
        summary = look(QLabel(save_summary(save)), "muted")
        summary.setWordWrap(True)
        texts.addWidget(summary)
        line.addLayout(texts, 1)
        button = doc(QPushButton(tr("web_continue_game")), "hub.resume")
        if first:
            look(button, "primary")
        button.clicked.connect(lambda: self.resume_requested.emit(self._db_path, save))
        self._resume_btns.append(button)
        line.addWidget(button)
        return row

    def _saves_text(self) -> str:
        if len(self._saves) > self._SHOWN_SAVES:
            return tr("web_all_saves", count=len(self._saves))
        return tr("web_manage_saves")

    def retranslate_ui(self):
        """Dynamic text update for card elements."""
        self._edit_action.setText(tr("web_edit_world"))
        self._export_action.setText(tr("web_share_world"))
        self._delete_action.setText(tr("web_delete_world"))
        self._play_btn.setText(tr("web_new_game"))
        self._saves_btn.setText(self._saves_text())
        for button in self._resume_btns:
            button.setText(tr("web_continue_game"))
