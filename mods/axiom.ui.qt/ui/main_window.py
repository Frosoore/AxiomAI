"""
ui/main_window.py

Root application window for Axiom AI.

Owns a QStackedWidget that hosts the three screens (Hub, Creator Studio,
Tabletop) and coordinates navigation between them.  Holds the active
session state so it can be passed to workers.

THREADING RULE: This file contains ZERO backend calls.  All I/O is
delegated exclusively to workers in the workers/ directory.
"""

from __future__ import annotations

import time

from PySide6.QtCore import Slot, Qt, QUrl
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QPushButton,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QStatusBar,
    QSlider,
    QLabel,
    QHBoxLayout,
    QWidget,
)

from axiom.config import load_config
from axiom.logger import logger
from core.localization import tr
from .theme import look


# Progress messages the engine and the workers send in English.
_INTERNAL_STATUS = {
    "Ready.": "ready",
    "Universe exported.": "export_complete",
    "Imported.": "web_imported",
    "Save permanently deleted.": "save_deleted_title",
    "Error.": "error",
    "LLM connection error.": "error",
    **{message: "working" for message in (
        "Loading stats...", "Loading checkpoints...", "Updating database event...", "Deleting save...",
        "Renaming save...", "Exporting save...", "Importing save...", "Duplicating save...",
        "Preparing save...", "Reading save state...", "Applying save edit...",
        "Recompiling universe definition...", "Converting universe to source folder...",
        "Applying changes to universe source...", "Reading universe canon...",
        "Canonizing recent story...", "Validating state integrity...", "Importing universe…",
        "Exporting universe…", "Importing SillyTavern card...", "Generating new variant...",
        "Checking model cache...", "Erasing future memories...", "Updating memory...",
        "Sealing fate…", "Erasing save data…", "Erasing memories…", "Releasing file locks…",
        "Loading AI embedding model (this may take time at first launch)...", "VectorMemory ready.",
    )},
}


class _Silence:
    """In place of AmbianceManager when the system cannot play sounds."""

    _global_volume = 0.5

    def set_enabled(self, _enabled: bool) -> None: ...

    def set_global_volume(self, _volume: float) -> None: ...

    def stop_all(self) -> None: ...

    def update_ambiance(self, _tag: str) -> bool:
        return False


