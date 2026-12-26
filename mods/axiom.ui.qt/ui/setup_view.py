"""
ui/setup_view.py

Setup screen for Axiom AI.
Two tabs: a new game (the character, then the questions of the world, on one page) and the
saved games of this world.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, Slot, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTabWidget,
    QVBoxLayout,
    QWidget,
    QCheckBox,
)

from axiom.config import load_config
from core.localization import tr
from .theme import look, save_summary, short_date
from workers.db_worker import DbWorker

if TYPE_CHECKING:
    from .main_window import MainWindow


class SaveStateEditDialog(QDialog):
    """TICKET-028 : édition du `save_state.toml` d'une partie.

    Le texte validé est comparé à l'export d'origine : seules les différences
    sont appliquées, en corrections `manual_edit` (rewind préservé).
    """

    def __init__(self, toml_text: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("edit_save_title"))
        self.setMinimumSize(560, 480)

        layout = QVBoxLayout(self)
        hint = QLabel(tr("edit_save_hint"))
        hint.setWordWrap(True)
        look(hint, "muted")
        layout.addWidget(hint)

        self._editor = QPlainTextEdit()
        self._editor.setPlainText(toml_text)
        from PySide6.QtGui import QFontDatabase
        self._editor.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        layout.addWidget(self._editor)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def get_text(self) -> str:
        return self._editor.toPlainText()


class SetupView(QWidget):
    """Full-screen setup screen for starting or resuming a game."""

    _NEW, _SAVES = 0, 1  # the two tabs

    def __init__(self, main_window: "MainWindow" | None = None, parent=None) -> None:
        super().__init__(parent)
        self._main_window = main_window
        self._db_path: str | None = None
        self._save_id: str | None = None
        self._player_persona: str = ""
        self._all_personas: list[dict] = []
        self._setup_configs: list[dict] = []
        self._setup_widgets: dict[str, QWidget] = {}
        self._pending_import_path: str | None = None
        self._pending_launch: dict | None = None  # contexte du lancement asynchrone (QA-042.6)

        self._setup_ui()

    def _setup_ui(self) -> None:
        from .help_bridge import doc, doc_tab, make_help_button

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 14, 24, 14)
        layout.setSpacing(12)

        header = QHBoxLayout()
        self._back_btn = doc(QPushButton(tr("web_back_home")), "setup.back")
        self._back_btn.clicked.connect(self._on_back_clicked)
        header.addWidget(self._back_btn)
        self._title_label = look(QLabel(tr("web_new_game")), "title")
        self._title_label.setTextFormat(Qt.PlainText)
        header.addWidget(self._title_label)
        self._help_btn = make_help_button("setup", self)
        header.addWidget(self._help_btn)
        header.addStretch()
        layout.addLayout(header)

        self._tabs = QTabWidget()
        self._tabs.setDocumentMode(True)
        self._new_tab = QScrollArea()
        self._setup_new_tab()
        self._tabs.addTab(self._new_tab, tr("web_new_game"))
        doc_tab(self._tabs, self._NEW, "setup.tab_persona")
        self._saves_tab = QWidget()
        self._setup_saves_tab()
        self._tabs.addTab(self._saves_tab, tr("web_saved_games"))
        doc_tab(self._tabs, self._SAVES, "setup.tab_saves")
        self._tabs.currentChanged.connect(self._update_launch_button)
        layout.addWidget(self._tabs, 1)

        footer = QHBoxLayout()
        # TICKET-028 : pas de bouton « Sauvegarder » — la sauvegarde est
        # continue (chaque tour est persisté immédiatement).
        self._continuous_note = look(QLabel(tr("continuous_save_note")), "muted")
        self._continuous_note.setWordWrap(True)
        footer.addWidget(self._continuous_note, 1)
        self._launch_btn = look(doc(QPushButton(tr("web_new_game")), "setup.launch"), "primary")
        self._launch_btn.setMinimumSize(170, 44)
        self._launch_btn.clicked.connect(self._on_launch_clicked)
        footer.addWidget(self._launch_btn)
        layout.addLayout(footer)
        self._update_save_buttons()
        self.update_mod_visibility()

    @Slot()
    def _update_launch_button(self) -> None:
        saves = self._tabs.currentIndex() == self._SAVES
        self._launch_btn.setText(tr("web_continue_game") if saves else tr("launch_session"))
        ready = not saves or bool(self._saves_list.selectedItems())
        self._launch_btn.setEnabled(ready and self._pending_launch is None)

    def update_mod_visibility(self, config=None) -> None:
        """Update visibility of mod-dependent UI elements in SetupView."""
        from axiom.config import load_config
        from axiom.kernel.loader import is_mod_usable

        cfg = config or load_config()
        help_enabled = is_mod_usable("axiom.help_system", cfg)
        if hasattr(self, "_help_btn") and self._help_btn is not None:
            self._help_btn.setVisible(help_enabled)

    def _setup_saves_tab(self) -> None:
        from .help_bridge import doc

        layout = QVBoxLayout(self._saves_tab)

        # Sort saves layout
        sort_layout = QHBoxLayout()
        self._sort_label = QLabel(tr("sort_by"))
        self._sort_combo = doc(QComboBox(), "setup.sort_saves")
        self._sort_combo.addItem(tr("sort_last_updated"), "last_updated")
        self._sort_combo.addItem(tr("sort_creation_date"), "created_at")
        self._sort_combo.currentIndexChanged.connect(self._on_sort_changed)
        sort_layout.addWidget(self._sort_label)
        sort_layout.addWidget(self._sort_combo)
        sort_layout.addStretch()
        self._import_save_btn = doc(QPushButton(tr("import_save")), "setup.import_save")
        self._import_save_btn.clicked.connect(self._on_import_save_clicked)
        sort_layout.addWidget(self._import_save_btn)
        layout.addLayout(sort_layout)

        self._saves_list = doc(QListWidget(), "setup.saves_list")
        self._saves_list.setSelectionMode(QListWidget.ExtendedSelection)
        self._saves_list.itemDoubleClicked.connect(lambda _: self._on_launch_clicked())
        self._saves_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self._saves_list.customContextMenuRequested.connect(self._on_saves_context_menu)
        layout.addWidget(self._saves_list)

        btn_bar = QHBoxLayout()
        self._export_save_btn = doc(QPushButton(tr("export_save")), "setup.export_save")
        self._export_save_btn.clicked.connect(self._on_export_save_clicked)
        btn_bar.addWidget(self._export_save_btn)

        self._duplicate_save_btn = doc(QPushButton(tr("duplicate_save")), "setup.duplicate_save")
        self._duplicate_save_btn.clicked.connect(self._on_duplicate_save_clicked)
        btn_bar.addWidget(self._duplicate_save_btn)

        self._rename_save_btn = doc(QPushButton(tr("rename_save")), "setup.rename_save")
        self._rename_save_btn.clicked.connect(self._on_rename_save_clicked)
        btn_bar.addWidget(self._rename_save_btn)

        self._edit_save_btn = doc(QPushButton(tr("edit_save")), "setup.edit_save")
        self._edit_save_btn.clicked.connect(self._on_edit_save_clicked)
        btn_bar.addWidget(self._edit_save_btn)

        self._del_save_btn = doc(QPushButton(tr("delete_save")), "setup.delete_save")
        look(self._del_save_btn, "danger")
        self._del_save_btn.clicked.connect(self._on_delete_save_clicked)
        btn_bar.addStretch()
        btn_bar.addWidget(self._del_save_btn)
        layout.addLayout(btn_bar)

        self._saves_list.itemSelectionChanged.connect(self._update_save_buttons)

        # Raccourcis clavier
        from PySide6.QtGui import QShortcut, QKeySequence
        
        self._shortcut_select_all = QShortcut(QKeySequence("Ctrl+A"), self._saves_list)
        self._shortcut_select_all.setContext(Qt.WidgetShortcut)
        self._shortcut_select_all.activated.connect(self._saves_list.selectAll)
        
        self._shortcut_delete = QShortcut(QKeySequence("Delete"), self._saves_list)
        self._shortcut_delete.setContext(Qt.WidgetShortcut)
        self._shortcut_delete.activated.connect(self._on_delete_save_clicked)
        
        self._shortcut_ctrl_down = QShortcut(QKeySequence("Ctrl+Down"), self._saves_list)
        self._shortcut_ctrl_down.setContext(Qt.WidgetShortcut)
        self._shortcut_ctrl_down.activated.connect(self._select_next_save)
        
        self._shortcut_ctrl_up = QShortcut(QKeySequence("Ctrl+Up"), self._saves_list)
        self._shortcut_ctrl_up.setContext(Qt.WidgetShortcut)
        self._shortcut_ctrl_up.activated.connect(self._select_prev_save)

    def _selected_save(self) -> dict | None:
        """La save sélectionnée, ou None si la sélection n'est pas unique."""
        items = self._saves_list.selectedItems()
        return items[0].data(Qt.UserRole) if len(items) == 1 else None

    @Slot()
    def _update_save_buttons(self) -> None:
        count = len(self._saves_list.selectedItems())
        for btn in (self._export_save_btn, self._duplicate_save_btn,
                    self._rename_save_btn, self._edit_save_btn):
            btn.setEnabled(count == 1)
        self._del_save_btn.setEnabled(count >= 1)
        self._update_launch_button()

    # --- TICKET-028 : export / import / duplication / édition -----------

    @Slot()
    def _on_export_save_clicked(self) -> None:
        save = self._selected_save()
        if not save:
            return
        from PySide6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getSaveFileName(
            self, tr("export_save"), f"{save['player_name']}.axiomsave",
            "Axiom Save (*.axiomsave)"
        )
        if not path:
            return
        if not path.endswith(".axiomsave"):
            path += ".axiomsave"
        self._db_worker.pack_save_to(save["save_id"], path)

    @Slot(str)
    def _on_save_packed(self, path: str) -> None:
        QMessageBox.information(self, tr("export_save"), tr("save_exported_msg", path=path))

    @Slot()
    def _on_import_save_clicked(self) -> None:
        from PySide6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getOpenFileName(
            self, tr("import_save"), "", "Axiom Save (*.axiomsave)"
        )
        if path:
            self._pending_import_path = path
            self._db_worker.unpack_save_from(path)

    @Slot(dict)
    def _on_save_unpacked(self, info: dict) -> None:
        if info.get("needs_force"):
            # Archive issue d'un autre univers : on demande avant de forcer.
            reply = QMessageBox.question(self, tr("import_save"), tr("save_import_force_q"))
            if reply == QMessageBox.Yes and self._pending_import_path:
                self._db_worker.unpack_save_from(self._pending_import_path, force=True)
            return
        self._pending_import_path = None
        self._db_worker.load_saves_async()
        QMessageBox.information(
            self, tr("import_save"), tr("save_imported_msg", name=info.get("save_id", ""))
        )

    @Slot()
    def _on_duplicate_save_clicked(self) -> None:
        save = self._selected_save()
        if not save:
            return
        from PySide6.QtWidgets import QInputDialog
        name, ok = QInputDialog.getText(
            self, tr("duplicate_save"), tr("duplicate_save_name_q"),
            QLineEdit.Normal, f"{save['player_name']} (2)"
        )
        if not ok or not name.strip():
            return
        self._db_worker.duplicate_save(save["save_id"], name.strip())

    @Slot(dict)
    def _on_save_duplicated(self, info: dict) -> None:
        self._db_worker.load_saves_async()

    @Slot()
    def _on_edit_save_clicked(self) -> None:
        save = self._selected_save()
        if not save:
            return
        self._db_worker.export_save_state(save["save_id"])

    @Slot(str, str)
    def _on_save_state_exported(self, save_id: str, text: str) -> None:
        dialog = SaveStateEditDialog(text, self)
        if dialog.exec() != QDialog.Accepted:
            return
        edited = dialog.get_text()
        if edited != text:
            self._db_worker.apply_save_state_edit(save_id, text, edited)

    @Slot(int)
    def _on_save_edited(self, turn: int) -> None:
        if turn < 0:
            QMessageBox.information(self, tr("edit_save_title"), tr("save_edit_nochange_msg"))
        else:
            QMessageBox.information(self, tr("edit_save_title"), tr("save_edited_msg", turn=turn))

    @Slot(str)
    def _on_save_prepared(self, save_db: str) -> None:
        """La save est resynchronisée : lancement effectif (QA-042.6)."""
        ctx = self._pending_launch
        self._pending_launch = None
        self._update_launch_button()
        if not ctx:
            return
        self._main_window.show_tabletop(
            save_db, ctx["save_id"], player_persona=ctx["persona"]
        )

    @Slot(str)
    def _on_worker_error(self, message: str) -> None:
        # Un lancement en attente ne doit pas laisser le bouton mort.
        self._pending_launch = None
        self._update_launch_button()
        QMessageBox.critical(self, tr("error"), message)

    @Slot()
    def _select_next_save(self) -> None:
        row = self._saves_list.currentRow()
        if row < self._saves_list.count() - 1:
            item = self._saves_list.item(row + 1)
            item.setSelected(True)
            self._saves_list.setCurrentRow(row + 1)

    @Slot()
    def _select_prev_save(self) -> None:
        row = self._saves_list.currentRow()
        if row > 0:
            item = self._saves_list.item(row - 1)
            item.setSelected(True)
            self._saves_list.setCurrentRow(row - 1)

    def _setup_new_tab(self) -> None:
        """The character, then the questions of the world, side by side."""
        from .help_bridge import doc

        self._new_tab.setWidgetResizable(True)
        self._new_tab.setFrameShape(QFrame.Shape.NoFrame)
        page = QWidget()
        self._new_tab.setWidget(page)
        columns = QHBoxLayout(page)
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(16)

        def panel(title: str) -> tuple[QFrame, QLabel, QVBoxLayout]:
            frame = look(QFrame(), "card")
            box = QVBoxLayout(frame)
            box.setContentsMargins(20, 16, 20, 20)
            box.setSpacing(6)
            heading = look(QLabel(tr(title)), "heading")
            box.addWidget(heading)
            box.addSpacing(4)
            columns.addWidget(frame, 1)
            return frame, heading, box

        def field(box: QVBoxLayout, text: str, widget: QWidget) -> QLabel:
            label = QLabel(tr(text))
            box.addWidget(label)
            box.addWidget(widget)
            box.addSpacing(6)
            return label

        _frame, self._character_title, box = panel("web_step_character")
        self._persona_picker = doc(QComboBox(), "setup.persona_list")
        self._persona_picker.activated.connect(self._on_persona_chosen)
        self._select_persona_label = field(box, "web_saved_character", self._persona_picker)
        self._new_player_name = doc(QLineEdit(tr("web_default_name")), "setup.player_name")
        self._new_player_name.setMaxLength(80)
        self._save_name_label = field(box, "save_name", self._new_player_name)
        self._persona_edit = doc(QPlainTextEdit(), "setup.who")
        self._persona_edit.setPlaceholderText(tr("web_character_who_ph"))
        self._persona_edit.setFixedHeight(96)
        self._persona_edit.setTabChangesFocus(True)
        self._persona_label = field(box, "web_character_who", self._persona_edit)
        self._add_persona_btn = look(doc(QPushButton(tr("web_character_save")), "setup.add_persona"), "link")
        self._add_persona_btn.clicked.connect(self._on_keep_persona_clicked)
        box.addWidget(self._add_persona_btn, 0, Qt.AlignLeft)
        box.addSpacing(6)

        self._difficulty_combo = doc(QComboBox(), "setup.difficulty")
        self._fill_modes(companion=False)
        self._difficulty_label = field(box, "difficulty", self._difficulty_combo)
        self._challenge_combo = doc(QComboBox(), "setup.challenge")
        for level in ("easy", "normal", "hard"):
            self._challenge_combo.addItem(tr(f"challenge_{level}"), level)
        self._challenge_combo.setCurrentIndex(max(0, self._challenge_combo.findData(load_config().challenge)))
        self._challenge_label = field(box, "challenge", self._challenge_combo)
        box.addStretch()

        self._story_panel, self._story_title, story = panel("web_step_story")
        self._setup_form = QVBoxLayout()
        self._setup_form.setSpacing(6)
        story.addLayout(self._setup_form)
        story.addStretch()
        self._story_panel.hide()

    def _fill_modes(self, *, companion: bool) -> None:
        chosen = self._difficulty_combo.currentData()
        self._difficulty_combo.clear()
        for mode in ("Normal", "Hardcore", "Companion", "Multiplayer"):
            if mode != "Companion" or companion:
                self._difficulty_combo.addItem(tr(f"web_mode_{mode.lower()}"), mode)
        self._difficulty_combo.setCurrentIndex(max(0, self._difficulty_combo.findData(chosen)))

    def retranslate_ui(self) -> None:
        self._back_btn.setText(tr("web_back_home"))
        self._tabs.setTabText(self._NEW, tr("web_new_game"))
        self._tabs.setTabText(self._SAVES, tr("web_saved_games"))
        self._del_save_btn.setText(tr("delete_save"))
        self._import_save_btn.setText(tr("import_save"))
        self._export_save_btn.setText(tr("export_save"))
        self._duplicate_save_btn.setText(tr("duplicate_save"))
        self._rename_save_btn.setText(tr("rename_save"))
        self._edit_save_btn.setText(tr("edit_save"))
        self._continuous_note.setText(tr("continuous_save_note"))
        self._character_title.setText(tr("web_step_character"))
        self._story_title.setText(tr("web_step_story"))
        self._select_persona_label.setText(tr("web_saved_character"))
        self._persona_picker.setItemText(0, tr("web_character_new"))
        self._save_name_label.setText(tr("save_name"))
        self._persona_label.setText(tr("web_character_who"))
        self._persona_edit.setPlaceholderText(tr("web_character_who_ph"))
        self._add_persona_btn.setText(tr("web_character_save"))
        self._difficulty_label.setText(tr("difficulty"))
        self._challenge_label.setText(tr("challenge"))
        for i in range(self._challenge_combo.count()):
            self._challenge_combo.setItemText(i, tr(f"challenge_{self._challenge_combo.itemData(i)}"))
        for i in range(self._difficulty_combo.count()):
            self._difficulty_combo.setItemText(i, tr(f"web_mode_{self._difficulty_combo.itemData(i).lower()}"))

        # Translate sorting controls
        self._sort_label.setText(tr("sort_by"))
        self._sort_combo.setItemText(0, tr("sort_last_updated"))
        self._sort_combo.setItemText(1, tr("sort_creation_date"))
        self._display_saves()

    def _new_worker(self, db_path: str) -> None:
        """The worker of this world, with what the screen expects from it."""
        self._db_path = db_path
        self._db_worker = DbWorker(db_path)
        self._db_worker.saves_loaded.connect(self._on_saves_loaded)
        self._db_worker.full_universe_loaded.connect(self._on_universe_loaded)
        self._db_worker.error_occurred.connect(self._on_worker_error)
        # TICKET-028 : gestion des saves
        self._db_worker.save_packed.connect(self._on_save_packed)
        self._db_worker.save_unpacked.connect(self._on_save_unpacked)
        self._db_worker.save_duplicated.connect(self._on_save_duplicated)
        self._db_worker.save_state_exported.connect(self._on_save_state_exported)
        self._db_worker.save_edited.connect(self._on_save_edited)
        self._db_worker.save_prepared.connect(self._on_save_prepared)

    def resume(self, db_path: str, save: dict) -> None:
        """Open a game at once ("Continue" on the home page or here)."""
        if self._pending_launch is not None:
            return  # a double click opens it once
        if self._db_path != db_path or getattr(self, "_db_worker", None) is None:
            self._new_worker(db_path)
        self._pending_launch = {"save_id": save["save_id"], "persona": save.get("player_persona", "")}
        self._update_launch_button()
        # Resync (si l'univers a été patché) hors main thread — la recompile
        # in-place peut prendre du temps sur un gros univers (QA-042.6).
        # §7.6 : la save peut vivre dans son propre fichier (storage='separated').
        self._db_worker.prepare_save_for_play(save.get("db_path") or db_path)

    def load_universe(self, db_path: str, *, saves: bool = False) -> None:
        """Show the world ``db_path``: a new game, or its saved games."""
        self._save_id = None
        self._player_persona = ""
        self._all_personas = []
        self._setup_configs = []
        self._pending_launch = None

        # Clear UI
        self._saves_list.clear()
        self._loaded_saves = []
        self._title_label.setText("")
        self._new_player_name.setText(tr("web_default_name"))
        self._persona_edit.clear()
        self._tabs.setCurrentIndex(self._SAVES if saves else self._NEW)
        self._tabs.setTabText(self._SAVES, tr("web_saved_games"))
        self._story_panel.hide()
        while self._setup_form.count():
            child = self._setup_form.takeAt(0)
            if child.widget():
                child.widget().deleteLater()
        self._setup_widgets = {}
        self._update_launch_button()

        # 1. Load Saves
        self._new_worker(db_path)
        self._db_worker.load_saves_async()
        self._db_worker.load_full_universe()

        # 2. Load Global Personas
        from axiom.config import _resolve_global_db_file
        self._global_worker = DbWorker(str(_resolve_global_db_file()))
        self._global_worker.personas_loaded.connect(self._on_personas_loaded)
        self._global_worker.load_global_personas()

    @Slot(list)
    def _on_saves_loaded(self, saves: list[dict]) -> None:
        self._loaded_saves = saves
        self._tabs.setTabText(self._SAVES, f"{tr('web_saved_games')} ({len(saves)})" if saves else tr("web_saved_games"))
        self._display_saves()

    @Slot(int)
    def _on_sort_changed(self, index: int) -> None:
        self._display_saves()

    def _display_saves(self) -> None:
        if not hasattr(self, "_loaded_saves"):
            return
            
        self._saves_list.blockSignals(True)
        # Store selected save_ids to restore selection
        selected_ids = {item.data(Qt.UserRole).get("save_id") for item in self._saves_list.selectedItems()}
        
        self._saves_list.clear()
        
        sort_key = self._sort_combo.currentData() or "last_updated"
        
        if sort_key == "created_at":
            sorted_saves = sorted(
                self._loaded_saves,
                key=lambda s: s.get("created_at") or s.get("last_updated") or "",
                reverse=True
            )
        else:
            sorted_saves = sorted(
                self._loaded_saves,
                key=lambda s: s.get("last_updated") or "",
                reverse=True
            )
            
        for s in sorted_saves:
            shown = {**s, "last_updated": s.get(sort_key) or s.get("last_updated")}
            item = QListWidgetItem(f"{s['player_name']}\n{save_summary(shown)}")
            item.setToolTip(f"{tr('sort_last_updated')}: {short_date(s.get('last_updated'))}\n"
                            f"{tr('sort_creation_date')}: {short_date(s.get('created_at'))}")
            item.setData(Qt.UserRole, s)
            self._saves_list.addItem(item)
            if s.get("save_id") in selected_ids:
                item.setSelected(True)
                
        if not self._saves_list.selectedItems() and self._saves_list.count():
            self._saves_list.setCurrentRow(0)
        self._saves_list.blockSignals(False)
        self._update_save_buttons()

    @Slot(dict)
    def _on_universe_loaded(self, data: dict) -> None:
        from axiom.schema import get_connection
        from axiom.translations import translate_questions, translated_text
        with get_connection(self._db_path) as conn:
            self._title_label.setText(translated_text(conn, "name", data.get("meta", {}).get("universe_name", "")))
            self._setup_configs = translate_questions(conn, data.get("story_setup", []))
        self._build_dynamic_setup()
        self._story_panel.setVisible(bool(self._setup_configs))
        
        # Check Companion support
        meta = data.get("meta", {})
        from axiom.config import load_config
        from axiom.kernel.loader import is_mod_usable
        companion_enabled = (
            meta.get("companion_mode_enabled") == "1" and is_mod_usable("axiom.companion", load_config())
        )
        
        self._fill_modes(companion=companion_enabled)

    def _build_dynamic_setup(self) -> None:
        for config in self._setup_configs:
            sid = config["setup_id"]
            q_text = config["question"]
            stype = config["type"]
            options = config.get("options", [])
            
            widget: QWidget | None = None
            if stype == "text":
                widget = QLineEdit()
                widget.setPlaceholderText(tr("web_answer_ph"))
            elif stype == "single_choice":
                widget = QComboBox()
                widget.addItems(options)
            elif stype == "multi_choice":
                widget = QWidget()
                vbox = QVBoxLayout(widget)
                vbox.setContentsMargins(0, 0, 0, 0)
                max_sel = config.get("max_selections", 1)
                for opt in options:
                    cb = QCheckBox(opt)
                    vbox.addWidget(cb)
                # Note: max_sel enforcement will happen on Launch
            
            if widget:
                question = QLabel(q_text)
                question.setTextFormat(Qt.PlainText)
                question.setWordWrap(True)
                self._setup_form.addWidget(question)
                if stype == "multi_choice":
                    self._setup_form.addWidget(look(QLabel(tr("web_choose_up_to", count=max_sel)), "muted"))
                self._setup_form.addWidget(widget)
                self._setup_form.addSpacing(6)
                self._setup_widgets[sid] = widget

    @Slot(list)
    def _on_personas_loaded(self, personas: list[dict]) -> None:
        self._all_personas = personas
        self._persona_picker.clear()
        self._persona_picker.addItem(tr("web_character_new"), None)
        for p in personas:
            self._persona_picker.addItem(p["name"], p)
        self._persona_picker.setVisible(bool(personas))
        self._select_persona_label.setVisible(bool(personas))

    @Slot(int)
    def _on_persona_chosen(self, index: int) -> None:
        persona = self._persona_picker.itemData(index)
        if persona:
            self._new_player_name.setText(persona["name"])
            self._persona_edit.setPlainText(persona.get("description") or "")

    @Slot()
    def _on_keep_persona_clicked(self) -> None:
        """Keep the character being written, for other games."""
        name = self._new_player_name.text().strip()
        if not name:
            self._new_player_name.setFocus()
            return
        description = self._persona_edit.toPlainText().strip()
        known = next((p for p in self._all_personas if p["name"] == name), None)
        if known:
            known["description"] = description
        else:
            known = {"persona_id": str(uuid.uuid4()), "name": name, "description": description}
            self._all_personas.append(known)
        self._global_worker.save_global_personas(self._all_personas)
        self._on_personas_loaded(self._all_personas)
        self._persona_picker.setCurrentIndex(self._all_personas.index(known) + 1)
        self._main_window.on_status_update(tr("web_character_saved", name=name))

    @Slot()
    def _on_delete_save_clicked(self) -> None:
        items = self._saves_list.selectedItems()
        if not items: return
        
        if len(items) == 1:
            msg = tr("confirm_delete")
        else:
            msg = tr("confirm_delete_many", count=len(items))
            
        reply = QMessageBox.warning(
            self, tr("warning"), msg,
            QMessageBox.Yes | QMessageBox.No
        )
        if reply == QMessageBox.Yes:
            for item in items:
                save = item.data(Qt.UserRole)
                self._db_worker.delete_save(save["save_id"])
                self._loaded_saves = [
                    s for s in getattr(self, "_loaded_saves", []) if s["save_id"] != save["save_id"]
                ]
                row = self._saves_list.row(item)
                self._saves_list.takeItem(row)

    @Slot(object)
    def _on_saves_context_menu(self, position) -> None:
        from PySide6.QtWidgets import QMenu
        from PySide6.QtGui import QAction
        
        items = self._saves_list.selectedItems()
        if not items:
            return
            
        menu = QMenu()
        
        play_action = QAction(tr("play"), self)
        play_action.triggered.connect(self._on_launch_clicked)
        menu.addAction(play_action)
        
        if len(items) == 1:
            rename_action = QAction(tr("rename_save"), self)
            rename_action.triggered.connect(self._on_rename_save_clicked)
            menu.addAction(rename_action)

            duplicate_action = QAction(tr("duplicate_save"), self)
            duplicate_action.triggered.connect(self._on_duplicate_save_clicked)
            menu.addAction(duplicate_action)

            edit_action = QAction(tr("edit_save"), self)
            edit_action.triggered.connect(self._on_edit_save_clicked)
            menu.addAction(edit_action)

            export_action = QAction(tr("export_save"), self)
            export_action.triggered.connect(self._on_export_save_clicked)
            menu.addAction(export_action)

        delete_action = QAction(tr("delete_save"), self)
        delete_action.triggered.connect(self._on_delete_save_clicked)
        menu.addAction(delete_action)
        
        menu.exec(self._saves_list.viewport().mapToGlobal(position))

    @Slot()
    def _on_rename_save_clicked(self) -> None:
        from PySide6.QtWidgets import QInputDialog, QLineEdit
        items = self._saves_list.selectedItems()
        if len(items) != 1:
            return
            
        item = items[0]
        save = item.data(Qt.UserRole)
        current_name = save.get("player_name", "")
        
        new_name, ok = QInputDialog.getText(
            self, tr("rename_save"), tr("save_name"), QLineEdit.Normal, current_name
        )
        if ok and new_name.strip() and new_name.strip() != current_name:
            new_name = new_name.strip()
            self._db_worker.rename_save(save["save_id"], new_name)
            
            # Update the item text dynamically
            save["player_name"] = new_name
            for loaded in getattr(self, "_loaded_saves", []):
                if loaded["save_id"] == save["save_id"]:
                    loaded["player_name"] = new_name
            item.setData(Qt.UserRole, save)
            self._display_saves()

    @Slot()
    def _on_back_clicked(self) -> None:
        self._main_window.show_hub()

    @Slot()
    def _on_launch_clicked(self) -> None:
        # 1. Check if we are resuming
        items = self._saves_list.selectedItems()
        if self._tabs.currentIndex() == self._SAVES:
            if len(items) > 1:
                QMessageBox.warning(self, tr("warning"), tr("choose_one_save"))
            elif items:
                self.resume(self._db_path, items[0].data(Qt.UserRole))
            return

        # 2. Check if we are creating a new game
        name = self._new_player_name.text().strip()
        if not name:
            QMessageBox.warning(self, tr("warning"), tr("enter_character_name"))
            return

        persona = self._persona_edit.toPlainText().strip()

        # Collect setup answers
        answers = {}
        for sid, widget in self._setup_widgets.items():
            config = next(c for c in self._setup_configs if c["setup_id"] == sid)
            if config["type"] == "text":
                answers[sid] = widget.text().strip()
            elif config["type"] == "single_choice":
                answers[sid] = widget.currentText()
            elif config["type"] == "multi_choice":
                selected = []
                # Iterate over checkboxes in the layout
                layout = widget.layout()
                for i in range(layout.count()):
                    cb = layout.itemAt(i).widget()
                    if isinstance(cb, QCheckBox) and cb.isChecked():
                        selected.append(cb.text())
                
                max_sel = config.get("max_selections", 1)
                if len(selected) > max_sel:
                    QMessageBox.warning(self, tr("warning"),
                                        tr("too_many_options", question=config["question"], max=max_sel))
                    return
                answers[sid] = ", ".join(selected)

        diff = self._difficulty_combo.currentData()
        from axiom.config import load_config, save_config
        cfg = load_config()
        if cfg.challenge != self._challenge_combo.currentData():
            cfg.challenge = self._challenge_combo.currentData()
            save_config(cfg)

        # §7.6 : nouvelle partie = save db séparée (définition copiée), l'univers
        # n'est plus touché. La Session joue sur le fichier de la save.
        from axiom.savestore import create_save
        info = create_save(self._db_path, name, diff, player_persona=persona, setup_answers=answers)
        self._main_window.show_tabletop(
            info["db_path"], info["save_id"], player_persona=persona, setup_answers=answers
        )
