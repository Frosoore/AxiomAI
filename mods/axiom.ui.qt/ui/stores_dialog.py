"""ui/stores_dialog.py — the mod stores: add one by its address, look at what it offers, install.

Reading and downloading are done by `axiom.kernel.stores`, in the background.
"""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from axiom.kernel import stores
from core.localization import tr

from .mod_creator_dialog import _Task
from .theme import look


def _words(text: str = "", kind: str = "") -> QLabel:
    """A label for texts written by others: shown as they are, never as HTML."""
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return look(label, kind) if kind else label


def _store_problem(address: str) -> tuple[Any, str]:
    """(store, "") or (None, what to tell the player)."""
    try:
        return stores.open_store(address), ""
    except stores.NoStoreError:
        return None, tr("stores_not_here")
    except stores.StoreError as err:
        return None, tr("stores_unreachable", reason=str(err))


class StoresDialog(QDialog):
    """`installed` holds the ids of the mods installed from here, the last one at the end."""

    def __init__(self, parent: QWidget | None = None, turn_running: Callable[[], bool] = lambda: False) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("stores_title"))
        self.resize(760, 620)
        self.installed: list[str] = []
        self._turn_running = turn_running
        self._task: _Task | None = None
        self._lines: list[dict[str, Any]] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)
        layout.addWidget(_words(tr("stores_intro")))
        adding = QHBoxLayout()
        self.address = QLineEdit()
        self.address.setPlaceholderText(tr("stores_address"))
        self.address.setAccessibleName(tr("stores_address"))
        self.address.returnPressed.connect(self.add)
        self.add_btn = QPushButton(tr("stores_add"))
        self.add_btn.setAutoDefault(False)
        self.add_btn.clicked.connect(self.add)
        adding.addWidget(self.address, 1)
        adding.addWidget(self.add_btn)
        layout.addLayout(adding)

        self._bar = QWidget()
        choosing = QHBoxLayout(self._bar)
        choosing.setContentsMargins(0, 0, 0, 0)
        self.which = QComboBox()
        self.which.setAccessibleName(tr("stores_title"))
        self.which.currentIndexChanged.connect(self.read)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("studio_search"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._show)
        self.remove_btn = look(QPushButton(tr("stores_remove")), "link")
        self.remove_btn.setAutoDefault(False)
        self.remove_btn.clicked.connect(self.remove)
        choosing.addWidget(self.which, 1)
        choosing.addWidget(self.search, 1)
        choosing.addWidget(self.remove_btn)
        layout.addWidget(self._bar)

        self.status = _words()
        layout.addWidget(self.status)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inside = QWidget()
        self._cards = QVBoxLayout(inside)
        self._cards.setContentsMargins(0, 0, 0, 0)
        self._cards.setSpacing(8)
        area.setWidget(inside)
        layout.addWidget(area, 1)
        layout.addWidget(_words(tr("stores_warning"), "muted"))
        close = QPushButton(tr("close"))
        close.setAutoDefault(False)
        close.clicked.connect(self.accept)
        bottom = QHBoxLayout()
        bottom.addStretch()
        bottom.addWidget(close)
        layout.addLayout(bottom)
        self._fill()

    # -- the stores --------------------------------------------------------

    def _fill(self, address: str = "") -> None:
        known = stores.added_stores()
        self.which.blockSignals(True)
        self.which.clear()
        for store in known:
            self.which.addItem(store["name"], store["address"])
            self.which.setItemData(self.which.count() - 1, store["address"], Qt.ItemDataRole.ToolTipRole)
        self.which.setCurrentIndex(max(0, self.which.findData(address)) if known else -1)
        self.which.blockSignals(False)
        self._bar.setVisible(bool(known))
        self.read()

    def read(self) -> None:
        address = self.which.currentData()
        self._lines = []
        self._show()
        if not address:
            self.status.setText(tr("stores_none"))
            return

        def work() -> tuple[list[dict[str, Any]], str, str]:
            store, problem = _store_problem(address)
            return (stores.offered(store), store.description, "") if store else ([], "", problem)

        self._run(work, self._read_done)

    def _read_done(self, result: Any, error: str) -> None:
        self._lines, about, problem = result or ([], "", error)
        self.status.setText(problem or ("" if self._lines else tr("stores_empty")) or about)
        self._show()

    def add(self) -> None:
        address = self.address.text().strip()
        if not address or not self.add_btn.isEnabled():
            return

        def work() -> tuple[str, str]:
            store, problem = _store_problem(address)
            if store:
                stores.add_store(address)
            return (store.address if store else "", problem)

        self._run(work, self._add_done)

    def _add_done(self, result: Any, error: str) -> None:
        address, problem = result or ("", error)
        if address:
            self.address.clear()
            self._fill(address)
        else:
            self.status.setText(problem)

    def remove(self) -> None:
        if QMessageBox.question(
            self, tr("stores_title"), tr("stores_remove_q", name=self.which.currentText())
        ) == QMessageBox.StandardButton.Yes:
            stores.remove_store(self.which.currentData())
            self._fill()

    # -- its mods ----------------------------------------------------------

    def _show(self) -> None:
        while self._cards.count():
            item = self._cards.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        words = self.search.text().lower().split()
        for line in self._lines:
            if all(w in f"{line['name']} {line['description']} {line['author']} {line['id']}".lower() for w in words):
                self._cards.addWidget(self._card(line))
        self._cards.addStretch()

    def _card(self, line: dict[str, Any]) -> QFrame:
        card = look(QFrame(), "card")
        row = QHBoxLayout(card)
        row.setContentsMargins(14, 12, 14, 12)
        texts = QVBoxLayout()
        texts.addWidget(_words(line["name"], "name"))
        texts.addWidget(_words(" · ".join(filter(None, (line["author"], line["version"]))), "muted"))
        texts.addWidget(_words(line["description"]))
        others = [m for m in line["dependencies"] if not m.startswith(("axiom.", "core."))]
        if others:
            texts.addWidget(_words(tr("stores_needs", mods=", ".join(others)), "muted"))
        row.addLayout(texts, 1)
        if line["state"] in ("new", "update"):
            button = look(QPushButton(tr("mods_install_ok" if line["state"] == "new" else "stores_update")), "primary")
            button.setAutoDefault(False)
            button.setAccessibleName(f"{button.text()} {line['name']}")
            button.clicked.connect(lambda _=False, one=line: self.install(one))
            button.setEnabled(self._task is None)
        else:
            button = _words(tr({"installed": "stores_installed", "shipped": "mods_shipped"}.get(
                line["state"], "stores_incompatible")), "muted")
            button.setMaximumWidth(150)
        row.addWidget(button, 0, Qt.AlignmentFlag.AlignTop)
        return card

    def install(self, line: dict[str, Any]) -> None:
        if self._turn_running():
            QMessageBox.warning(self, tr("stores_title"), tr("mods_turn_running"))
            return
        if QMessageBox.question(
            self, tr("stores_title"), tr("mods_install_q", name=line["name"])
        ) != QMessageBox.StandardButton.Yes:
            return
        from axiom.kernel.store import install_mod_from_file, downloaded
        from axiom.mod_data import check_mod
        address = self.which.currentData()

        def work() -> Any:  # the mod itself starts in _install_done, in the thread of the windows
            with downloaded(line["id"], stores.open_store(address)) as (_manifest, archive):
                return install_mod_from_file(archive, check=check_mod)

        self._run(work, self._install_done)

    def _install_done(self, manifest: Any, error: str) -> None:
        if error:
            self.status.setText("")
            QMessageBox.warning(self, tr("stores_title"), error)
            self._show()
            return
        from axiom.kernel.store import start_installed
        self.installed.append(manifest.id)
        outcome, reason = start_installed(manifest.id)
        if outcome == "failed":
            QMessageBox.warning(self, tr("stores_title"), tr("mods_enable_failed", mod_id=manifest.id, reason=reason))
        elif outcome == "next_launch":
            QMessageBox.information(self, tr("stores_title"), tr("mods_enable_next_launch_notice"))
        self.read()

    # -- work --------------------------------------------------------------

    def _run(self, work: Callable[[], Any], then: Callable[[Any, str], None]) -> None:
        self.status.setText(tr("web_loading"))
        task = self._task = _Task(self)

        def done(result: Any, error: str) -> None:
            if self._task is not task:
                return  # another store was chosen meanwhile
            self._busy(False)
            then(result, error)

        task.done.connect(done, Qt.ConnectionType.QueuedConnection)
        self._busy(True)
        task.start(work)

    def _busy(self, busy: bool) -> None:
        if not busy:
            self._task = None
        self.add_btn.setEnabled(not busy)
        self.remove_btn.setEnabled(not busy)
        for button in self.findChildren(QPushButton):
            if button.property("look") == "primary":
                button.setEnabled(not busy)
