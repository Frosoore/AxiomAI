"""
ui/tabletop_view.py

Tabletop screen - the main gameplay interface for Axiom AI.

Coordinates the three sub-panels (ConstantsSidebar, ChatDisplayWidget,
MiniDicoPanel) and owns all worker instances for the active session.

THREADING RULE: No LLM, SQLite, or VectorMemory calls on the main thread.
Every I/O operation is delegated to a worker.  The main thread only
handles signal routing and UI state management.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING
from PySide6.QtCore import QThread, Qt, Signal, Slot, QUrl, QTimer
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
    QSlider,
    QSizePolicy,
    QComboBox,
)

from axiom.multiplayer import PlayerAction
from axiom.turn_contract import TurnResult
from axiom.session import Session

from .checkpoint_dialog import CheckpointDialog
from .constants_sidebar import ConstantsSidebar
from .mini_dico_panel import MiniDicoPanel
from .tabletop_hardcore import HardcoreMixin
from .place_panel import PlacePanel
from .theme import ShortLabel, look
from .turn_changes import ChangesDialog, error_text, told, worth_telling
from .widgets.chat_display import ChatDisplayWidget
from axiom.db_helpers import get_max_turn_id, load_rules_for_session, load_saves, get_current_time
from workers.db_worker import DbWorker
from workers.hardcore_worker import HardcoreWorker
from workers.vector_worker import VectorInitWorker
from axiom.config import load_config, memory_mode_is_living, save_config
from axiom.logger import logger
from axiom.shortcuts import expand, shortcut_of
from core.localization import tr, format_time

if TYPE_CHECKING:
    from .main_window import MainWindow
    from axiom.memory import VectorMemory


def _service(name: str):
    """A service of the process modpack (None when its mod is off)."""
    from axiom.kernel.loader import get_kernel_registry
    return get_kernel_registry().get_service(name)


def _time_service():
    """The `time` service of the axiom.time mod in the process modpack (None if off)."""
    return _service("time")


# A QThread destroyed while it runs aborts the application: those the view has let go of
# are kept here until they end.
_ENDING_WORKERS: list = []


class TabletopView(HardcoreMixin, QWidget):
    """Main gameplay screen: chat, world-state sidebar, and lore reference.

    Owns the Arbitrator, ChroniclerEngine, and VectorMemory for the active
    session.  All I/O is delegated to workers.

    Signals:
        session_loaded():   Emitted when both meta and lore book are finished loading.
        loading_status(str): Progress message during initialisation.

    Args:
        main_window: Reference to MainWindow for navigation and status updates.
        parent:      Optional Qt parent widget.
    """

    session_loaded = Signal()
    loading_status = Signal(str)
    loading_failed = Signal()

    def __init__(self, main_window: "MainWindow" | None = None, parent=None) -> None:
        super().__init__(parent)
        self._main_window = main_window

        self._db_path: str = ""
        self._save_id: str = ""
        self._turn_id: int = 0
        self._current_time: int = 0
        self._last_chronicle_time: int = 0
        # Calendar of the axiom.time mod (None without it: no in-game clock shown).
        self._time_system = None
        self._universe_system_prompt: str = "You are the narrator of this world."
        self._global_lore: str = ""
        self._first_message: str = ""
        self._first_message_shown: bool = False
        self._player_persona: str = ""
        self._setup_answers: dict[str, str] = {}
        self._history: list = []
        self._mode: str = "Normal"
        self._entities: list[dict] = []
        self._lore_book: list[dict] = []
        from axiom.config import load_config, get_default_verbosity
        _init_cfg = load_config()
        self._llm_temperature: float = getattr(_init_cfg, "llm_temperature", getattr(_init_cfg, "universal_temperature", 1.12))
        self._llm_top_p: float = getattr(_init_cfg, "llm_top_p", 1.0)
        self._llm_min_p: float = getattr(_init_cfg, "llm_min_p", getattr(_init_cfg, "universal_min_p", 0.1))
        self._llm_dry_multiplier: float = getattr(_init_cfg, "llm_dry_multiplier", getattr(_init_cfg, "universal_dry_multiplier", 0.8))
        self._llm_verbosity: str = get_default_verbosity()
        self._active_session_name: str = ""
        self._place_name: str = ""
        self._changes: list[dict] = []
        self._arbitrator = None
        self._chronicler = None
        self._vector_memory = None
        self._llm = None
        self._narrative_worker: "NarrativeWorker | None" = None
        self._db_worker: DbWorker | None = None
        self._lore_worker: DbWorker | None = None
        self._vector_init_worker: VectorInitWorker | None = None
        self._hardcore_worker: HardcoreWorker | None = None
        self._image_worker = None
        self._travel = ("", "")  # place chosen on the map: its id, the sentence that goes there
        self._changes_dialog: ChangesDialog | None = None
        self._regen_worker = None
        self._rewind_in_progress: bool = False
        self._edit_rollback_pending_input: str | None = None
        self._sent_text = ""  # given back to the player when the turn fails
        self._session_ready: bool = False
        self._replacing_message: bool = False
        self._canon_busy: bool = False

        # Multiplayer (hotseat) turn accumulation: each player submits an intent
        # in turn; once everyone has, the whole pool resolves as one tick.
        self._pending_intents: dict[str, str] = {}
        self._active_players: list[str] = []

        # Loading state tracking
        self._db_loaded: bool = False
        self._lore_loaded: bool = False
        self._history_loaded: bool = False
        self._vector_loaded: bool = False

        self._setup_ui()

    # ------------------------------------------------------------------
    # Setup
    # ------------------------------------------------------------------

    def _setup_ui(self) -> None:
        """The characters on the left, the story in the middle, the world on the right."""
        from PySide6.QtWidgets import QCheckBox, QFrame, QMenu, QScrollArea, QWidgetAction

        from axiom.session import get_auto_canonize

        from .help_bridge import doc, make_help_button

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)

        # --- What one does every turn, above the story ---
        self._hub_btn = doc(QPushButton(tr("web_back_home")), "tabletop.back")
        self._save_label = look(doc(ShortLabel(tr("no_sessions")), "tabletop.turn_time"), "place")
        self._time_label = look(doc(ShortLabel(), "tabletop.turn_time"), "muted")
        self._turn_label = look(doc(QLabel(tr("turn_fmt", count=0)), "tabletop.turn_time"), "muted")
        for label in (self._save_label, self._time_label):
            label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        # Shown with several players only
        self._active_player_label = QLabel(tr("active_player"))
        self._player_selector = doc(QComboBox(), "tabletop.player_selector")
        self._player_selector.setFixedWidth(120)
        self._player_selector.addItem("player_1")  # Fallback
        self._active_player_label.hide()
        self._player_selector.hide()
        self._undo_btn = doc(QPushButton(tr("web_undo_turn")), "tabletop.undo")
        self._undo_btn.setEnabled(False)
        self._memory_btn = doc(QPushButton(tr("web_memory_btn")), "tabletop.memory")
        self._more_btn = doc(QPushButton(tr("web_more")), "tabletop.more")
        self._help_btn = make_help_button("tabletop", self)

        where = QVBoxLayout()
        where.setSpacing(1)
        when = QHBoxLayout()
        when.setSpacing(10)
        when.addWidget(self._turn_label)
        when.addWidget(self._time_label, 1)
        where.addWidget(self._save_label)
        where.addLayout(when)
        top_bar = QHBoxLayout()
        top_bar.setContentsMargins(14, 10, 14, 10)
        top_bar.setSpacing(8)
        top_bar.addWidget(self._hub_btn)
        top_bar.addSpacing(6)
        top_bar.addLayout(where, 1)
        for widget in (self._active_player_label, self._player_selector, self._undo_btn, self._memory_btn,
                       self._more_btn, self._help_btn):
            top_bar.addWidget(widget)
        for button in (self._hub_btn, self._undo_btn, self._memory_btn, self._more_btn):
            look(button, "small")

        # --- "More": what is wanted once in a while ---
        extras = QWidget()
        rows = QVBoxLayout(extras)
        rows.setContentsMargins(14, 12, 14, 12)
        rows.setSpacing(8)
        length = QHBoxLayout()
        self._verb_label = QLabel(tr("web_reply_length"))
        self._verbosity_status_label = look(QLabel(tr(self._llm_verbosity).capitalize()), "value")
        length.addWidget(self._verb_label, 1)
        length.addWidget(self._verbosity_status_label)
        rows.addLayout(length)
        self._verbosity_slider = doc(QSlider(Qt.Horizontal), "tabletop.verbosity")
        self._verbosity_slider.setRange(0, 2)
        self._verbosity_slider.setPageStep(1)
        self._verbosity_slider.setValue({"short": 0, "balanced": 1, "talkative": 2}.get(self._llm_verbosity, 1))
        self._verbosity_slider.valueChanged.connect(self._on_verbosity_changed)
        rows.addWidget(self._verbosity_slider)
        self._image_btn = doc(QPushButton(tr("web_draw_scene")), "tabletop.image")
        self._image_btn.clicked.connect(self._on_generate_image_clicked)
        self._canonize_btn = doc(QPushButton(tr("web_canonize")), "tabletop.canonize")
        self._canon_auto_check = doc(QCheckBox(tr("web_canon_auto")), "tabletop.canon_auto")
        self._canon_auto_check.setChecked(get_auto_canonize(load_config()))
        self._canon_auto_check.toggled.connect(self._on_canon_auto_toggled)
        self._ending_btn = doc(QPushButton(tr("web_end_story")), "tabletop.ending")
        self._ending_btn.clicked.connect(lambda: self._chat.message_submitted.emit("/ending"))
        for widget in (self._image_btn, self._canonize_btn, self._canon_auto_check, self._ending_btn):
            rows.addWidget(widget)
        self._more_menu = QMenu(self)
        held = QWidgetAction(self._more_menu)
        held.setDefaultWidget(extras)
        self._more_menu.addAction(held)
        self._more_btn.setMenu(self._more_menu)
        for button in (self._image_btn, self._canonize_btn, self._ending_btn):
            button.clicked.connect(self._more_menu.close)

        # --- The three columns ---
        self._sidebar = ConstantsSidebar()
        self._chat = ChatDisplayWidget()
        story = look(QFrame(), "card")
        middle = QVBoxLayout(story)
        middle.setContentsMargins(1, 1, 1, 1)
        middle.setSpacing(0)
        middle.addLayout(top_bar)
        middle.addWidget(look(QFrame(), "line"))
        middle.addWidget(self._chat, 1)

        self._place_panel = PlacePanel()
        self._place_panel.hide()
        self._mini_dico = MiniDicoPanel()
        self._rewind_btn = doc(QPushButton(tr("web_go_back")), "tabletop.rewind")
        world = QWidget()
        column = QVBoxLayout(world)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(12)
        column.addWidget(self._place_panel)
        column.addWidget(self._sidebar.extensions, 1)
        column.addWidget(self._mini_dico)
        column.addWidget(self._rewind_btn)
        column.addStretch()
        right = QScrollArea()
        right.setWidgetResizable(True)
        right.setFrameShape(QFrame.Shape.NoFrame)
        right.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        right.setMinimumWidth(268)
        right.setMaximumWidth(380)
        right.setWidget(world)

        self._splitter = QSplitter(Qt.Horizontal)
        self._splitter.setHandleWidth(12)
        self._splitter.setChildrenCollapsible(False)
        for widget, part in ((self._sidebar, 2), (story, 6), (right, 2)):
            self._splitter.addWidget(widget)
            self._splitter.setStretchFactor(self._splitter.count() - 1, part)
        self._splitter.setSizes([290, 790, 270])
        layout.addWidget(self._splitter, 1)

        # --- Connections ---
        self._rewind_btn.clicked.connect(self._on_rewind_clicked)
        self._undo_btn.clicked.connect(self._on_undo_clicked)
        self._place_panel.travel_requested.connect(self._write_travel)
        self._chat.changes_btn.clicked.connect(self._show_changes)
        self._hub_btn.clicked.connect(self._on_hub_clicked)
        self._canonize_btn.clicked.connect(self._on_canonize_clicked)
        self._memory_btn.clicked.connect(self.open_memory_browser)
        self._chat.message_submitted.connect(self._on_send_message)
        self._chat.variant_requested.connect(self._on_variant_requested)
        self._chat.regenerate_requested.connect(self._on_regenerate_requested)
        self._chat.edit_message_requested.connect(self._on_edit_message_requested)


        # Shortcuts
        from PySide6.QtGui import QShortcut, QKeySequence
        self._undo_shortcut = QShortcut(QKeySequence("Ctrl+Z"), self)
        self._undo_shortcut.activated.connect(self._on_undo_clicked)
        self._redo_shortcut = QShortcut(QKeySequence("Ctrl+Y"), self)
        self._redo_shortcut.activated.connect(self._on_rewind_clicked)

        self.update_mod_visibility()

    @Slot()
    def _on_generate_image_clicked(self) -> None:
        """Trigger an illustration generation for the current scene."""
        from axiom.kernel.loader import is_mod_usable
        from axiom.config import load_config
        cfg = getattr(self, "_config", None) or load_config()
        if not is_mod_usable("axiom.illustrations", cfg):
            return
        if not self._save_id:
            return
        if getattr(self, "_image_worker", None) is not None and self._image_worker.isRunning():
            return

        from axiom.kernel.registry import get_active_registry
        reg = get_active_registry()
        if not reg:
            return
        illus_svc = reg.get_service("illustrations")
        if not illus_svc:
            return

        narrative = ""
        target_turn_id = self._turn_id
        for entry in reversed(self._history):
            if entry.get("event_type") == "narrative_text":
                target_turn_id = entry.get("turn_id", self._turn_id)
                payload = entry.get("payload", {})
                if isinstance(payload, dict):
                    variants = payload.get("variants", [])
                    active = payload.get("active", 0)
                    if variants:
                        narrative = variants[min(active, len(variants) - 1)]
                        break
                elif isinstance(payload, str):
                    narrative = payload
                    break

        if not narrative.strip():
            if hasattr(self, "_main_window") and hasattr(self._main_window, "on_status_update"):
                self._main_window.on_status_update(tr("no_narrative_to_illustrate", default="No scene to illustrate."))
            return

        llm = self._llm
        if llm is None:
            try:
                from axiom.session import resolve_llm_backend
                llm = resolve_llm_backend(cfg)
            except Exception:
                llm = None

        if hasattr(self, "_chat"):
            self._chat.show_image_placeholder()
        if hasattr(self, "_image_btn"):
            self._image_btn.setEnabled(False)
        if hasattr(self, "_main_window") and hasattr(self._main_window, "on_status_update"):
            self._main_window.on_status_update(tr("generating_image", default="Generating illustration..."))

        from workers.image_worker import ImageWorker
        from axiom import paths

        data_root = None
        if hasattr(paths, "_data_root"):
            data_root = paths._data_root()

        from axiom.epoch import get_session_epoch_manager
        captured_save = self._save_id
        captured_epoch = get_session_epoch_manager(captured_save).current
        self._image_worker_context = (captured_save, captured_epoch)

        self._image_worker = ImageWorker(
            illus_svc=illus_svc,
            save_id=captured_save,
            turn_id=target_turn_id,
            narrative_text=narrative,
            cfg=cfg,
            llm=llm,
            data_root=data_root,
        )
        self._image_worker.image_generated.connect(self._on_image_generated)
        self._image_worker.error_occurred.connect(self._on_image_error)
        self._image_worker.start()

    @Slot(object)
    def _on_image_generated(self, image_path: object) -> None:
        """Handle completion of on-demand image generation."""
        if hasattr(self, "_image_btn"):
            self._image_btn.setEnabled(True)
        # Discard stale image if the user switched save or rewound meanwhile.
        ctx = getattr(self, "_image_worker_context", None)
        if ctx is not None:
            from axiom.epoch import get_session_epoch_manager
            cap_save, cap_epoch = ctx
            if cap_save != self._save_id or get_session_epoch_manager(cap_save).current != cap_epoch:
                if hasattr(self, "_chat"):
                    self._chat.clear_image_placeholder()
                return
        if hasattr(self, "_chat"):
            if image_path:
                self._chat.append_image(image_path)
            else:
                self._chat.clear_image_placeholder()
        if hasattr(self, "_main_window") and hasattr(self._main_window, "on_status_update"):
            self._main_window.on_status_update(tr("ready"))

    @Slot(str)
    def _on_image_error(self, message: str) -> None:
        """Handle failure during on-demand image generation."""
        if hasattr(self, "_image_btn"):
            self._image_btn.setEnabled(True)
        if hasattr(self, "_chat"):
            self._chat.clear_image_placeholder()
        if hasattr(self, "_main_window") and hasattr(self._main_window, "on_status_update"):
            self._main_window.on_status_update(f"{tr('error')}: {message}")

    @Slot()
    def _refresh_mod_extensions(self) -> None:
        """Panels and buttons of the mods, for the game as it now stands."""
        self._sidebar.extensions.refresh(self._db_path, self._save_id, self._turn_id, self._is_busy)

    @Slot(list)
    def _refresh_scene(self, snapshots: list[dict]) -> None:
        """The map and what the last turn counted, for the character being played."""
        wanted = self._player_selector.currentData()
        players = [s for s in snapshots if s.get("entity_type") == "player"]
        player = next((s for s in players if s["entity_id"] == wanted), players[0] if players else None)
        if player is not None and self._db_worker is not None:
            self._db_worker.load_scene(self._save_id, player["entity_id"], (player.get("stats") or {}).get("Location") or "")

    @Slot(dict)
    def _on_scene_loaded(self, scene: dict) -> None:
        self._place_panel.show_map(scene["map"])
        self._place_name = next((p["name"] for p in scene["map"]["places"] if p["state"] == "here"), "")
        if self._session_ready:
            self._show_place()
        self._changes = scene["changes"]
        counted = [told(c, player=self._active_session_name) for c in self._changes if worth_telling(c, self._active_session_name)]
        text = tr("changes_turn", changes=" · ".join(counted)) if counted else tr("changes_title")
        button = self._chat.changes_btn
        width = max(200, self._chat.width() - 60)
        button.setText(button.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, width).replace("&", "&&"))
        button.setVisible(bool(self._changes))

    def _show_turn(self) -> None:
        turn = tr("turn_fmt", count=self._turn_id)
        self._turn_label.setText(f"{turn} · {tr('hardcore')}" if self._mode == "Hardcore" else turn)
        self._undo_btn.setEnabled(self._turn_id > 0)

    def _show_place(self) -> None:
        """Where the story is; the name of the character in a world without places."""
        self._save_label.setText(self._place_name or self._active_session_name)

    @Slot()
    def _show_changes(self) -> None:
        if self._is_busy() or not self._changes:
            return
        dialog = ChangesDialog(self._changes, self)
        dialog.counted_changed.connect(
            lambda change_id, counted: self._db_worker.set_change_counted(self._save_id, change_id, counted))
        self._changes_dialog = dialog
        dialog.exec()
        self._changes_dialog = None

    @Slot(str)
    def _on_change_counted(self, refused: str) -> None:
        if refused:
            if self._changes_dialog is not None:
                self._changes_dialog.put_back()
            QMessageBox.information(self, tr("changes_title"), error_text(refused))
        self._db_worker.load_full_game_state(self._save_id)

    @Slot()
    def _on_undo_clicked(self) -> None:
        """One turn back; the action returns to the writing box, to be said otherwise."""
        turn = self._turn_id
        if turn <= 0 or not self._session_ready or self._is_busy():
            return
        if QMessageBox.question(self, tr("web_undo_turn"), tr("web_undo_q")) != QMessageBox.StandardButton.Yes:
            return
        if self._is_busy() or turn != self._turn_id:
            return
        said = next((e.get("payload") for e in self._history
                     if e.get("event_type") == "user_input" and e.get("turn_id") == turn), "")
        text = str(said.get("text", "")) if isinstance(said, dict) else str(said or "")
        if text and not shortcut_of(expand(text)) and self._mode != "Multiplayer":
            self._chat.restore_input(text)
        self._start_rewind(turn - 1)

    def _start_rewind(self, target_turn: int) -> None:
        self._rewind_in_progress = True
        self._chat.set_send_enabled(False)
        self._main_window.on_status_update(f"{tr('rewind')}...")
        self._db_worker.execute_rewind(self._save_id, target_turn)

    @Slot(str)
    def _on_mod_action_done(self, message: str) -> None:
        if message:
            self._main_window.on_status_update(message)
        if self._db_worker is not None and not self._is_busy():
            self._db_worker.load_full_game_state(self._save_id)

    def update_mod_visibility(self, config=None) -> None:
        """Dynamically update visibility of UI elements based on active mods."""
        from axiom.config import load_config
        from axiom.kernel.loader import is_mod_usable
        cfg = config or load_config()

        time_enabled = is_mod_usable("axiom.time", cfg)
        if hasattr(self, "_time_label"):
            self._time_label.setVisible(time_enabled)

        memory_enabled = is_mod_usable("axiom.living_memory", cfg)
        if hasattr(self, "_memory_btn"):
            self._memory_btn.setVisible(memory_enabled)

        turn_enabled = is_mod_usable("axiom.turn", cfg)
        if hasattr(self, "_canonize_btn"):
            self._canonize_btn.setVisible(turn_enabled)
        if hasattr(self, "_canon_auto_check"):
            self._canon_auto_check.setVisible(turn_enabled)

        illus_enabled = is_mod_usable("axiom.illustrations", cfg)
        if hasattr(self, "_image_btn"):
            self._image_btn.setVisible(illus_enabled)
            self._image_btn.setEnabled(illus_enabled)

        help_enabled = is_mod_usable("axiom.help_system", cfg)
        if hasattr(self, "_help_btn"):
            self._help_btn.setVisible(help_enabled)

        if hasattr(self, "_sidebar") and hasattr(self._sidebar, "update_mod_visibility"):
            self._sidebar.update_mod_visibility(cfg)
        if getattr(self, "_save_id", ""):
            self._refresh_mod_extensions()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    @property
    def _active_save_id(self) -> str:
        """Alias for _save_id (backward compatibility)."""
        return self._save_id

    def retranslate_ui(self) -> None:
        """Refresh all UI text for the current language."""
        if not self._db_path:
            self._save_label.setText(tr("no_sessions"))
        else:
            self._show_place()

        self._show_turn()
        self._time_label.setText(self._format_time(self._current_time))
        self._active_player_label.setText(tr("active_player"))
        self._verb_label.setText(tr("web_reply_length"))
        self._verbosity_status_label.setText(tr(self._llm_verbosity).capitalize())
        self._rewind_btn.setText(tr("web_go_back"))
        self._undo_btn.setText(tr("web_undo_turn"))
        self._ending_btn.setText(tr("web_end_story"))
        self._place_panel.retranslate_ui()
        self._more_btn.setText(tr("web_more"))
        self._hub_btn.setText(tr("web_back_home"))
        self._canon_auto_check.setText(tr("web_canon_auto"))
        self._canonize_btn.setText(tr("web_canonize"))
        self._memory_btn.setText(tr("web_memory_btn"))
        if hasattr(self, "_image_btn"):
            self._image_btn.setText(tr("web_draw_scene"))
        # NB: les tooltips (doc intégrée) sont retraduits globalement par
        # ui.help_system.retranslate_tooltips() via MainWindow.retranslate_ui().

        # Sub-widgets
        if hasattr(self._sidebar, "retranslate_ui"): self._sidebar.retranslate_ui()
        if hasattr(self._chat, "retranslate_ui"): self._chat.retranslate_ui()
        if hasattr(self._mini_dico, "retranslate_ui"): self._mini_dico.retranslate_ui()

    def _warn_if_recommended_mods_missing(self, db_path: str, save_id: str) -> None:
        """A new game in a universe that recommends mods the player does not have (DOC §14, D-9)."""
        from axiom.savestore import describe_missing_recommended_mods
        try:
            details = describe_missing_recommended_mods(db_path, save_id)
        except Exception:
            logger.exception("Recommended mods check failed for %s", db_path)
            return
        if details:
            QMessageBox.information(
                self, tr("mods_manager_title"), tr("recommended_mods_warning", details=details)
            )

    def _warn_if_other_modpack(self, db_path: str) -> None:
        """A save opened with another modpack: warn, then let the player go on (DOC §10.3, D15)."""
        from axiom.savestore import check_save_modpack_compatibility, describe_modpack_differences
        try:
            compat = check_save_modpack_compatibility(db_path)
        except Exception:
            logger.exception("Modpack check failed for %s", db_path)
            return
        if not compat["compatible"]:
            QMessageBox.warning(
                self,
                tr("mods_manager_title"),
                tr("modpack_mismatch_warning", details=describe_modpack_differences(compat)),
            )

    def load_session(
        self,
        db_path: str,
        save_id: str,
        player_persona: str = "",
        setup_answers: dict[str, str] | None = None,
    ) -> None:
        """Initialise the tabletop session; constructs workers, never blocks the UI."""
        self._leave_session()
        self._let_go("_db_worker")
        self._db_path = db_path
        self._save_id = save_id
        self._warn_if_other_modpack(db_path)
        self._warn_if_recommended_mods_missing(db_path, save_id)
        # We no longer reset _turn_id and _history to 0/empty here;
        # the DB task load_session_history will provide them.
        self._last_chronicle_time = 0
        self._player_persona = player_persona
        self._setup_answers = setup_answers or {}
        if not self._setup_answers and self._db_path and self._save_id:
            try:
                from axiom.schema import get_connection
                with get_connection(self._db_path) as conn:
                    ans_rows = conn.execute(
                        "SELECT target_entity, payload FROM Event_Log WHERE save_id = ? AND event_type = 'setup_answer' ORDER BY event_id ASC",
                        (self._save_id,),
                    ).fetchall()
                    for ar in ans_rows:
                        qid = ar["target_entity"]
                        try:
                            payload = json.loads(ar["payload"]) if isinstance(ar["payload"], str) and ar["payload"] else dict(ar["payload"] or {})
                        except Exception:
                            payload = {}
                        ans = payload.get("answer", "")
                        if ans:
                            self._setup_answers[qid] = ans
            except Exception:
                pass
        self._global_lore = ""
        self._lore_book = []
        self._first_message_shown = False
        # Multiplayer: never carry a half-filled intent pool across saves/sessions
        # (a failed turn could otherwise make the next save resolve instantly with
        # a previous player's queued action).
        self._pending_intents = {}
        self._active_players = []

        # Synchronise time from DB BEFORE other async loads
        self._resume_turn_id()

        # Reset loading state
        self._db_loaded = False
        self._lore_loaded = False
        self._history_loaded = False
        self._vector_loaded = False
        self._session_ready = False

        # Nothing of the previous game stays on screen.
        self._history = []
        self._chat.rebuild_from_history([])
        self._sidebar.refresh([])
        self._on_scene_loaded({"map": {"here": "", "places": [], "links": []}, "changes": []})
        self._sidebar.refresh_inventory({})
        self._sidebar.refresh_timeline([])

        self._chat.set_send_enabled(False)
        self._save_label.setText(tr("loading_universe"))
        self._undo_btn.setEnabled(False)

        # Start Vector Memory Init (only with the mod that uses it)
        self._vector_memory = None
        if _service("rag") is None:
            self._vector_loaded = True
        else:
            from axiom import paths
            vector_dir = str(paths.get_vector_dir() / self._save_id)
            self._vector_init_worker = VectorInitWorker(vector_dir)
            self._vector_init_worker.ready.connect(self._on_vector_ready)
            self._vector_init_worker.error_occurred.connect(self._on_vector_failed)
            self._vector_init_worker.status_update.connect(self.loading_status.emit)
            self._vector_init_worker.start()

        # Start History Load immediately
        self._db_worker = DbWorker(self._db_path)
        self._db_worker.history_loaded.connect(self._on_history_loaded)
        self._db_worker.universe_meta_loaded.connect(self._on_meta_loaded)
        self._db_worker.stats_loaded.connect(self._sidebar.refresh)
        # Every turn, rewind and variant ends by reading the stats again.
        self._db_worker.stats_loaded.connect(self._refresh_mod_extensions)
        self._db_worker.stats_loaded.connect(self._refresh_scene)
        self._db_worker.scene_loaded.connect(self._on_scene_loaded)
        self._db_worker.change_counted.connect(self._on_change_counted)
        self._db_worker.inventory_loaded.connect(self._sidebar.refresh_inventory)
        self._db_worker.timeline_loaded.connect(self._sidebar.refresh_timeline)
        self._db_worker.entities_loaded.connect(self._on_entities_loaded)
        self._db_worker.lore_book_loaded.connect(self._on_lore_book_loaded)
        self._db_worker.integrity_validated.connect(self._on_integrity_validated)
        self._db_worker.variant_updated.connect(self._refresh_after_variant_switch)
        self._db_worker.rewind_complete.connect(self._on_rewind_done)
        self._db_worker.event_payload_updated.connect(self._on_event_payload_updated)
        self._db_worker.error_occurred.connect(self._on_aux_worker_error)

        
        # Lore, entities, meta AND the history: loading it again here would erase from the
        # screen a first message sent in between.
        self._db_worker.load_full_universe(save_id)
        self._db_worker.load_full_game_state(save_id)

    # ------------------------------------------------------------------
    # Background work belongs to one game
    # ------------------------------------------------------------------

    def _is_busy(self) -> bool:
        """A rewind, a turn or a regeneration is running: nothing else may change the game."""
        return self._rewind_in_progress or any(
            w is not None and w.isRunning() for w in (self._narrative_worker, self._regen_worker)
        )

    def _let_go(self, attr: str) -> None:
        """Stop listening to a worker; it is kept alive until it ends."""
        worker = getattr(self, attr, None)
        setattr(self, attr, None)
        if worker is None:
            return
        worker.blockSignals(True)
        _ENDING_WORKERS[:] = [w for w in _ENDING_WORKERS if w.isRunning()]
        if hasattr(worker, "isRunning") and worker.isRunning():
            _ENDING_WORKERS.append(worker)

    def _leave_session(self) -> None:
        """Drop the turn being written, if any, and stop listening to this game's workers."""
        if self._narrative_worker is not None and self._narrative_worker.isRunning():
            from axiom.epoch import get_session_epoch_manager
            get_session_epoch_manager(self._save_id).bump()  # the engine will not commit it
        for attr in ("_narrative_worker", "_regen_worker", "_image_worker", "_vector_init_worker"):
            self._let_go(attr)
        self._chat.clear_image_placeholder()
        self._rewind_in_progress = False
        self._edit_rollback_pending_input = None

    def _is_stale(self, attr: str) -> bool:
        """True in a slot called by a worker the view has let go of (signal already queued)."""
        sender = self.sender()
        return isinstance(sender, QThread) and sender is not getattr(self, attr, None)

    def reload_llm(self) -> None:
        """Construct a fresh LLM instance from the latest settings.json."""
        if not self._db_path:
            return

        cfg = load_config()
        self._llm_temperature = self._universe_number("llm_temperature") or cfg.llm_temperature
        self._llm_top_p = self._universe_number("llm_top_p") or cfg.llm_top_p
        self._llm_min_p = getattr(cfg, "llm_min_p", getattr(cfg, "universal_min_p", 0.1))
        self._llm_dry_multiplier = getattr(cfg, "llm_dry_multiplier", getattr(cfg, "universal_dry_multiplier", 0.8))

        from axiom.session import resolve_llm_backend
        try:
            self._llm = resolve_llm_backend(cfg)
        except Exception as exc:
            logger.warning("Could not resolve LLM backend in reload_llm: %s", exc)
            self._llm = None
        
        # Update MiniDico's references immediately
        self._mini_dico.configure(
            self._llm, 
            self._vector_memory, 
            self._save_id,
            lore_book=self._lore_book,
            global_lore=self._global_lore,
            temperature=self._llm_temperature,
            top_p=self._llm_top_p,
            db_path=self._db_path,
        )
        # NB: the NarrativeWorker no longer holds an LLM — each turn rebuilds a
        # Session from the current self._llm, so an in-flight worker is left as-is.

    def reload_ui_settings(self) -> None:
        """Update font size and other UI preferences without a full reload."""
        cfg = load_config()
        self._chat.update_font_size(cfg.ui_font_size)
        self.update_mod_visibility(cfg)

    # ------------------------------------------------------------------
    # Slots (Initialisation)
    # ------------------------------------------------------------------

    @Slot(list, int, str)
    def _on_history_loaded(self, history: list, turn_id: int, difficulty: str) -> None:
        """Background history fetch finished; display it and check for 1st msg."""
        self._history = history
        self._turn_id = turn_id
        self._mode = difficulty
        self._history_loaded = True
        self._show_turn()
        
        from axiom import paths
        assets_dir = paths.get_assets_dir() / self._save_id
        self._chat.rebuild_from_history(history, assets_dir=assets_dir)
        self._check_all_loaded()
        
        if hasattr(self, "_edit_rollback_pending_input") and self._edit_rollback_pending_input is not None:
            pending_text = self._edit_rollback_pending_input
            self._edit_rollback_pending_input = None
            self._on_send_message(pending_text)


    def _universe_number(self, key: str) -> float | None:
        """A sampling value chosen by the author of the universe (None: use the settings)."""
        try:
            return float(getattr(self, "_universe_data", {}).get(key) or 0) or None
        except (TypeError, ValueError):
            return None

    @Slot(dict)
    def _on_meta_loaded(self, meta: dict) -> None:
        """Metadata fetch finished; store rules and prompts."""
        self._universe_data = meta
        self._universe_system_prompt = meta.get("system_prompt", "")
        self._global_lore = meta.get("global_lore", "")
        self._first_message = meta.get("first_message", "")
        
        # Load Calendar
        time_svc = _time_service()
        self._time_system = (
            time_svc.time_system_from_meta(meta.get("calendar_config", "{}")) if time_svc else None
        )
        
        # Refresh UI time label with potentially new calendar config
        self._time_label.setText(self._format_time(self._current_time))
        
        cfg = load_config()
        self._llm_temperature = self._universe_number("llm_temperature") or cfg.llm_temperature
        self._llm_top_p = self._universe_number("llm_top_p") or cfg.llm_top_p
        self._llm_min_p = getattr(cfg, "llm_min_p", getattr(cfg, "universal_min_p", 0.1))
        self._llm_dry_multiplier = getattr(cfg, "llm_dry_multiplier", getattr(cfg, "universal_dry_multiplier", 0.8))

        # TICKET-032 : normalise les valeurs historiques stockées localisées
        # (« équilibré »…) — sinon tr() râle et le niveau retombe en défaut.
        from core.localization import canonical_verbosity
        from axiom.config import get_default_verbosity
        # Universe meta wins when set; otherwise Settings → default_verbosity.
        stored = (meta.get("llm_verbosity") or "").strip()
        self._llm_verbosity = canonical_verbosity(stored, default=get_default_verbosity())
        v_idx = {"short": 0, "balanced": 1, "talkative": 2}.get(self._llm_verbosity, 1)
        self._verbosity_slider.setValue(v_idx)
        self._verbosity_status_label.setText(tr(self._llm_verbosity).capitalize())

        # Update Audio Ambiance Initial State
        self._main_window.update_audio_ambiance("exploration")

        self._db_loaded = True
        self._check_all_loaded()

    @Slot(list)
    def _on_lore_book_loaded(self, lore_book: list[dict]) -> None:
        """Lore book fetch finished."""
        self._lore_book = lore_book
        self._lore_loaded = True
        self._check_all_loaded()

    @Slot(list)
    def _on_entities_loaded(self, entities: list[dict]) -> None:
        """Entities fetch finished; populate player selector."""
        self._entities = entities
        self._player_selector.blockSignals(True)
        self._player_selector.clear()
        players = [e for e in entities if e.get("entity_type") == "player"]
        for p in players:
            self._player_selector.addItem(p["name"], p["entity_id"])

        # If no players defined, add a fallback so the UI isn't empty
        if self._player_selector.count() == 0:
            self._player_selector.addItem("Hero", "player_1")

        self._player_selector.blockSignals(False)
        several = self._player_selector.count() > 1
        self._active_player_label.setVisible(several)
        self._player_selector.setVisible(several)

        # Multiplayer: remember the roster of human players so we know when every
        # one of them has queued an intent for the current turn.
        self._active_players = [
            self._player_selector.itemData(i)
            for i in range(self._player_selector.count())
        ]

    @Slot(object)
    def _on_vector_ready(self, vm: "VectorMemory") -> None:
        """Vector memory initialisation finished."""
        if self._is_stale("_vector_init_worker"):
            return
        self._vector_memory = vm
        self._vector_loaded = True
        self._check_all_loaded()

    @Slot(str)
    def _on_vector_failed(self, message: str) -> None:
        """The game is playable without its semantic memory: say it and go on."""
        if self._is_stale("_vector_init_worker"):
            return
        QMessageBox.warning(self, tr("error"), message)
        self._vector_loaded = True
        self._check_all_loaded()

    def _check_all_loaded(self) -> None:
        """Check if all four background fetches are complete."""
        if self._session_ready:  # a mere reload of the history
            self._chat.set_send_enabled(True)
            return
        if self._db_loaded and self._lore_loaded and self._history_loaded and self._vector_loaded:
            # Re-read name from DB path
            # The character's name says which game this is; a file name does not.
            self._active_session_name = self._player_selector.currentText()
            self._show_place()
            self._chat.set_send_enabled(True)

            # Finalize backend objects (LLM)
            cfg = load_config()
            from axiom.session import resolve_llm_backend
            try:
                self._llm = resolve_llm_backend(cfg)
            except Exception as exc:
                logger.warning("Could not resolve LLM backend on session load: %s", exc)
                self._llm = None
            
            # Re-configure MiniDico
            self._mini_dico.configure(
                self._llm, 
                self._vector_memory, 
                self._save_id,
                lore_book=self._lore_book,
                global_lore=self._global_lore,
                temperature=self._llm_temperature,
                top_p=self._llm_top_p,
                db_path=self._db_path,
            )

            # Show first message if history is empty
            if not self._history and self._first_message and not self._first_message_shown:
                self._first_message_shown = True
                self._show_initial_narrative()

            self._session_ready = True
            self.session_loaded.emit()

    def _show_initial_narrative(self) -> None:
        """Display the first variant of the universe's first message."""
        import re
        
        # Handle variants separated by ---VARIANT--- (case-insensitive, optional spaces)
        if not self._first_message:
            return
            
        variants = [v.strip() for v in re.split(r'\s*---VARIANT---\s*', self._first_message, flags=re.IGNORECASE) if v.strip()]
        
        if not variants:
            variants = [self._first_message.strip()]
            
        # Phase 11: Story Setup Tag Replacement (Case-insensitive, all variants)
        if self._setup_answers:
            for i in range(len(variants)):
                v = variants[i]
                for key, val in self._setup_answers.items():
                    # Case-insensitive replacement of @id
                    pattern = re.compile(f"@{re.escape(key)}", re.IGNORECASE)
                    v = pattern.sub(val, v)
                variants[i] = v

        active_idx = 0
        chosen = variants[active_idx]
        
        payload = {
            "active": active_idx,
            "variants": variants
        }
        
        self._chat.append_assistant_separator()
        self._chat.append_token(chosen)
        self._chat.flush_final_buffer()
        self._chat.append_variants_nav(0, active_idx, len(variants), is_latest=True)
        
        # Add to local history (as dict for ChatDisplay)
        self._history.append({
            "turn_id": 0,
            "event_type": "narrative_text",
            "payload": payload
        })
        
        # Persist to Event_Log
        self._db_worker.append_event(
            self._save_id, 0, "narrative_text", "world", payload
        )

    # ------------------------------------------------------------------
    # Slots (Turn Logic)
    # ------------------------------------------------------------------

    @Slot(str, str)
    def _write_travel(self, place_id: str, name: str) -> None:
        if self._is_busy():
            return
        said, typed = tr("web_i_go_to", name=name), self._chat.typed_input()  # what is typed is kept
        if self._travel[1]:
            typed = typed.replace(self._travel[1], "").strip()
        self._travel = (place_id, said)
        self._chat.write_input(f"{typed} {said}" if typed else said)

    @Slot()
    def _on_send_message(self, text: str, replace_turn: int | None = None) -> None:
        """Handle user input: send to Arbitrator, then trigger NarrativeWorker.

        ``replace_turn``: the message replaces the one of that turn, and drops what follows.
        """
        if not text:
            return

        # Multiplayer (hotseat): accumulate one intent per player, resolve once all
        # players have queued. Solo/Companion keep the immediate single-turn path.
        if self._mode == "Multiplayer":
            self._handle_multiplayer_input(text)
            return

        # Rewritten by the player, the action is a journey only while it holds the sentence that says so.
        place_id, said = self._travel
        travel_to = place_id if said and said.rstrip(".。") in text and replace_turn is None else ""
        self._sent_text = text
        self._chat.set_send_enabled(False)

        self._replacing_message = replace_turn is not None
        if replace_turn is not None:
            self._history = [e for e in self._history if e.get("turn_id", 0) < replace_turn]
            self._turn_id = replace_turn - 1
            self._chat.rebuild_from_history(self._history)

        # Advance turn count FIRST (aligning memory turn_id with engine/database turn_id)
        self._turn_id += 1
        self._show_turn()

        self._chat.append_user_message(text, turn_id=self._turn_id)
        self._history.append({
            "turn_id": self._turn_id,
            "event_type": "user_input",
            "payload": text
        })

        # 1. Build the engine Session for this turn (Pilier 1, Étape 7).
        # Session is the single turn machine: it owns the Arbitrator, rebuilds
        # history from the Event_Log, and decides the Companion hero action. It
        # is rebuilt each turn (like the previous per-turn ArbitratorEngine), so
        # its internal turn_id re-anchors on the Event_Log — no desync to track.
        make_session = self._session_maker()

        player_id = self._player_selector.currentData() or "player_1"
        action = PlayerAction(
            player_id=player_id,
            text=text,
            save_id=self._save_id,
            turn_id=self._turn_id,
            universe_system_prompt=self._universe_system_prompt,
            history=self._history,
            temperature=self._llm_temperature,
            top_p=self._llm_top_p,
            verbosity_level=self._llm_verbosity,
            min_p=self._llm_min_p,
            dry_multiplier=self._llm_dry_multiplier,
        )

        from workers.narrative_worker import NarrativeWorker
        self._let_go("_narrative_worker")
        self._narrative_worker = NarrativeWorker(
            make_session,
            action,
            replace_turn=replace_turn,
            travel_to=travel_to,
            temperature=self._llm_temperature,
            top_p=self._llm_top_p,
            verbosity=self._llm_verbosity,
            min_p=self._llm_min_p,
            dry_multiplier=self._llm_dry_multiplier,
        )
        self._narrative_worker.hero_decision_received.connect(self._on_hero_decision)
        self._narrative_worker.token_received.connect(self._chat.append_token)
        self._narrative_worker.turn_complete.connect(self._on_turn_complete)
        self._narrative_worker.error_occurred.connect(self._on_worker_error)
        self._narrative_worker.status_update.connect(self._main_window.on_status_update)
        self._narrative_worker.status_update.connect(self._on_turn_status)
        self._narrative_worker.start()

    def _session_maker(self):
        """How the worker builds the Session, off the main thread (it may contact the AI)."""
        from functools import partial
        return partial(
            Session, self._db_path, self._save_id,
            llm=self._llm, vector_memory=self._vector_memory, mode=self._mode,
        )

    @Slot(str)
    def _on_hero_decision(self, text: str) -> None:
        """Show the companion's action, and keep it for the next rebuild of the chat."""
        if self._is_stale("_narrative_worker"):
            return
        self._chat.append_hero_intent(text, turn_id=self._turn_id)
        self._history.append({"turn_id": self._turn_id, "event_type": "hero_intent", "payload": {"text": text}})

    def _handle_multiplayer_input(self, text: str) -> None:
        """Queue the selected player's intent; resolve once everyone has played."""
        player_id = self._player_selector.currentData() or "player_1"
        player_name = self._player_selector.currentText() or player_id

        # Record / overwrite this player's intent and show it queued in the chat.
        self._pending_intents[player_id] = text
        self._chat.append_player_prep(player_name, text)

        roster = self._active_players or [player_id]
        remaining = [pid for pid in roster if pid not in self._pending_intents]

        if remaining:
            # Invite the next player who hasn't queued yet; keep the input live.
            idx = self._player_selector.findData(remaining[0])
            if idx >= 0:
                self._player_selector.setCurrentIndex(idx)
            self._main_window.on_status_update(
                tr("mp_waiting_for", name=self._player_selector.currentText())
            )
            return

        # Everyone has queued — resolve the whole pool as one simultaneous tick.
        self._resolve_multiplayer_turn()

    def _resolve_multiplayer_turn(self) -> None:
        """Launch a NarrativeWorker that resolves all queued player intents at once."""
        self._chat.set_send_enabled(False)

        self._turn_id += 1
        self._show_turn()

        # Record a combined history entry (the engine also logs each intent
        # individually from the Event_Log when it rebuilds history).
        combined = "\n".join(
            f"{self._player_selector.itemText(self._player_selector.findData(pid)) or pid}: {txt}"
            for pid, txt in self._pending_intents.items()
        )
        self._history.append({
            "turn_id": self._turn_id,
            "event_type": "user_input",
            "payload": combined,
        })

        make_session = self._session_maker()

        from workers.narrative_worker import NarrativeWorker
        self._let_go("_narrative_worker")
        self._narrative_worker = NarrativeWorker(
            make_session,
            None,
            intents=dict(self._pending_intents),
            temperature=self._llm_temperature,
            top_p=self._llm_top_p,
            verbosity=self._llm_verbosity,
            min_p=self._llm_min_p,
            dry_multiplier=self._llm_dry_multiplier,
        )
        self._narrative_worker.token_received.connect(self._chat.append_token)
        self._narrative_worker.turn_complete.connect(self._on_turn_complete)
        self._narrative_worker.error_occurred.connect(self._on_worker_error)
        self._narrative_worker.status_update.connect(self._main_window.on_status_update)
        self._narrative_worker.status_update.connect(self._on_turn_status)
        self._narrative_worker.start()

    @Slot(str)
    def _on_turn_status(self, message: str) -> None:
        """Show the 'generating illustration…' vignette during image generation."""
        from axiom.kernel.loader import is_mod_usable
        from axiom.config import load_config
        cfg = getattr(self, "_config", None) or load_config()
        if not is_mod_usable("axiom.illustrations", cfg):
            return
        from axiom.session import IMAGE_GEN_STATUS
        if message == IMAGE_GEN_STATUS:
            self._chat.show_image_placeholder()

    def _tell_stopped_mods(self) -> None:
        """A mod that stopped on an error is named to the player, once."""
        from axiom.kernel.loader import take_stopped_mods
        names = take_stopped_mods()
        if names:
            text = "\n\n".join(tr("mod_stopped", name=name) for name in names)
            QMessageBox(QMessageBox.Icon.Warning, "Mods", text, QMessageBox.StandardButton.Ok, self).open()

    @Slot(object)
    def _on_turn_complete(self, result: object) -> None:
        """Post-turn cleanup: re-enable UI, refresh stats, refresh the clock.

        The Chronicler is now triggered inside the engine (Session.take_turn),
        not here — this slot only reflects the turn's outcome in the UI.
        """
        if self._is_stale("_narrative_worker"):
            return
        self._travel = ("", "")
        self._tell_stopped_mods()
        # Phase 8 Audit: Force-flush the typewriter buffer once turn logic finishes
        self._chat.flush_final_buffer()

        narrative_text = getattr(result, "narrative_text", "")

        # Phase 11: Advance game time based on LLM decision (computed in the engine).
        # The new absolute in-game time is carried in the result, so we update the
        # clock without a main-thread DB read (App-M3). Fallback to the previous
        # value if an older result lacks the field.
        new_time = getattr(result, "in_game_time", None)
        if new_time is not None:
            self._current_time = new_time
        self._time_label.setText(self._format_time(self._current_time))

        payload = {
            "active": 0,
            "variants": [narrative_text]
        }
        self._history.append({
            "turn_id": self._turn_id,
            "event_type": "narrative_text",
            "payload": payload
        })
        
        # Show generated image if available
        from axiom.kernel.loader import is_mod_usable
        from axiom.config import load_config
        cfg = getattr(self, "_config", None) or load_config()
        if is_mod_usable("axiom.illustrations", cfg):
            image_path = getattr(result, "image_path", None)
            if image_path:
                self._chat.append_image(image_path)
            else:
                self._chat.clear_image_placeholder()
        else:
            self._chat.clear_image_placeholder()

        # Show variant navigation (Regenerate button)
        self._chat.append_variants_nav(self._turn_id, 0, 1, is_latest=True)

        # Update Audio Ambiance
        game_state_tag = getattr(result, "game_state_tag", "exploration")
        self._main_window.update_audio_ambiance(game_state_tag)

        rejected = getattr(result, "rejected_changes", [])
        if rejected:
            n = len(rejected)
            self._main_window._status_bar.showMessage(
                f"[{n} {tr('actions').lower()} {tr('warning').lower()}]",
                4000,
            )

        if self._check_for_player_death(result):
            return
        self._show_turn()

        # Multiplayer: the pool resolved, clear it for the next round and hand the
        # baton back to the first player.
        if self._mode == "Multiplayer":
            self._pending_intents.clear()
            if self._player_selector.count() > 0:
                self._player_selector.setCurrentIndex(0)

        self._chat.set_send_enabled(True)

        # Rebuild chat from history to clean up any malformed JSON streaming leaks
        from axiom import paths
        assets_dir = paths.get_assets_dir() / self._save_id
        self._chat.rebuild_from_history(self._history, assets_dir=assets_dir)

        # Force a DB sync of the sidebar
        self._db_worker.load_full_game_state(self._save_id)
        # Living memory and « Canon auto » run in Session's post-turn pipeline.

    @Slot(int, int)
    def _on_variant_requested(self, turn_id: int, variant_index: int) -> None:
        """Switch the active narrative variant in the DB and rebuild chat."""
        if self._is_busy():
            return
        self._chat.set_send_enabled(False)
        self._db_worker.switch_narrative_variant(self._save_id, turn_id, variant_index)
        # On completion, _refresh_after_variant_switch will be called

    @Slot()
    def _refresh_after_variant_switch(self) -> None:
        """Reload history and rebuild display after a variant switch."""
        if self._is_stale("_regen_worker"):
            return
        self._db_worker.load_session_history(self._save_id)

    @Slot(int)
    def _on_regenerate_requested(self, turn_id: int) -> None:
        """Generate a new alternative response for an existing turn."""
        if not self._history or not self._db_path:
            return
            
        if turn_id <= 0 or self._is_busy():
            return
        self._chat.set_send_enabled(False)
        self._main_window.on_status_update(tr("generating"))
        
        # 1. Fetch the user action for this turn from history (Event-sourced format)
        user_action_text = ""
        hero_action_text = ""
        sub_history = []
        
        # Search for the user input (or hero_intent in Companion mode) that triggered this turn
        for event in self._history:
            if event.get("turn_id") == turn_id:
                etype = event.get("event_type")
                payload = event.get("payload", "")
                txt = payload.get("text", str(payload)) if isinstance(payload, dict) else str(payload)
                if etype == "user_input" and not user_action_text:
                    user_action_text = txt
                elif etype == "hero_intent" and not hero_action_text:
                    hero_action_text = txt
            
            # Sub-history is everything BEFORE this turn
            if event.get("turn_id") < turn_id:
                sub_history.append(event)
                 
        if not user_action_text:
            user_action_text = hero_action_text or "..." 

        # 2. Run a special regenerate worker
        from workers.regenerate_worker import RegenerateWorker
        
        player_id = self._player_selector.currentData() or "player_1"
        action = PlayerAction(
            player_id=player_id, 
            text=user_action_text,
            save_id=self._save_id,
            turn_id=turn_id,
            universe_system_prompt=self._universe_system_prompt,
            history=sub_history,
            temperature=self._llm_temperature,
            top_p=self._llm_top_p,
            verbosity_level=self._llm_verbosity,
            min_p=self._llm_min_p,
            dry_multiplier=self._llm_dry_multiplier,
        )

        self._let_go("_regen_worker")
        self._regen_worker = RegenerateWorker(
            llm=self._llm,
            db_path=self._db_path,
            save_id=self._save_id,
            turn_id=turn_id,
            history=sub_history,
            system_prompt=self._universe_system_prompt,
            user_message=action.text,
            temperature=self._llm_temperature + 0.1,
            top_p=self._llm_top_p,
            verbosity_level=self._llm_verbosity,
            min_p=self._llm_min_p,
            dry_multiplier=self._llm_dry_multiplier,
        )
        self._regen_worker.token_received.connect(self._chat.append_token)
        self._regen_worker.regenerate_complete.connect(self._refresh_after_variant_switch)
        self._regen_worker.error_occurred.connect(self._on_aux_worker_error)
        self._regen_worker.start()

    @Slot(str, int)
    def _on_edit_message_requested(self, event_type: str, turn_id: int) -> None:
        """Handle editing a message from the history."""
        if not self._db_path or not self._history or self._is_busy():
            return

        # Find the event in the history list
        message_event = None
        for event in self._history:
            if event.get("event_type") == event_type and event.get("turn_id") == turn_id:
                message_event = event
                break

        if not message_event:
            return

        # Extract current text
        payload = message_event.get("payload", "")
        current_text = ""
        if isinstance(payload, dict):
            if "variants" in payload and "active" in payload:
                variants = payload.get("variants") or [""]
                active = payload.get("active", 0)
                if 0 <= active < len(variants):
                    current_text = variants[active]
                else:
                    current_text = payload.get("text", "")
            else:
                current_text = payload.get("text", "")
        else:
            current_text = str(payload)

        # Open the multi-line input dialog
        from PySide6.QtWidgets import QInputDialog
        dialog_title = tr("edit")
        dialog_prompt = f"{tr('edit')} :"
        
        new_text, ok = QInputDialog.getMultiLineText(
            self,
            dialog_title,
            dialog_prompt,
            current_text
        )

        if not ok or new_text.strip() == current_text.strip():
            return

        new_text = new_text.strip()

        # Handle user input edit (reverts and regenerates)
        if event_type == "user_input":
            if turn_id is None or int(turn_id) <= 0:
                return
            if self._mode != "Multiplayer":
                self._on_send_message(new_text, replace_turn=int(turn_id))
                return
            self._rewind_in_progress = True
            self._edit_rollback_pending_input = new_text
            self._edit_rollback_target_turn = int(turn_id) - 1
            
            self._chat.set_send_enabled(False)
            self._main_window.on_status_update(f"{tr('rewind')}...")
            self._db_worker.execute_rewind(self._save_id, int(turn_id) - 1)

        # Handle AI message edit (only updates data/memory, no turn reload)
        else:
            # Construct the new payload
            if isinstance(payload, dict):
                new_payload = dict(payload)
                if "variants" in payload and "active" in payload:
                    variants = list(payload["variants"])
                    active = payload["active"]
                    if 0 <= active < len(variants):
                        variants[active] = new_text
                        new_payload["variants"] = variants
                    else:
                        new_payload["text"] = new_text
                else:
                    new_payload["text"] = new_text
            else:
                new_payload = {"text": new_text}

            self._chat.set_send_enabled(False)
            self._main_window.on_status_update(f"{tr('edit')}...")
            
            # Start database update
            self._db_worker.update_event_payload(self._save_id, turn_id, event_type, new_payload)

    @Slot(bool)
    def _on_event_payload_updated(self, success: bool) -> None:
        """Handle completion of the AI message edit payload update."""
        self._db_worker.load_session_history(self._save_id)
        self._chat.set_send_enabled(True)
        self._main_window.on_status_update(tr("ready"))

    # ------------------------------------------------------------------
    # Slots (Toolbar)

    # ------------------------------------------------------------------

    @Slot()
    def _on_rewind_clicked(self) -> None:
        """Open CheckpointDialog and trigger RewindWorker."""
        if self._is_busy() or getattr(self, "_loading_checkpoints", False):
            return
        self._loading_checkpoints = True
        # Connect BEFORE launching background task so fast completions are never missed.
        try:
            self._db_worker.checkpoints_loaded.disconnect(self._show_rewind_dialog)
        except (RuntimeError, TypeError):
            pass
        self._db_worker.checkpoints_loaded.connect(self._show_rewind_dialog)
        self._db_worker.load_checkpoints(self._save_id)

    @Slot(list)
    def _show_rewind_dialog(self, turn_ids: list[int]) -> None:
        """Open the dialog now that turn IDs are fetched."""
        self._loading_checkpoints = False
        try:
            self._db_worker.checkpoints_loaded.disconnect(self._show_rewind_dialog)
        except (RuntimeError, TypeError):
            pass
        
        if not turn_ids:
            QMessageBox.information(self, tr("rewind"), tr("no_checkpoints"))
            return

        # The first action of a turn is the player's; the others come from mods.
        actions = {e.get("turn_id"): (e.get("payload") or {}) for e in reversed(self._history)
                   if e.get("event_type") == "user_input"}
        labels = {t: str(p.get("text", "")) if isinstance(p, dict) else str(p) for t, p in actions.items()}
        dialog = CheckpointDialog(turn_ids, parent=self, labels=labels)
        if dialog.exec() == QDialog.Accepted:
            target_id = dialog.selected_turn_id()
            if target_id is not None and not self._is_busy():
                self._start_rewind(target_id)

    @Slot(dict)
    def _on_rewind_done(self, summary: dict) -> None:
        """Called when the engine rewind completes.

        The engine path (CheckpointManager.rewind, shared with Session.rewind)
        already bumped the epoch, made the auto-backup and rolled back the
        semantic memory after its SQL commit: nothing to roll back here.
        """
        if summary.get("external_failures"):
            QMessageBox.warning(
                self, tr("error"),
                "Some memory stores could not be rewound (see the log).",
            )
        if summary.get("backup_failed"):
            QMessageBox.warning(self, tr("error"), tr("rewind_backup_failed"))
        self._finalize_rewind()

    def _finalize_rewind(self) -> None:
        """Reload state and restore UI interaction after database + vector rollback."""
        self._rewind_in_progress = False
        if self._arbitrator is not None:
            self._arbitrator.invalidate_stats_cache()
        self._resume_turn_id()
        self._db_worker.load_session_history(self._save_id)
        self._db_worker.load_stats(self._save_id)
        if hasattr(self._db_worker, "load_full_game_state"):
            self._db_worker.load_full_game_state(self._save_id)
        self._chat.set_send_enabled(True)
        self._main_window.on_status_update(tr("ready"))

    @Slot()
    def _on_hub_clicked(self) -> None:
        """Stop all workers and return to HubView."""
        if self._narrative_worker is not None and self._narrative_worker.isRunning() and self._mode != "Multiplayer":
            self._chat.restore_input(self._sent_text)  # the turn is dropped, not what was typed
        self._chat.set_send_enabled(False)
        self._leave_session()
        self._main_window.show_hub()

    # ------------------------------------------------------------------
    # TICKET-030 : canonisation de l'histoire vers l'univers
    # ------------------------------------------------------------------

    def _recent_narrative(self, max_entries: int = 8) -> str:
        """Le transcript des derniers échanges (joueur + narrateur)."""
        lines: list[str] = []
        for entry in self._history[-max_entries:]:
            payload = entry.get("payload", {})
            if not isinstance(payload, dict):
                payload = {"text": str(payload), "variants": [str(payload)], "active": 0}
            if entry.get("event_type") == "user_input":
                lines.append(f"PLAYER: {payload.get('text', '')}")
            elif entry.get("event_type") == "narrative_text":
                variants = payload.get("variants", [])
                active = payload.get("active", 0)
                if variants:
                    lines.append(f"NARRATOR: {variants[min(active, len(variants) - 1)]}")
        return "\n\n".join(lines)

    @Slot()
    def _on_canonize_clicked(self) -> None:
        """Canonisation ponctuelle : extraction LLM puis diff texte à valider."""
        if self._canon_busy:
            return
        text = self._recent_narrative()
        if not text.strip():
            return
        self._canon_busy = True
        self._canonize_btn.setEnabled(False)
        self._main_window.on_status_update(tr("canonize_running"))
        self._canon_save_db = self._db_path
        self._canon_worker = DbWorker(self._db_path)
        self._canon_worker.story_canonized.connect(self._on_story_canonized)
        self._canon_worker.error_occurred.connect(self._on_canon_error)
        self._canon_worker.generation_cancelled.connect(self._on_canon_cancelled)
        self._canon_worker.status_update.connect(self._main_window.on_status_update)
        self._canon_worker.canonize_story(text, preview=True)

    @Slot(str)
    def _on_canon_cancelled(self, _msg: str) -> None:
        self._canon_busy = False
        self._canonize_btn.setEnabled(True)
        self._main_window.on_status_update(tr("generation_cancelled"))

    def _on_canon_auto_toggled(self, checked: bool) -> None:
        from axiom.session import set_auto_canonize
        cfg = load_config()
        set_auto_canonize(cfg, checked)
        save_config(cfg)

    # ------------------------------------------------------------------
    # Living memory (distillation runs in Session's post-turn pipeline)
    # ------------------------------------------------------------------

    def open_memory_browser(self) -> None:
        """Open the read-only memory browser on the current session.

        Shows the distilled beliefs (with trend) and facts for this save, bounded
        by the current turn. Read-only, so it works even outside living mode (an
        old save may already hold memory to inspect).
        """
        if _service("living_memory") is None:  # the browser is the axiom.living_memory mod's
            return
        from mods.axiom.living_memory.ui.memory_browser import MemoryBrowserDialog
        MemoryBrowserDialog(self._db_path, self._save_id, self._turn_id, self).exec()

    def extract_facts_now(self) -> None:
        """Manual trigger (the settings 'extract now' button).

        Distils the buffered turns immediately and resets the counter. Only acts
        in living mode with an active session; otherwise it is a silent no-op.
        """
        if not self._db_path or not self._save_id:
            return
        cfg = load_config()
        if not memory_mode_is_living(cfg):
            return
        memory = _service("living_memory")
        if memory is None:
            return
        import threading
        db_path, save_id, turn_id, fallback_llm = self._db_path, self._save_id, self._turn_id, self._llm

        def _bg_extract() -> None:
            try:
                memory.extract_now(
                    db_path, save_id, turn_id, llm=None, fallback_llm=fallback_llm, force_catchup=True
                )
            except Exception as exc:
                logger.warning("Manual living-memory extraction failed: %s", exc)

        threading.Thread(target=_bg_extract, name="axiom-extract-facts-now", daemon=True).start()

    @Slot(dict)
    def _on_story_canonized(self, info: dict) -> None:
        self._canon_busy = False
        self._canonize_btn.setEnabled(True)
        counts = info.get("counts", {})
        summary = tr("canon_counts", entities=counts.get("entities", 0),
                     lore=counts.get("lore", 0))
        if info.get("applied"):  # mode auto : déjà appliqué + save resynchronisée
            self._main_window.on_status_update(f"{tr('canon_applied_msg')} {summary}")
            return
        if not info.get("diffs"):
            self._main_window.on_status_update(tr("canon_none_msg"))
            return
        from .widgets.diff_preview_dialog import DiffPreviewDialog
        dialog = DiffPreviewDialog(info["diffs"], self, title=tr("canonize_btn"))
        if dialog.exec() != QDialog.Accepted:
            from workers.db_tasks import discard_staged_source
            discard_staged_source(info["staged_dir"])
            self._main_window.on_status_update(tr("ready"))
            return
        # Application sur l'UNIVERS (pas la save) + resync de la save en cours.
        self._canon_apply_worker = DbWorker(info["universe_db"])
        self._canon_apply_worker.staged_applied.connect(
            lambda: self._main_window.on_status_update(f"{tr('canon_applied_msg')} {summary}"))
        self._canon_apply_worker.error_occurred.connect(self._on_canon_error)
        self._canon_apply_worker.apply_staged(
            info["staged_dir"], info["src_dir"], save_db=self._canon_save_db)

    @Slot(str)
    def _on_canon_error(self, message: str) -> None:
        self._canon_busy = False
        self._canonize_btn.setEnabled(True)
        QMessageBox.warning(self, tr("canonize_btn"), message)

    # ------------------------------------------------------------------
    # Error Handling
    # ------------------------------------------------------------------

    @Slot(str)
    def _on_aux_worker_error(self, message: str) -> None:
        """Display non-turn (DB / regenerate) background errors without popping committed history (H4)."""
        if self._is_stale("_regen_worker"):
            return
        if not self._session_ready:  # the loading screen has no other way out
            self._leave_session()
            self._db_worker.blockSignals(True)  # one message, not one per failed query
            QMessageBox.critical(self, tr("error"), message)
            self.loading_failed.emit()
            return
        self._rewind_in_progress = False
        self._loading_checkpoints = False
        self._edit_rollback_pending_input = None
        self._edit_rollback_target_turn = None
        self._chat.set_send_enabled(True)
        if hasattr(self, "_main_window") and hasattr(self._main_window, "on_status_update"):
            self._main_window.on_status_update(tr("error") + ": " + message)

    @Slot(str)
    def _on_worker_error(self, message: str) -> None:
        """Display background turn error to the user and roll back optimistic turn UI."""
        if self._is_stale("_narrative_worker"):
            return
        self._chat.set_send_enabled(True)
        # A failed turn must not leave queued multiplayer intents behind, or the
        # next attempt (or next save) would resolve with stale actions.
        if self._mode == "Multiplayer":
            self._pending_intents.clear()
            if self._player_selector.count() > 0:
                self._player_selector.setCurrentIndex(0)

        # Roll back UI state that was advanced optimistically for this failed turn
        self._history = [e for e in self._history if e.get("turn_id") != self._turn_id]
        self._turn_id = max(0, self._turn_id - 1)
        self._show_turn()
        from axiom import paths
        assets_dir = (paths.get_assets_dir() / self._save_id) if self._save_id else None
        self._chat.rebuild_from_history(self._history, assets_dir=assets_dir)
        if self._replacing_message:  # the engine put the game back: so does the screen
            self._db_worker.load_session_history(self._save_id)

        self._main_window.on_status_update(tr("error") + ": " + message)
        self._tell_stopped_mods()

        if self._mode != "Multiplayer":
            self._chat.restore_input(self._sent_text)
        if self._narrative_worker is not None and self._narrative_worker.travel_refused:
            self._travel = ("", "")  # the same text can be sent again, as an ordinary action
            QMessageBox.information(self, tr("tab_map"), message)
            return
        QMessageBox.critical(self, tr("error"), message)

    @Slot(bool)
    def _on_integrity_validated(self, ok: bool) -> None:
        if not ok:
            QMessageBox.warning(self, tr("integrity_warning"), tr("integrity_mismatch"))

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @Slot(int)
    def _on_verbosity_changed(self, value: int) -> None:
        """Update verbosity level and save to DB."""
        from axiom.config import get_default_verbosity
        v_map = {0: "short", 1: "balanced", 2: "talkative"}
        self._llm_verbosity = v_map.get(value, get_default_verbosity())
        self._verbosity_status_label.setText(tr(self._llm_verbosity).capitalize())
        
        # Persist to universe meta
        meta = {"llm_verbosity": self._llm_verbosity}
        self._db_worker.save_universe_meta(meta)

    def _resume_turn_id(self) -> None:
        """Read the highest existing turn_id from Event_Log to resume saves."""
        turn_id = get_max_turn_id(self._db_path, self._save_id)
        self._turn_id = max(0, int(turn_id or 0))
        self._show_turn()

        current_time = get_current_time(self._db_path, self._save_id)
        self._time_label.setText(self._format_time(current_time))
        self._current_time = current_time
        self._last_chronicle_time = current_time

    def _format_time(self, total_minutes: int) -> str:
        """Format total minutes into localized custom calendar string ("" without axiom.time)."""
        if self._time_system is None:
            return ""
        return format_time(self._time_system, total_minutes)
