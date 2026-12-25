"""ui/mod_creator_dialog.py — describe a mod, read what the AI wrote, install it (DOC §12).

The work is done by the `mod_creator` service. Nothing generated runs before the user
clicks "Install".
"""

from __future__ import annotations

import html
import threading
from typing import Any, Callable

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.localization import tr

_MAX_ERROR = 800


class _Task(QObject):
    """One call in the background. A daemon thread: closing the app never waits for the AI."""

    done = Signal(object, str)  # result, error

    def start(self, work: Callable[[], Any]) -> None:
        def run() -> None:
            try:
                result, error = work(), ""
            except Exception as err:
                result, error = None, str(err) or type(err).__name__
            try:
                self.done.emit(result, error)
            except RuntimeError:
                pass  # the application is closing

        threading.Thread(target=run, name="mod-creator", daemon=True).start()


class ModCreatorDialog(QDialog):
    """`installed_id` is the id of the last mod installed from here (None: nothing installed).
    ``change``: (id, name) of an installed mod of which the AI writes another version."""

    def __init__(
        self, creator: Any, parent: QWidget | None = None, turn_running: Callable[[], bool] = lambda: False,
        change: tuple[str, str] | None = None,
    ) -> None:
        super().__init__(parent)
        self._change = change[0] if change else ""
        kind = "mod_change" if change else "mod_creator"
        self._creator = creator
        self._turn_running = turn_running
        self._task: _Task | None = None
        self._result: Any = None
        self._problem = ""  # why the prepared mod was refused
        self._installing = False
        self.installed_id: str | None = None

        self.setWindowTitle(tr(f"{kind}_title", name=change[1] if change else ""))
        self.resize(720, 560)
        layout = QVBoxLayout(self)
        intro = QLabel(tr(f"{kind}_intro"))
        intro.setWordWrap(True)
        layout.addWidget(intro)

        self._prompt = QPlainTextEdit()
        self._prompt.setPlaceholderText(tr(f"{kind}_placeholder"))
        self._prompt.setFixedHeight(110)
        self._prompt.setTabChangesFocus(True)
        self._prompt.textChanged.connect(self._refresh)
        layout.addWidget(self._prompt)

        self._generate_btn = QPushButton(tr(f"{kind}_generate"))
        self._generate_btn.clicked.connect(self._generate)
        layout.addWidget(self._generate_btn)

        self._summary = QLabel()
        self._summary.setTextFormat(Qt.RichText)
        self._summary.setWordWrap(True)
        layout.addWidget(self._summary)
        self._status = QLabel()
        self._status.setTextFormat(Qt.PlainText)
        self._status.setWordWrap(True)
        self._status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self._status)

        self._show_files = QPushButton(tr("mod_creator_files"))
        self._show_files.setCheckable(True)
        self._show_files.toggled.connect(self._refresh)
        layout.addWidget(self._show_files)
        self._files = QPlainTextEdit()
        self._files.setReadOnly(True)
        self._files.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        layout.addWidget(self._files, 1)
        layout.addStretch()

        buttons = QHBoxLayout()
        buttons.addStretch()
        self._install_btn = QPushButton(tr("mod_creator_install"))
        self._install_btn.clicked.connect(self._install)
        buttons.addWidget(self._install_btn)
        self._fix_btn = QPushButton(tr("mod_creator_fix"))
        self._fix_btn.clicked.connect(self._fix)
        buttons.addWidget(self._fix_btn)
        self._close_btn = QPushButton(tr("close"))
        self._close_btn.clicked.connect(self.reject)
        buttons.addWidget(self._close_btn)
        layout.addLayout(buttons)
        from .help_bridge import mark
        mark(self._prompt, "make.prompt")
        mark(self._generate_btn, "make.go")
        self._refresh()

    def _refresh(self) -> None:
        busy, result = self._task is not None, self._result
        self._prompt.setReadOnly(busy)
        self._generate_btn.setEnabled(not busy and bool(self._prompt.toPlainText().strip()))
        self._install_btn.setVisible(result is not None and result.validation_passed)
        self._install_btn.setEnabled(not busy)
        self._fix_btn.setVisible(result is not None and bool(self._problem))
        self._fix_btn.setEnabled(not busy)
        self._close_btn.setEnabled(not self._installing)
        self._summary.setVisible(result is not None)
        self._show_files.setVisible(result is not None)
        self._files.setVisible(result is not None and self._show_files.isChecked())

    def _run(self, work: Callable[[], Any], then: Callable[[Any, str], None], message: str) -> None:
        self._status.setText(message)
        self._task = _Task()
        self._task.done.connect(then)
        self._task.start(work)
        self._refresh()

    def _failed(self, error: str) -> None:
        if len(error) > _MAX_ERROR:
            error = error[:_MAX_ERROR] + "…"
        self._status.setText(tr("mod_creator_error", reason=error))

    # -- 1. generate: files are written aside, checked without running them --

    def _generate(self) -> None:
        prompt = self._prompt.toPlainText().strip()
        if not prompt or self._task is not None:
            return
        self._result, self._problem = None, ""
        changed = self._change
        self._run(lambda: self._creator.change_mod(changed, prompt) if changed else self._creator.generate_mod(prompt),
                  self._generated, tr("mod_creator_working"))

    def _fix(self) -> None:
        """The AI corrects the mod it wrote; its files wait for a new click on "install"."""
        if self._result is None or self._task is not None:
            return
        staged, problem = self._result.staged_dir, self._problem
        self._run(lambda: self._creator.fix_mod(staged, problem), self._fixed, tr("mod_creator_working"))

    def _fixed(self, result: Any, error: str) -> None:
        if result is None:  # the mod is still there, with its problem: one can try again
            self._task = None
            self._failed(error)
            self._refresh()
        else:
            self._generated(result, error)

    def _generated(self, result: Any, error: str) -> None:
        self._task = None
        self._result = result
        if result is None:
            self._failed(error)
        else:
            manifest = result.manifest
            kind = tr("mod_creator_has_code" if result.has_code else "mod_creator_no_code")
            self._summary.setText(
                f"<b>{html.escape(manifest.name or result.mod_id)}</b> "
                f"({html.escape(result.mod_id)} {html.escape(manifest.version)})<br>"
                f"{html.escape(manifest.description or '')}<br><i>{html.escape(kind)}</i>"
            )
            self._files.setPlainText("\n".join(f"=== {p} ===\n{d}" for p, d in result.file_diffs.items()))
            self._problem = "" if result.validation_passed else (result.error_report or "?")
            if result.validation_passed:
                self._status.setText(tr("mod_creator_ready"))
            else:
                self._status.setText(tr("mod_creator_invalid") + "\n\n" + (result.error_report or "")[:_MAX_ERROR])
        self._refresh()

    # -- 2. install, after the user's click: the mod's tests run, then it starts --

    def _install(self) -> None:
        if self._result is None or self._task is not None:
            return
        if self._turn_running():
            self._status.setText(tr("mod_creator_turn_running"))
            return
        staged, mod_id = self._result.staged_dir, self._result.mod_id
        self._installing = True
        self._run(
            lambda: self._creator.apply_generated_mod(staged, expected_mod_id=mod_id),
            self._installed,
            tr("mod_creator_installing"),
        )

    def _installed(self, result: Any, error: str) -> None:
        self._task, self._installing = None, False
        if result is None:
            self._problem = error
            self._failed(error)
        else:
            manifest = self._result.manifest
            self.installed_id, self._result = self._result.mod_id, None
            outcome, reason = self._creator.start_applied_mod(self.installed_id)
            name = manifest.name or self.installed_id
            if outcome == "failed":
                self._status.setText(tr("mods_enable_failed", mod_id=self.installed_id, reason=reason))
            else:
                self._status.setText(tr(f"mod_creator_installed_{outcome}", name=name))
            self._prompt.clear()
        self._refresh()

    def reject(self) -> None:
        """Closing during an installation would hide its result: wait for it."""
        if not self._installing:
            super().reject()
