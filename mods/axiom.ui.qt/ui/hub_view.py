"""
ui/hub_view.py

Hub screen - the library home for Axiom AI.

Displays all locally installed universes as a scrollable grid of cards
and provides Import and Create New controls.

THREADING RULE: All file I/O and archive processing is delegated to
ImportExportWorker.  No SQLite or filesystem operations on the main thread
beyond the lightweight metadata read inside UniverseCard.__init__.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QMessageBox,
    QProgressDialog,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .theme import look, save_summary
from .widgets.universe_card import UniverseCard
from core.localization import tr
from axiom.db_helpers import provision_blank_universe
from workers.db_worker import DbWorker
from workers.import_export_worker import ImportExportWorker
from axiom.paths import get_universes_dir

if TYPE_CHECKING:
    from .main_window import MainWindow


def _last_played(universe: dict) -> str:
    saves = universe.get("saves") or []
    return str(saves[0].get("last_updated") or "") if saves else ""


class HubView(QWidget):
    """The library home screen listing all installed Axiom AI universes.

    Args:
        main_window: Reference to MainWindow for navigation calls.
        parent:      Optional Qt parent widget.
    """

    ai_checked = Signal(bool)

    _GRID_COLUMNS: int = 3
    _CARD_WIDTH: int = 320  # below it, one column less
    _LIBRARY_DIR: str = ""  # empty: the data folder in use

    def __init__(self, main_window: "MainWindow" | None = None, parent=None) -> None:
        super().__init__(parent)
        self._main_window = main_window
        self._import_worker: ImportExportWorker | None = None
        self._export_worker: ImportExportWorker | None = None
        self._db_worker: DbWorker | None = None
        self._active_cards: dict[str, UniverseCard] = {}
        self._order: list[str] = []
        self._columns = 0
        self._last_game: tuple[str, dict] | None = None

        # Ensure library dir exists
        self._LIBRARY_DIR = self._LIBRARY_DIR or str(get_universes_dir())
        Path(self._LIBRARY_DIR).mkdir(parents=True, exist_ok=True)

        self._setup_ui()
        self.update_mod_visibility()

    # ------------------------------------------------------------------
    # Setup
    # ------------------------------------------------------------------

    def _setup_ui(self) -> None:
        """Build the hub layout."""
        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        layout.setContentsMargins(24, 18, 24, 12)
        from .help_bridge import doc, make_help_button

        # The last game played, one click away.
        self._resume_card = look(QFrame(), "accent")
        resume = QHBoxLayout(self._resume_card)
        resume.setContentsMargins(24, 16, 20, 16)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        self._resume_hint = look(QLabel(tr("hub_resume")), "muted")
        self._resume_title = look(QLabel(), "title")
        self._resume_info = look(QLabel(), "muted")
        for label in (self._resume_hint, self._resume_title, self._resume_info):
            label.setTextFormat(Qt.TextFormat.PlainText)
            texts.addWidget(label)
        resume.addLayout(texts, 1)
        self._resume_btn = look(doc(QPushButton(tr("web_continue_game")), "hub.resume"), "primary")
        self._resume_btn.setMinimumSize(130, 44)
        resume.addWidget(self._resume_btn)
        self._resume_card.hide()
        layout.addWidget(self._resume_card)

        # Header toolbar
        toolbar = QHBoxLayout()
        self._header_label = look(QLabel(tr("web_hub_title")), "title")
        toolbar.addWidget(self._header_label)
        self._help_btn = make_help_button("hub", self)
        toolbar.addWidget(self._help_btn)
        self._learn_btn = doc(QPushButton(tr("tuto_title")), "hub.learn")
        self._learn_btn.clicked.connect(lambda: self._main_window._show_tutorials())
        toolbar.addWidget(self._learn_btn)
        toolbar.addStretch()
        self._import_btn = doc(QPushButton(tr("doc_hub_import_t")), "hub.import")
        import_menu = QMenu(self._import_btn)
        self._import_world_btn = import_menu.addAction(tr("import"))
        self._import_st_btn = import_menu.addAction(tr("import_st"))
        self._import_btn.setMenu(import_menu)
        toolbar.addWidget(self._import_btn)
        self._create_btn = doc(QPushButton(tr("web_create_world")), "hub.create")
        toolbar.addWidget(self._create_btn)

        # Without an AI nothing can be played: say it here, not at the first turn.
        self._ai_banner = look(QFrame(), "card")
        banner = QHBoxLayout(self._ai_banner)
        self._ai_banner_label = QLabel(tr("no_ai_banner"))
        self._ai_banner_label.setWordWrap(True)
        self._ai_banner_label.setStyleSheet("color: #f9e2af;")
        banner.addWidget(self._ai_banner_label, 1)
        self._ai_banner_btn = look(doc(QPushButton(tr("connect_ai")), "hub.connect_ai"), "primary")
        self._ai_banner_btn.clicked.connect(lambda: self._main_window._show_settings())
        banner.addWidget(self._ai_banner_btn)
        self._ai_banner.hide()
        layout.addWidget(self._ai_banner)
        layout.addLayout(toolbar)
        self.ai_checked.connect(lambda ok: self._ai_banner.setVisible(not ok))

        # Scroll area for universe cards
        self._scroll_area = QScrollArea()
        self._scroll_area.setWidgetResizable(True)
        self._scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._grid_container = QWidget()
        self._grid_layout = QGridLayout(self._grid_container)
        self._grid_layout.setContentsMargins(0, 0, 6, 0)
        self._grid_layout.setSpacing(16)
        self._grid_layout.setAlignment(Qt.AlignTop)
        self._scroll_area.setWidget(self._grid_container)
        layout.addWidget(self._scroll_area, 1)

        # Connections
        self._import_st_btn.triggered.connect(self._on_import_st_clicked)
        self._import_world_btn.triggered.connect(self._on_import_clicked)
        self._create_btn.clicked.connect(self._on_create_new_clicked)
        self._resume_btn.clicked.connect(self._on_resume_last)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def refresh_library(self) -> None:
        """Scan the library directory and repopulate the card grid.

        Asynchronous: starts a DbWorker and handles result in _on_library_loaded.
        """
        self._db_worker = DbWorker("")
        self._db_worker.library_loaded.connect(self._on_library_loaded)
        self._db_worker.error_occurred.connect(self._on_worker_error)
        self._db_worker.load_library(self._LIBRARY_DIR)
        self.check_ai()

    def check_ai(self) -> None:
        """Show the banner when the chosen AI cannot answer (checked off the UI thread)."""
        from axiom.config import CLOUD_BACKENDS, build_llm_from_config, load_config

        config = load_config()
        backend = config.llm_backend
        if backend in CLOUD_BACKENDS:
            prefix = "anthropic" if backend == "claude" else backend
            self.ai_checked.emit(bool(getattr(config, f"{prefix}_api_key", "")))
            return
        if backend != "universal":
            return  # a backend of another mod: its mod knows better

        def probe() -> None:
            try:
                ok = build_llm_from_config(config).is_available()
            except Exception:
                ok = False
            try:
                self.ai_checked.emit(ok)
            except RuntimeError:
                pass  # the window was closed meanwhile

        threading.Thread(target=probe, name="axiom-ai-check", daemon=True).start()

    def retranslate_ui(self) -> None:
        """Refresh all UI text for the current language."""
        self._header_label.setText(tr("web_hub_title"))
        self._import_btn.setText(tr("doc_hub_import_t"))
        self._import_world_btn.setText(tr("import"))
        self._import_st_btn.setText(tr("import_st"))
        self._create_btn.setText(tr("web_create_world"))
        self._learn_btn.setText(tr("tuto_title"))
        self._resume_hint.setText(tr("hub_resume"))
        self._resume_btn.setText(tr("web_continue_game"))
        self._ai_banner_label.setText(tr("no_ai_banner"))
        self._ai_banner_btn.setText(tr("connect_ai"))
        
        # Refresh cards to update their internal buttons (Play, Edit, etc)
        self.refresh_library()

    @Slot(list)
    def _on_library_loaded(self, universes: list[dict]) -> None:
        """Update the grid with new metadata, reusing existing widgets where possible."""
        # 1. Identify which DBs are gone
        current_paths = {u["db_path"] for u in universes}
        for db_path in list(self._active_cards.keys()):
            if db_path not in current_paths:
                card = self._active_cards.pop(db_path)
                self._grid_layout.removeWidget(card)
                card.deleteLater()

        # 2. Add or re-position cards; the world played last comes first
        universes = sorted(universes, key=lambda u: str(u["name"]).lower())
        universes.sort(key=_last_played, reverse=True)
        self._show_last_game(universes[0] if universes else None)
        self._order = [u["db_path"] for u in universes]
        for u in universes:
            db_path = u["db_path"]
            card = self._active_cards.get(db_path)
            if card:
                if (card._universe_name != u["name"] or
                    card._difficulty != u["difficulty"] or
                    card._description != u.get("description", "") or
                    card._last_updated != u["last_updated"] or
                    card._saves != u.get("saves", [])):
                    self._grid_layout.removeWidget(card)
                    card.deleteLater()
                    del self._active_cards[db_path]
                    card = None
                else:
                    if hasattr(card, "retranslate_ui"): card.retranslate_ui()

            if not card:
                card = UniverseCard(
                    db_path,
                    u["name"],
                    u["last_updated"],
                    u["difficulty"],
                    u.get("description", ""),
                    u.get("saves", []),
                )
                card.play_requested.connect(self._on_card_play_requested)
                card.saves_requested.connect(lambda path: self._main_window.show_setup(path, saves=True))
                card.resume_requested.connect(self._main_window.resume_game)
                card.export_requested.connect(self._on_card_export_requested)
                card.edit_requested.connect(self._on_card_edit_requested)
                card.delete_requested.connect(self._on_card_delete_requested)
                self._active_cards[db_path] = card


        self._place_cards()

        # 3. Placeholder if empty
        if getattr(self, "_placeholder", None) is not None:
            self._placeholder.deleteLater()
            self._placeholder = None
        if not universes:
            # Clear layout manually
            while self._grid_layout.count():
                item = self._grid_layout.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()
                
            placeholder = self._placeholder = QLabel(tr("no_universes_placeholder"))
            placeholder.setAlignment(Qt.AlignCenter)
            placeholder.setStyleSheet("color: gray; font-size: 14px;")
            self._grid_layout.addWidget(placeholder, 0, 0)

    def _place_cards(self) -> None:
        """Cards of the same width, as many a row as the window holds."""
        columns = max(1, min(self._GRID_COLUMNS, self._scroll_area.viewport().width() // self._CARD_WIDTH))
        self._columns = columns
        for idx, db_path in enumerate(self._order):
            self._grid_layout.addWidget(self._active_cards[db_path], *divmod(idx, columns))
        for col in range(self._GRID_COLUMNS):
            self._grid_layout.setColumnStretch(col, 1 if col < columns else 0)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        columns = max(1, min(self._GRID_COLUMNS, self._scroll_area.viewport().width() // self._CARD_WIDTH))
        if columns != self._columns and self._order:
            self._place_cards()

    def world_paths(self) -> list[str]:
        """The worlds of the library, the last played first."""
        return list(self._order)

    def _show_last_game(self, universe: dict | None) -> None:
        saves = (universe or {}).get("saves") or []
        self._last_game = (universe["db_path"], saves[0]) if saves else None
        self._resume_card.setVisible(bool(saves))
        if saves:
            self._resume_title.setText(f"{saves[0]['player_name']} · {universe['name']}")
            self._resume_info.setText(save_summary(saves[0]))

    @Slot()
    def _on_resume_last(self) -> None:
        if self._last_game:
            self._main_window.resume_game(*self._last_game)

    def update_mod_visibility(self, config=None) -> None:
        """Update visibility of mod-dependent UI elements in HubView."""
        from axiom.config import load_config
        from axiom.kernel.loader import is_mod_usable

        cfg = config if config is not None else load_config()
        st_enabled = is_mod_usable("axiom.sillytavern", cfg)
        if hasattr(self, "_import_st_btn") and self._import_st_btn is not None:
            self._import_st_btn.setVisible(st_enabled)

        help_enabled = is_mod_usable("axiom.help_system", cfg)
        if hasattr(self, "_help_btn") and self._help_btn is not None:
            self._help_btn.setVisible(help_enabled)
        self._learn_btn.setVisible(help_enabled)

    # ------------------------------------------------------------------
    # Slots
    # ------------------------------------------------------------------

    @Slot()
    def _on_import_st_clicked(self) -> None:
        """Open a file dialog and start ImportExportWorker in import_st mode."""
        from axiom.config import load_config
        from axiom.kernel.loader import is_mod_usable

        cfg = load_config()
        if not is_mod_usable("axiom.sillytavern", cfg):
            QMessageBox.warning(
                self,
                tr("warning", default="Warning"),
                "The SillyTavern Card Importer mod (axiom.sillytavern) is disabled in settings.",
            )
            return

        st_path, _ = QFileDialog.getOpenFileName(
            self,
            tr("import_st"),
            str(Path.home()),
            "SillyTavern Cards (*.png *.json);;All Files (*)",
        )
        if not st_path:
            return

        self._progress_dialog = QProgressDialog(
            tr("importing_st", default="Importing SillyTavern card..."),
            None, 0, 4, self  # no "Cancel": an import cannot be stopped halfway
        )
        self._progress_dialog.setWindowModality(Qt.WindowModal)
        self._progress_dialog.setValue(0)
        self._progress_dialog.show()

        self._import_worker = ImportExportWorker(
            mode="import_st",
            source_path=st_path,
            dest_path=self._LIBRARY_DIR,
        )
        self._import_worker.import_complete.connect(self._on_import_complete)
        self._import_worker.progress_update.connect(self._on_import_progress)
        self._import_worker.error_occurred.connect(self._on_worker_error)
        self._import_worker.status_update.connect(self._main_window.on_status_update)
        self._import_worker.start()

    @Slot()
    def _on_import_clicked(self) -> None:
        """Open a file dialog and start ImportExportWorker in import mode."""
        axiom_ai_path, _ = QFileDialog.getOpenFileName(
            self,
            tr("import"),
            str(Path.home()),
            "Axiom AI Universe (*.axiom);;All Files (*)",
        )
        if not axiom_ai_path:
            return

        self._progress_dialog = QProgressDialog(
            tr("importing_universe", default="Importing universe..."),
            None, 0, 4, self  # no "Cancel": an import cannot be stopped halfway
        )
        self._progress_dialog.setWindowModality(Qt.WindowModal)
        self._progress_dialog.setValue(0)
        self._progress_dialog.show()

        self._import_worker = ImportExportWorker(
            mode="import",
            source_path=axiom_ai_path,
            dest_path=self._LIBRARY_DIR,
        )
        self._import_worker.import_complete.connect(self._on_import_complete)
        self._import_worker.progress_update.connect(self._on_import_progress)
        self._import_worker.error_occurred.connect(self._on_worker_error)
        self._import_worker.status_update.connect(self._main_window.on_status_update)
        self._import_worker.start()

    @Slot()
    def _on_create_new_clicked(self) -> None:
        """A few questions, then the Creator Studio."""
        from .new_world_dialog import NewWorldDialog
        from workers.new_world import write_start

        dialog = NewWorldDialog(self)
        if not dialog.exec():
            return
        answers = dialog.answers()
        db_path = self._provision_blank_universe(answers["name"])
        if db_path:
            write_start(db_path, answers)
            self._main_window.show_creator_studio(db_path)

    @Slot(str)
    def _on_card_play_requested(self, db_path: str) -> None:
        """Switch to the Setup screen for this universe."""
        self._main_window.show_setup(db_path)

    @Slot(str)
    def _on_card_edit_requested(self, db_path: str) -> None:
        """Open Creator Studio for editing the universe."""
        self._main_window.show_creator_studio(db_path)

    @Slot(str)
    def _on_card_delete_requested(self, db_path: str) -> None:
        """Confirm and delete a universe (flat .db file or source directory)."""
        from pathlib import Path

        from axiom.db_helpers import read_universe_card_metadata
        from axiom.library import universe_root_for

        # Univers-dossier (Universe-as-Code) : supprimer le .db cache seul ne
        # suffirait pas (la source serait recompilée au prochain refresh).
        src_root = universe_root_for(db_path)
        target = src_root if src_root is not None else Path(db_path)

        universe_name = read_universe_card_metadata(db_path)[0]
        reply = QMessageBox.warning(
            self,
            tr("web_delete_world"),
            tr("web_delete_world_q", name=universe_name),
            QMessageBox.Yes | QMessageBox.Cancel,
            QMessageBox.Cancel,
        )
        if reply != QMessageBox.Yes:
            return
        try:
            import shutil

            # §7.6 : les parties de cet univers vivent sous saves/<univers>/ —
            # elles partent avec lui. Idem leurs mémoires vectorielles
            # (vector/<save_id>), sinon elles restent orphelines sur le disque.
            from axiom import paths
            from axiom.savestore import delete_universe_saves, list_saves
            try:
                save_ids = [s["save_id"] for s in list_saves(db_path)]
            except Exception:
                save_ids = []  # base illisible : on supprime quand même l'univers
            for sid in save_ids:
                vector_dir = paths.get_vector_dir() / sid
                if vector_dir.is_dir():
                    shutil.rmtree(str(vector_dir), ignore_errors=True)
            delete_universe_saves(db_path)
            if src_root is not None:
                shutil.rmtree(src_root)
            else:
                import os
                os.remove(db_path)
                for suffix in ("-wal", "-shm"):
                    sidecar = Path(db_path + suffix)
                    if sidecar.exists():
                        sidecar.unlink()
            self.refresh_library()
            self._main_window.on_status_update(tr("ready"))
        except OSError as exc:
            QMessageBox.critical(self, tr("error"), f"{exc}")

    @Slot(str)
    def _on_card_export_requested(self, db_path: str) -> None:
        """Save-dialog then start ImportExportWorker in export mode."""
        from axiom.db_helpers import read_universe_card_metadata

        # Nom de fichier proposé = nom réel de l'univers (pas « universe.axiom »,
        # qui finissait par nommer le dossier d'import « universe »).
        name, _, _, _ = read_universe_card_metadata(db_path)
        safe = "".join(c if c.isalnum() or c in "_ -" else "_" for c in name).strip().replace(" ", "_")
        dest_path, _ = QFileDialog.getSaveFileName(
            self,
            tr("export"),
            str(Path.home() / f"{safe or 'universe'}.axiom"),
            "Axiom AI Universe (*.axiom)",
        )
        if not dest_path:
            return

        self._export_worker = ImportExportWorker(
            mode="export",
            source_path=db_path,
            dest_path=dest_path,
        )
        self._export_worker.export_complete.connect(
            lambda path: QMessageBox.information(self, tr("export_complete"), tr("save_to") + ":\n" + path)
        )
        self._export_worker.error_occurred.connect(self._on_worker_error)
        self._export_worker.status_update.connect(self._main_window.on_status_update)
        self._export_worker.start()

    @Slot(str)
    def _on_import_complete(self, new_db_path: str) -> None:
        """Called when import finishes successfully."""
        if hasattr(self, "_progress_dialog"):
            self._progress_dialog.close()
        self.refresh_library()
        self._main_window.on_status_update(tr("ready"))

    @Slot(int, int)
    def _on_import_progress(self, current: int, total: int) -> None:
        """Update the progress dialog."""
        if hasattr(self, "_progress_dialog"):
            self._progress_dialog.setValue(current)

    @Slot(str)
    def _on_worker_error(self, message: str) -> None:
        """Show error and close progress dialog if open."""
        if hasattr(self, "_progress_dialog"):
            self._progress_dialog.close()
        QMessageBox.critical(self, tr("error"), message)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _provision_blank_universe(self, name: str) -> str | None:
        """Create a blank universe .db for a new Creator Studio session.

        Args:
            name: Human-readable universe name.

        Returns:
            Path to the new .db, or None on failure.
        """
        from axiom.schema import create_universe_db

        safe = "".join(c if c.isalnum() or c == "_" else "_" for c in name)
        from axiom.library import universe_name_taken
        base, n = safe, 1
        while universe_name_taken(self._LIBRARY_DIR, safe):
            safe, n = f"{base}_{n}", n + 1
        db_path = str(Path(self._LIBRARY_DIR) / f"{safe}.db")
        try:
            create_universe_db(db_path)
            provision_blank_universe(db_path, name)
            return db_path
        except Exception as exc:
            QMessageBox.critical(self, tr("error"), f"{exc}")
            return None
