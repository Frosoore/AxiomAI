"""
ui/mini_dico_panel.py

Mini-Dico (Lore Reference) side panel for the Tabletop screen.

Provides encyclopedic lore lookups that are completely siloed from the
main narrative context - no entity stats, no chat history are sent.

THREADING RULE: The LLM call and VectorMemory query are delegated
entirely to MiniDicoWorker.  No I/O on the main thread.
"""

from __future__ import annotations

from PySide6.QtCore import Slot
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from workers.mini_dico_worker import MiniDicoWorker
from core.localization import tr

from .theme import look


class MiniDicoPanel(QFrame):
    """Encyclopedic lore-lookup panel, siloed from the narrative context.

    The panel is always visible alongside the chat but shares zero context
    with it.  Each query spawns an independent MiniDicoWorker.
    """

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        look(self, "card")

        # Set via configure() when the tabletop session starts
        self._llm = None
        self._vector_memory = None
        self._db_path: str | None = None
        self._save_id: str = ""
        self._lore_book: list[dict] = []
        self._global_lore: str | None = None
        self._worker: MiniDicoWorker | None = None

        self._setup_ui()

    # ------------------------------------------------------------------
    # Setup
    # ------------------------------------------------------------------

    def _setup_ui(self) -> None:
        from .help_bridge import doc

        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        layout.setContentsMargins(14, 12, 14, 14)

        self._header = look(doc(QLabel(tr("web_ask_world")), "tabletop.mini_dico"), "heading")
        layout.addWidget(self._header)

        row = QHBoxLayout()
        self._question_input = doc(QLineEdit(), "tabletop.mini_dico")
        self._question_input.setPlaceholderText(tr("web_ask_world_ph"))
        self._ask_button = doc(QPushButton(tr("ask")), "tabletop.mini_dico")
        row.addWidget(self._question_input, 1)
        row.addWidget(self._ask_button)
        layout.addLayout(row)
        self._hint = look(QLabel(tr("dico_hint")), "muted")
        self._hint.setWordWrap(True)
        layout.addWidget(self._hint)

        self._answer_display = doc(QTextEdit(), "tabletop.mini_dico")
        self._answer_display.setReadOnly(True)
        self._answer_display.setAcceptRichText(False)
        self._answer_display.setMinimumHeight(140)
        self._answer_display.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._answer_display.textChanged.connect(
            lambda: self._answer_display.setVisible(bool(self._answer_display.toPlainText())))
        self._answer_display.hide()
        layout.addWidget(self._answer_display, 1)

        self._ask_button.clicked.connect(self._on_ask_clicked)
        self._question_input.returnPressed.connect(self._on_ask_clicked)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def retranslate_ui(self) -> None:
        """Refresh all UI text."""
        self._header.setText(tr("web_ask_world"))
        self._hint.setText(tr("dico_hint"))
        self._question_input.setPlaceholderText(tr("web_ask_world_ph"))
        self._ask_button.setText(tr("ask"))

    def configure(
        self,
        llm,
        vector_memory,
        save_id: str,
        lore_book: list[dict] | None = None,
        global_lore: str | None = None,
        temperature: float = 0.7,
        top_p: float = 1.0,
        db_path: str | None = None,
    ) -> None:
        """Provide backend references for use by the worker."""
        self._llm = llm
        self._vector_memory = vector_memory
        self._save_id = save_id
        self._lore_book = lore_book or []
        self._global_lore = global_lore
        self._temperature = temperature
        self._top_p = top_p
        self._db_path = db_path

    # ------------------------------------------------------------------
    # Slots
    # ------------------------------------------------------------------

    @Slot()
    def _on_ask_clicked(self) -> None:
        """Spawn MiniDicoWorker for the current question."""
        question = self._question_input.text().strip()
        if not question:
            return
        if self._llm is None or not self._save_id:
            self._answer_display.setPlainText(
                f"[{tr('no_sessions')}]"
            )
            return
        if self._worker and self._worker.isRunning():
            return 

        self._ask_button.setEnabled(False)
        self._answer_display.clear()

        self._worker = MiniDicoWorker(
            llm=self._llm,
            vector_memory=self._vector_memory,
            question=question,
            universe_save_id=self._save_id,
            lore_book=self._lore_book,
            global_lore=self._global_lore,
            temperature=self._temperature,
            top_p=self._top_p,
            db_path=self._db_path,
        )
        self._worker.token_received.connect(self._append_token)
        self._worker.response_complete.connect(self._on_response_complete)
        self._worker.error_occurred.connect(self._on_error)
        self._worker.start()

    @Slot(str)
    def _append_token(self, token: str) -> None:
        """Append a response token to the answer display."""
        cursor = self._answer_display.textCursor()
        cursor.movePosition(QTextCursor.End)
        cursor.insertText(token)
        self._answer_display.setTextCursor(cursor)
        self._answer_display.ensureCursorVisible()

    @Slot(str)
    def _on_response_complete(self, full_text: str) -> None:
        """Re-enable the Ask button when the response finishes."""
        self._ask_button.setEnabled(True)

    @Slot(str)
    def _on_error(self, message: str) -> None:
        """Show the error in the answer display and re-enable Ask."""
        self._answer_display.setPlainText(f"[{tr('error')}: {message}]")
        self._ask_button.setEnabled(True)