class MainWindow(QMainWindow):
    """Root application window for Axiom AI.

    Manages screen navigation via a QStackedWidget and owns the active
    session state (db_path, save_id, turn_id) that persists across navigation.

    The three screens (indices):
        0 - HubView          (library grid, import/export)
        1 - CreatorStudioView (entity + rule builder)
        2 - TabletopView      (gameplay: chat, sidebar, mini-dico)
    """

    # Import views lazily inside methods to avoid circular imports at module load
    _HUB_INDEX: int = 0
    _CREATOR_INDEX: int = 1
    _TABLETOP_INDEX: int = 2
    _LOADING_INDEX: int = 3
    _SETUP_INDEX: int = 4

    def __init__(self) -> None:
        super().__init__()
        self._qt_translator = None
        self._install_qt_translator()
        self.setWindowTitle(tr("app_title"))
        self.setMinimumSize(1024, 700)
        from PySide6.QtWidgets import QApplication
        screen = QApplication.primaryScreen()
        if screen is not None:
            geom = screen.availableGeometry()
            w = min(1400, geom.width() - 40)
            h = min(850, geom.height() - 60)
        else:
            w, h = 1400, 850
        self.resize(w, h)

        # Session state - populated when transitioning to Tabletop
        self._active_db_path: str | None = None
        self._active_save_id: str | None = None
        self._active_turn_id: int = 0
        self._last_chronicle_turn: int = 0

        # Audio Ambiance System (Phase 12 Overhaul)
        try:
            from .ambiance_manager import AmbianceManager
            self._ambiance_manager = AmbianceManager(self)
        except ImportError as err:  # some Linux systems lack a library of Qt's sound
            logger.warning("No sound on this system: %s", err)
            self._ambiance_manager = _Silence()
        self._current_ambiance_tag: str | None = None

        # Ensure active registry is initialized and enabled mods are bootstrapped
        from axiom.kernel.loader import get_kernel_registry
        get_kernel_registry()

        self._ai_ok: bool | None = None
        self._sound_on = False
        self._setup_stack()
        self._setup_menu()
        self._setup_status_bar()
        self._setup_volume_slider()
        self._check_first_launch()
        self.show_hub()  # Populate library grid on launch
        self.apply_wallpaper_styling()

        # TICKET-057 : honour the "doc tooltips on hover" settings toggle.
        from PySide6.QtWidgets import QApplication
        from .help_bridge import install_tooltip_gate
        install_tooltip_gate(QApplication.instance())
        self.update_mod_visibility()

    def _setup_volume_slider(self) -> None:
        """Add a volume slider to the status bar."""
        from PySide6.QtWidgets import QSizePolicy
        
        # Cleanup existing if any
        if hasattr(self, "_volume_container"):
            self._status_bar.removeWidget(self._volume_container)
            self._volume_container.deleteLater()

        self._volume_container = QWidget()
        self._volume_container.setStyleSheet("background: transparent;")
        layout = QHBoxLayout(self._volume_container)
        layout.setContentsMargins(0, 0, 10, 0)
        layout.setSpacing(5)
        
        # Align content to the far right to keep it compact
        layout.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        
        self._vol_label = QLabel(tr("vol_fmt", val="50%").split("50%")[0].rstrip())
        self._vol_label.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed) # Compact label
        layout.addWidget(self._vol_label)
        
        self._volume_slider = QSlider(Qt.Horizontal)
        self._volume_slider.setRange(0, 100)
        self._volume_slider.setValue(round(self._ambiance_manager._global_volume * 100))
        self._volume_slider.setFixedWidth(80) # Keep slider compact
        self._volume_slider.valueChanged.connect(self._on_volume_changed)
        from .help_bridge import doc
        doc(self._volume_slider, "app.volume")
        layout.addWidget(self._volume_slider)
        
        self._status_bar.addPermanentWidget(self._volume_container)
        self._volume_container.setVisible(self._sound_on)  # nothing plays: no volume to set

    def _install_qt_translator(self, language: str | None = None) -> None:
        """Qt's own buttons (OK, Cancel, Close...) in the player's language."""
        from PySide6.QtCore import QLibraryInfo, QLocale, QTranslator
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance()
        if self._qt_translator is not None:
            app.removeTranslator(self._qt_translator)
            self._qt_translator = None
        translator = QTranslator(self)
        locale = QLocale(language or load_config().language)
        if translator.load(locale, "qtbase", "_", QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
            app.installTranslator(translator)
            self._qt_translator = translator

    def retranslate_ui(self) -> None:
        """Dynamic text update for MainWindow elements."""
        self._install_qt_translator()
        self.setWindowTitle(tr("app_title"))
        self._setup_menu()
        self.update_mod_visibility()
        if hasattr(self, "_vol_label"):
            self._vol_label.setText(tr("vol_fmt", val="50%").split("50%")[0].rstrip())
        self._status_bar.showMessage(tr("ready"))
        
        # New: Retranslate all views
        if hasattr(self, "_hub_view"): self._hub_view.retranslate_ui()
        if hasattr(self, "_creator_view"): self._creator_view.retranslate_ui()
        if hasattr(self, "_tabletop_view"): self._tabletop_view.retranslate_ui()
        if hasattr(self, "_setup_view"): self._setup_view.retranslate_ui()

        # TICKET-057 : every registered doc tooltip follows the language.
        from .help_bridge import retranslate_tooltips
        retranslate_tooltips()

    def _on_volume_changed(self, value: int) -> None:
        """Update audio output volume (0.0 to 1.0)."""
        self._ambiance_manager.set_global_volume(value / 100.0)

    def update_audio_ambiance(self, tag: str) -> None:
        """Change background loop with cross-fading via AmbianceManager."""
        from axiom.config import load_config
        cfg = load_config()
        self._ambiance_manager.set_enabled(cfg.enable_audio)
        
        if not cfg.enable_audio:
            self._current_ambiance_tag = None
            self._sound_on = False
            self._volume_container.hide()
            return

        if tag == self._current_ambiance_tag:
            return

        self._current_ambiance_tag = tag
        # Only announce the cross-fade if a track actually started — otherwise
        # (no audio assets in this build) the message would be misleading.
        self._sound_on = self._ambiance_manager.update_ambiance(tag)
        self._volume_container.setVisible(self._sound_on)
        if self._sound_on:
            self.on_status_update(f"{tr('ambiance')} {tag} ({tr('fading')})")

    # ------------------------------------------------------------------
    # Setup helpers
    # ------------------------------------------------------------------

    def _setup_stack(self) -> None:
        """Instantiate the views and add them to the QStackedWidget."""
        # Import here to avoid module-level circular imports
        from .hub_view import HubView
        from .creator_studio_view import CreatorStudioView
        from .tabletop_view import TabletopView
        from .loading_view import LoadingView
        from .setup_view import SetupView

        self._stack = QStackedWidget()
        self.setCentralWidget(self._stack)

        self._hub_view = HubView(main_window=self)
        self._creator_view = CreatorStudioView(main_window=self)
        self._tabletop_view = TabletopView(main_window=self)
        self._loading_view = LoadingView(self)
        self._setup_view = SetupView(main_window=self)

        self._hub_view.setObjectName("HubView")
        self._creator_view.setObjectName("CreatorStudioView")
        self._tabletop_view.setObjectName("TabletopView")
        self._loading_view.setObjectName("LoadingView")
        self._setup_view.setObjectName("SetupView")

        self._stack.addWidget(self._hub_view)       # index 0
        self._stack.addWidget(self._creator_view)   # index 1
        self._stack.addWidget(self._tabletop_view)  # index 2
        self._stack.addWidget(self._loading_view)   # index 3
        self._stack.addWidget(self._setup_view)     # index 4

        # Connect Tabletop loading signals
        self._hub_view.ai_checked.connect(self._show_ai_state)
        self._tabletop_view.session_loaded.connect(self._on_session_ready)
        self._tabletop_view.loading_status.connect(self._loading_view.set_message)
        self._tabletop_view.loading_failed.connect(self.show_hub)

    def _setup_menu(self) -> None:
        """Build the menu bar. Clears existing menus first to prevent duplication."""
        menu_bar = self.menuBar()
        menu_bar.clear()

        # File menu
        file_menu = menu_bar.addMenu(tr("menu_file"))
        settings_action = QAction(tr("menu_settings"), self)
        settings_action.setShortcut("Ctrl+,")
        settings_action.triggered.connect(self._show_settings)
        file_menu.addAction(settings_action)
        file_menu.addSeparator()
        quit_action = QAction(tr("menu_quit"), self)
        quit_action.setShortcut("Ctrl+Q")
        quit_action.triggered.connect(self.close)
        file_menu.addAction(quit_action)

        # Mods menu
        mods_menu = menu_bar.addMenu(tr("menu_mods"))
        manage_mods_action = QAction(tr("menu_manage_mods"), self)
        manage_mods_action.setShortcut("Ctrl+M")
        manage_mods_action.setToolTip(tr("menu_manage_mods_tip"))
        manage_mods_action.triggered.connect(self._show_mods_manager)
        mods_menu.addAction(manage_mods_action)
        open_mods_folder_action = QAction(tr("mods_open_folder"), self)
        open_mods_folder_action.triggered.connect(self._open_mods_folder)
        mods_menu.addAction(open_mods_folder_action)

        # Help menu
        help_menu = menu_bar.addMenu(tr("menu_help"))
        from .help_bridge import mark
        mark(menu_bar, "app.menu")
        self._explain_action = QAction(tr("menu_explain_page"), self)
        self._explain_action.setShortcut("F1")
        self._explain_action.triggered.connect(self._explain_current_page)
        help_menu.addAction(self._explain_action)
        self._directory_action = QAction(tr("menu_doc_directory"), self)
        self._directory_action.triggered.connect(self._show_doc_directory)
        help_menu.addAction(self._directory_action)
        self._tour_action = QAction(tr("menu_quick_tour"), self)
        self._tour_action.triggered.connect(self._show_tutorials)
        help_menu.addAction(self._tour_action)
        diagnostic_action = QAction(tr("menu_diagnostic"), self)
        diagnostic_action.setToolTip(tr("menu_diagnostic_tip"))
        diagnostic_action.triggered.connect(self._show_diagnostic)
        help_menu.addAction(diagnostic_action)
        help_menu.addSeparator()
        about_action = QAction(tr("menu_about"), self)
        about_action.triggered.connect(self._show_about)
        help_menu.addAction(about_action)

        # Whether an AI can tell the story: always in sight, one click from its settings.
        self._ai_pill = QPushButton()
        self._ai_pill.clicked.connect(self._show_settings)
        self._ai_pill.hide()
        menu_bar.setCornerWidget(self._ai_pill)
        if self._ai_ok is not None:
            self._show_ai_state(self._ai_ok)

    @Slot(bool)
    def _show_ai_state(self, ok: bool) -> None:
        self._ai_ok = ok
        look(self._ai_pill, "pill" if ok else "pill-off").setText(tr("ai_connected" if ok else "web_ai_none"))
        self._ai_pill.show()
        self.menuBar().adjustSize()

    def _setup_status_bar(self) -> None:
        """Create and configure the status bar."""
        from PySide6.QtCore import QTimer

        self._status_bar = QStatusBar()
        self.setStatusBar(self._status_bar)
        self._status_bar.showMessage(tr("ready"))

        # TICKET-033 : bouton d'annulation des générations LLM en cours,
        # visible uniquement quand une génération annulable tourne (poll léger
        # sur le registre des workers — aucune vue à câbler).
        self._cancel_gen_btn = QPushButton(tr("cancel_generation"))
        look(self._cancel_gen_btn, "danger")
        self._cancel_gen_btn.clicked.connect(self._on_cancel_generation)
        from .help_bridge import doc
        doc(self._cancel_gen_btn, "app.cancel_generation")
        self._cancel_gen_btn.hide()
        self._status_bar.addPermanentWidget(self._cancel_gen_btn)

        self._gen_watch_timer = QTimer(self)
        self._gen_watch_timer.setInterval(500)
        self._gen_watch_timer.timeout.connect(self._refresh_cancel_button)
        self._gen_watch_timer.start()

    @Slot()
    def _refresh_cancel_button(self) -> None:
        from workers.db_tasks import active_generation_count
        self._cancel_gen_btn.setVisible(active_generation_count() > 0)

    @Slot()
    def _on_cancel_generation(self) -> None:
        from workers.db_tasks import cancel_active_generations
        if cancel_active_generations():
            # Coopératif : l'arrêt est effectif à la prochaine frontière
            # (fin d'attente de retry, frontière de chunk).
            self.on_status_update(tr("generation_cancelling"))

    # ------------------------------------------------------------------
    # Closing
    # ------------------------------------------------------------------

    def closeEvent(self, event) -> None:
        """Stop what is being generated: a half-written turn is not kept."""
        from workers.db_tasks import cancel_active_generations
        if self._stack.currentIndex() == self._CREATOR_INDEX and not self._creator_view.confirm_leave():
            event.ignore()
            return
        self._tabletop_view._leave_session()
        cancel_active_generations()
        super().closeEvent(event)

    def finish_background_work(self, timeout: float = 4.0) -> bool:
        """Give running work time to end; False if some of it is still running."""
        import gc
        from PySide6.QtCore import QThread, QThreadPool
        from shiboken6 import isValid

        deadline = time.monotonic() + timeout
        done = QThreadPool.globalInstance().waitForDone(int(timeout * 1000))
        for thread in [o for o in gc.get_objects() if issubclass(type(o), QThread) and isValid(o)]:
            if thread.isRunning():
                done = thread.wait(max(0, int((deadline - time.monotonic()) * 1000))) and done
        return done

    # ------------------------------------------------------------------
    # Navigation
    # ------------------------------------------------------------------

    def show_hub(self) -> None:
        """Switch to the Hub screen and refresh the library grid.

        Safe to call from any screen at any time.
        """
        self._stack.setCurrentIndex(self._HUB_INDEX)
        self._hub_view.refresh_library()

    def show_creator_studio(self, db_path: str) -> None:
        """Switch to the Creator Studio screen.

        Args:
            db_path: Path to the universe .db file, or empty string for a
                     new universe that has not yet been provisioned.
        """
        self._stack.setCurrentIndex(self._CREATOR_INDEX)
        self._creator_view.load_universe(db_path)

    def show_setup(self, db_path: str, *, saves: bool = False) -> None:
        """Switch to the Setup screen.

        Args:
            db_path: Path to the universe .db file.
            saves:   Show the saved games of this world instead of a new one.
        """
        self._stack.setCurrentIndex(self._SETUP_INDEX)
        self._setup_view.load_universe(db_path, saves=saves)

    def resume_game(self, db_path: str, save: dict) -> None:
        """Open a saved game of the world ``db_path``."""
        self.on_status_update(tr("web_loading"))
        self._setup_view.resume(db_path, save)

    def show_tabletop(
        self,
        db_path: str,
        save_id: str,
        player_persona: str = "",
        setup_answers: dict[str, str] | None = None,
    ) -> None:
        """Switch to the Loading screen then initialise the session.

        Args:
            db_path:        Path to the universe .db file.
            save_id:        The save to load.
            player_persona: Optional player background string passed to the
                            narrative prompt.
            setup_answers:  Optional answers from the Story Setup phase.
        """
        self._active_db_path = db_path
        self._active_save_id = save_id
        self._active_turn_id = 0
        self._last_chronicle_turn = 0

        # Switch to loading screen immediately
        self._stack.setCurrentIndex(self._LOADING_INDEX)
        self._loading_view.set_message(tr("loading_universe"))
        
        # Defer the heavy lifting to the next event loop iteration to ensure
        # the LoadingView has a chance to paint itself.
        from PySide6.QtCore import QTimer
        QTimer.singleShot(50, lambda: self._tabletop_view.load_session(
            db_path, save_id, player_persona=player_persona, setup_answers=setup_answers
        ))

    # ------------------------------------------------------------------
    # Slots
    # ------------------------------------------------------------------

    @Slot()
    def _on_session_ready(self) -> None:
        """Switch from LoadingView to TabletopView once data is ready."""
        self._stack.setCurrentIndex(self._TABLETOP_INDEX)
        self.on_status_update(tr("ready"))

    @Slot(str)
    def on_status_update(self, message: str) -> None:
        """Write a status message to the QStatusBar.

        Connected to the status_update signal of every worker.

        Args:
            message: Short human-readable status string.
        """
        key = _INTERNAL_STATUS.get(message)
        self._status_bar.showMessage(tr(key) if key else message)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _show_settings(self, page: tuple[str, ...] | bool = ()) -> None:
        """Open the Settings dialog and reload the LLM if settings were saved."""
        from .settings_dialog import SettingsDialog
        from axiom.config import load_config
        from PySide6.QtWidgets import QDialog
        
        db_path = self._active_db_path
        if self._stack.currentIndex() == self._CREATOR_INDEX:
            db_path = self._creator_view._db_path

        # Memory is per save: only offer to browse it when an actual play session
        # is on screen (the tabletop), not from the Hub or the Creator Studio
        # where no save is selected (otherwise it would show a stale prior game).
        can_browse_memory = (
            self._stack.currentIndex() == self._TABLETOP_INDEX
            and bool(self._active_save_id)
        )
        dialog = SettingsDialog(config=load_config(), db_path=db_path, parent=self,
                                can_browse_memory=can_browse_memory)
        # "Extract memory now" (Memory tab) acts on the live tabletop session.
        dialog.extract_now_requested.connect(self._tabletop_view.extract_facts_now)
        # "Browse memory" opens the read-only browser on the live session (it has
        # the save id / current turn the settings dialog does not).
        dialog.view_memory_requested.connect(self._tabletop_view.open_memory_browser)
        if page:
            dialog.show_page(page)
        if dialog.exec() == QDialog.Accepted:
            # The language may have changed: drop the cached current language so
            # tr() picks up the new one (App-M4).
            from core.localization import reload_translations
            reload_translations()
            # Update all UI text dynamically
            self.retranslate_ui()
            
            self._tabletop_view.reload_llm()
            self._tabletop_view.reload_ui_settings()
            self.apply_wallpaper_styling()
            
            # Re-evaluate audio state
            cfg = load_config()
            if not cfg.enable_audio:
                self._ambiance_manager.set_enabled(False)
            elif self._current_ambiance_tag:
                self._ambiance_manager.set_enabled(True)

            # Refresh volume label in status bar. _setup_volume_slider removes the
            # previously stored _volume_container itself, so no manual removeWidget here.
            self._setup_volume_slider()

            # Refresh current view
            if self._stack.currentIndex() == self._HUB_INDEX:
                self._hub_view.retranslate_ui()
            elif self._stack.currentIndex() == self._CREATOR_INDEX:
                self._creator_view.retranslate_ui()
            elif self._stack.currentIndex() == self._TABLETOP_INDEX:
                self._tabletop_view.retranslate_ui()

    def _show_about(self) -> None:
        """Display the About dialog."""
        from axiom import version_name
        QMessageBox.about(
            self,
            tr("menu_about").replace("&", ""),
            f"{tr('about_text')}<br><br><b>Axiom {version_name()}</b>",
        )

    # ------------------------------------------------------------------
    # TICKET-057 : integrated documentation (Help menu)
    # ------------------------------------------------------------------

    _PAGE_BY_INDEX = {
        _HUB_INDEX: "hub",
        _CREATOR_INDEX: "creator",
        _TABLETOP_INDEX: "tabletop",
        _SETUP_INDEX: "setup",
    }

    def _current_doc_page(self) -> str:
        # In the Creator Studio, the active tab decides the page (Metadata,
        # Stats, Rules…) so Help → Explain / Documentation match what's on screen.
        if self._stack.currentIndex() == self._CREATOR_INDEX:
            return self._creator_view.current_doc_page()
        return self._PAGE_BY_INDEX.get(self._stack.currentIndex(), "hub")

    def _explain_current_page(self) -> None:
        from .help_bridge import ExplainPageDialog
        ExplainPageDialog(self._current_doc_page(), self).exec()

    def _show_doc_directory(self) -> None:
        from .help_bridge import DocDirectoryDialog
        DocDirectoryDialog(self, current_page=self._current_doc_page()).exec()

    def _show_tutorials(self) -> None:
        from .help_bridge import open_tutorials
        open_tutorials(self)

    # Where the tutorials lead: see mods/axiom.help_system/tutorials.py.
    _SETTINGS_PAGES = {"ai": ("cloud_llm", "universal_llm"), "general": ("general",), "options": ("options",),
                       "memory": ("living_memory",), "image": ("illustrations",), "story": ("story",)}

    def screen_now(self) -> str:
        """The screen in front, by the names of the tutorials."""
        from PySide6.QtWidgets import QApplication

        from .mod_creator_dialog import ModCreatorDialog
        from .mods_dialog import ModsDialog
        from .settings_dialog import SettingsDialog

        front = QApplication.activeModalWidget()
        if isinstance(front, SettingsDialog):
            page = front.page_now()
            return next((f"settings:{name}" for name, pages in self._SETTINGS_PAGES.items() if page in pages), "settings")
        if isinstance(front, ModsDialog):
            return "mods"
        if isinstance(front, ModCreatorDialog):
            return "make"
        if front is not None:
            return ""
        page = self._PAGE_BY_INDEX.get(self._stack.currentIndex(), "")
        return self._creator_view.current_doc_page().replace("creator_", "creator:") if page == "creator" else page

    def show_screen(self, name: str) -> bool:
        """Lead to a screen of the tutorials. False when it cannot be (no game yet, a question unanswered)."""
        from PySide6.QtWidgets import QApplication, QDialog

        from .mods_dialog import ModsDialog
        from .settings_dialog import SettingsDialog

        kind, _, page = name.partition(":")
        front = QApplication.activeModalWidget()
        if kind == "settings" and isinstance(front, SettingsDialog):
            return front.show_page(self._SETTINGS_PAGES.get(page, ()))
        if kind == "make" and isinstance(front, ModsDialog):
            front._open_mod_creator()
            return True
        while isinstance(front, QDialog):
            front.reject()
            if front.isVisible():  # something typed there would be lost
                return False
            front = QApplication.activeModalWidget()
        if kind == "settings":
            self._show_settings(self._SETTINGS_PAGES.get(page, ()))
        elif kind in ("mods", "make"):
            self._show_mods_manager(create=kind == "make")
        elif kind == "hub":
            if self._stack.currentIndex() == self._CREATOR_INDEX:
                self._creator_view._on_back_clicked()
            elif self._stack.currentIndex() == self._TABLETOP_INDEX:
                self._tabletop_view._on_hub_clicked()
            else:
                self.show_hub()
        elif kind == "tabletop":
            if self._stack.currentIndex() != self._TABLETOP_INDEX:
                if not self._hub_view._last_game:
                    return False
                self._hub_view._on_resume_last()
        else:
            worlds = self._hub_view.world_paths()
            if not worlds:
                return False
            if kind == "setup":
                self.show_setup(worlds[0])
            else:
                if self._stack.currentIndex() != self._CREATOR_INDEX:
                    self.show_creator_studio(worlds[0])
                self._creator_view.show_page(f"creator_{page}")
        return True

    def _show_diagnostic(self) -> None:
        from .diagnostic_dialog import DiagnosticDialog
        DiagnosticDialog(self).exec()

    def _show_mods_manager(self, _checked: bool = False, *, create: bool = False) -> None:
        """Open the graphical Mods Manager dialog."""
        from .mods_dialog import ModsDialog
        dialog = ModsDialog(self)
        if create:
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0, dialog, dialog._open_mod_creator)
        dialog.exec()

    def update_mod_visibility(self, config=None) -> None:
        """Update mod visibility across active views."""
        from axiom.config import load_config
        from axiom.kernel.loader import is_mod_usable
        cfg = config or load_config()

        if hasattr(self, "_tabletop_view") and hasattr(self._tabletop_view, "update_mod_visibility"):
            self._tabletop_view.update_mod_visibility(cfg)
        if hasattr(self, "_hub_view") and hasattr(self._hub_view, "update_mod_visibility"):
            self._hub_view.update_mod_visibility(cfg)
        if hasattr(self, "_setup_view") and hasattr(self._setup_view, "update_mod_visibility"):
            self._setup_view.update_mod_visibility(cfg)
        if hasattr(self, "_creator_view") and hasattr(self._creator_view, "update_mod_visibility"):
            self._creator_view.update_mod_visibility(cfg)

        help_enabled = is_mod_usable("axiom.help_system", cfg)
        if hasattr(self, "_explain_action"):
            self._explain_action.setVisible(help_enabled)
            self._explain_action.setEnabled(help_enabled)
        if hasattr(self, "_directory_action"):
            self._directory_action.setVisible(help_enabled)
            self._directory_action.setEnabled(help_enabled)
        if hasattr(self, "_tour_action"):
            self._tour_action.setVisible(help_enabled)
            self._tour_action.setEnabled(help_enabled)

    def _open_mods_folder(self) -> None:
        """Open the user mods directory in the system file explorer."""
        from PySide6.QtGui import QDesktopServices
        from PySide6.QtCore import QUrl
        from axiom.kernel.loader import get_user_mods_dir
        mods_dir = get_user_mods_dir()
        mods_dir.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(mods_dir)))

    def _check_first_launch(self) -> None:
        """First launch: choice of the mods (DOC §4.4), then the tutorials."""
        from axiom.config import load_config
        from axiom.kernel.loader import is_mod_usable, is_safe_mode
        from axiom.paths import SETTINGS_FILE
        if SETTINGS_FILE.exists():
            return
        # A first launch speaks the computer's language (the dialog can change it).
        from PySide6.QtCore import QLocale
        from core.localization import SUPPORTED_LANGUAGES, set_language
        language = QLocale.system().name().split("_")[0]
        if language in SUPPORTED_LANGUAGES and language != "en":
            set_language(language)
            self._install_qt_translator(language)
        if not is_safe_mode():
            from .first_mods_dialog import ask_first_mods
            if ask_first_mods(self) == "choose":
                self._show_mods_manager()
        self.retranslate_ui()
        if is_mod_usable("axiom.help_system", load_config()):
            self._show_tutorials()

    def apply_wallpaper_styling(self) -> None:
        """Apply custom wallpaper image background if configured, or revert to standard Catppuccin."""
        from axiom.config import load_config
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
        from pathlib import Path
        
        # Local import to avoid circular dependency
        from main import _DARK_QSS
        
        cfg = load_config()
        wallpaper_path = getattr(cfg, "custom_wallpaper", "")
        app = QApplication.instance()
        
        # Clear any widget-level stylesheets to allow QApplication's styling to cascade
        self.setStyleSheet("")
        self._stack.setStyleSheet("")
        self._hub_view.setStyleSheet("")
        self._creator_view.setStyleSheet("")
        self._tabletop_view.setStyleSheet("")
        self._loading_view.setStyleSheet("")
        self._setup_view.setStyleSheet("")
        
        if wallpaper_path and Path(wallpaper_path).exists():
            posix_path = Path(wallpaper_path).as_posix()
            wallpaper_qss = f"""
                QMainWindow {{
                    background-image: url("{posix_path}");
                    background-position: center;
                    background-repeat: no-repeat;
                    background-attachment: fixed;
                }}
                /* Make main stacked widgets and intermediate views transparent so wallpaper is visible */
                QWidget#HubView, QWidget#CreatorStudioView, QWidget#TabletopView, QWidget#LoadingView, QWidget#SetupView,
                .QWidget, QStackedWidget, QScrollArea, QScrollArea > QWidget, QScrollArea::viewport, QSplitter, QSplitter::handle {{
                    background-color: transparent !important;
                    background: transparent !important;
                }}
                /* Make containers semi-transparent to show wallpaper */
                QFrame, QGroupBox {{
                    background-color: rgba(24, 24, 37, 0.35) !important;
                }}
                QTabWidget::pane {{
                    background-color: rgba(30, 30, 46, 0.35) !important;
                }}
                QListWidget, QListView, QTreeView, QTreeWidget {{
                    background-color: rgba(24, 24, 37, 0.35) !important;
                }}
                QLineEdit, QTextEdit, QPlainTextEdit, QTextBrowser {{
                    background-color: rgba(24, 24, 37, 0.4) !important;
                }}
                QMenuBar {{
                    background-color: rgba(17, 17, 27, 0.4) !important;
                }}
                QStatusBar {{
                    background-color: rgba(24, 24, 37, 0.4) !important;
                }}
                /* Style buttons and selection components with a solid premium deep blue theme */
                QPushButton {{
                    background-color: #172554 !important;
                    color: #ffffff !important;
                    border: 1px solid #89b4fa !important;
                }}
                QPushButton:hover {{
                    background-color: #1e3a8a !important;
                }}
                QPushButton:pressed {{
                    background-color: #0f172a !important;
                }}
                QComboBox {{
                    background-color: #172554 !important;
                    color: #ffffff !important;
                    border: 1px solid #89b4fa !important;
                }}
                QComboBox:hover, QComboBox::drop-down:hover {{
                    background-color: #1e3a8a !important;
                }}
                QSpinBox, QDoubleSpinBox {{
                    background-color: #172554 !important;
                    color: #ffffff !important;
                    border: 1px solid #89b4fa !important;
                }}
                QSlider::handle:horizontal, QSlider::handle:vertical {{
                    background-color: #89b4fa !important;
                    border: 1px solid #172554 !important;
                }}
                QTabBar::tab:selected {{
                    background-color: #172554 !important;
                    color: #ffffff !important;
                    border-bottom: 2px solid #89b4fa !important;
                }}
            """
            app.setStyleSheet(_DARK_QSS + wallpaper_qss)
        else:
            app.setStyleSheet(_DARK_QSS)
