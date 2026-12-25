"""
ui/setup_view.py

Setup screen for Axiom AI.
Replaces the old SessionLobbyDialog with a full-screen 3-tab experience:
1. Saves (Resume existing)
2. Persona (Global character templates)
3. Setup (Dynamic world-specific initialization)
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
    QFormLayout,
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
from workers.db_worker import DbWorker

if TYPE_CHECKING:
    from .main_window import MainWindow


class PersonaCreationDialog(QDialog):
    """Dialog to create a new global persona."""
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("create_persona_title"))
        self.setMinimumWidth(400)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText(tr("persona_name_placeholder"))
        form.addRow(tr("name"), self.name_edit)

        self.desc_edit = QPlainTextEdit()
        self.desc_edit.setPlaceholderText(tr("persona_desc_placeholder"))
        form.addRow(tr("description"), self.desc_edit)
        
        layout.addLayout(form)
        
        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def get_data(self) -> tuple[str, str]:
        return self.name_edit.text().strip(), self.desc_edit.toPlainText().strip()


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
        hint.setStyleSheet("color: #888;")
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
        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        # Header
        header = QHBoxLayout()
        self._title_label = QLabel(tr("session_lobby"))
        self._title_label.setStyleSheet("font-size: 24px; font-weight: bold;")
        header.addWidget(self._title_label)
        header.addStretch()
        
        from .help_bridge import doc, doc_tab, make_help_button

        self._back_btn = doc(QPushButton(tr("hub")), "setup.back")
        self._back_btn.clicked.connect(self._on_back_clicked)
        header.addWidget(self._back_btn)
        self._help_btn = make_help_button("setup", self)
        header.addWidget(self._help_btn)
        layout.addLayout(header)

        self._tabs = QTabWidget()

        # Tab 1: Saves
        self._saves_tab = QWidget()
        self._setup_saves_tab()
        self._tabs.addTab(self._saves_tab, tr("resume_save"))
        doc_tab(self._tabs, 0, "setup.tab_saves")

        # Tab 2: Persona
        self._persona_tab = QWidget()
        self._setup_persona_tab()
        self._tabs.addTab(self._persona_tab, tr("tab_persona"))
        doc_tab(self._tabs, 1, "setup.tab_persona")

        # Tab 3: Story Setup
        self._setup_tab = QWidget()
        self._setup_story_setup_tab()
        self._tabs.addTab(self._setup_tab, tr("tab_setup"))
        doc_tab(self._tabs, 2, "setup.tab_story")

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self._tabs)
        layout.addWidget(scroll)

        # Bottom Launch Button
        self._launch_btn = doc(QPushButton(tr("launch_session")), "setup.launch")
        self._launch_btn.setFixedHeight(50)
        self._launch_btn.setStyleSheet("font-weight: bold; font-size: 16px; background-color: #2E7D32;")
        self._launch_btn.clicked.connect(self._on_launch_clicked)
        layout.addWidget(self._launch_btn)
        self.update_mod_visibility()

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
        layout.addLayout(sort_layout)

        self._saves_list = doc(QListWidget(), "setup.saves_list")
        self._saves_list.setStyleSheet("font-size: 14px;")
        self._saves_list.setSelectionMode(QListWidget.ExtendedSelection)
        self._saves_list.itemDoubleClicked.connect(lambda _: self._on_launch_clicked())
        self._saves_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self._saves_list.customContextMenuRequested.connect(self._on_saves_context_menu)
        layout.addWidget(self._saves_list)

        # TICKET-028 : pas de bouton « Sauvegarder » — la sauvegarde est
        # continue (chaque tour est persisté immédiatement).
        self._continuous_note = QLabel(tr("continuous_save_note"))
        self._continuous_note.setWordWrap(True)
        self._continuous_note.setStyleSheet("color: #888; font-size: 12px;")
        layout.addWidget(self._continuous_note)

        btn_bar = QHBoxLayout()
        self._import_save_btn = doc(QPushButton(tr("import_save")), "setup.import_save")
        self._import_save_btn.clicked.connect(self._on_import_save_clicked)
        btn_bar.addWidget(self._import_save_btn)
        btn_bar.addStretch()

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
        self._del_save_btn.setStyleSheet("color: #FF4B4B;")
        self._del_save_btn.clicked.connect(self._on_delete_save_clicked)
        btn_bar.addWidget(self._del_save_btn)
        layout.addLayout(btn_bar)

        self._saves_list.itemSelectionChanged.connect(self._update_save_buttons)
        self._update_save_buttons()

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
            QLineEdit.Normal, f"{save['player_name']} (fork)"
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
        self._launch_btn.setEnabled(True)
        if not ctx:
            return
        self._main_window.show_tabletop(
            save_db, ctx["save_id"], player_persona=ctx["persona"]
        )

    @Slot(str)
    def _on_worker_error(self, message: str) -> None:
        # Un lancement en attente ne doit pas laisser le bouton mort.
        self._pending_launch = None
        self._launch_btn.setEnabled(True)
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

    def _setup_persona_tab(self) -> None:
        from .help_bridge import doc

        layout = QVBoxLayout(self._persona_tab)

        # Character Metadata
        form = QFormLayout()
        self._new_player_name = doc(QLineEdit(tr("hero")), "setup.player_name")
        self._save_name_label = QLabel(tr("save_name"))
        form.addRow(self._save_name_label, self._new_player_name)

        from axiom.config import load_config
        from axiom.kernel.loader import is_mod_usable
        self._difficulty_combo = doc(QComboBox(), "setup.difficulty")
        self._difficulty_combo.addItem(tr("normal"), "Normal")
        self._difficulty_combo.addItem(tr("hardcore"), "Hardcore")
        if is_mod_usable("axiom.companion", load_config()):
            self._difficulty_combo.addItem(tr("companion"), "Companion")
        self._difficulty_combo.addItem(tr("multiplayer"), "Multiplayer")
        self._difficulty_label = QLabel(tr("difficulty"))
        form.addRow(self._difficulty_label, self._difficulty_combo)
        self._challenge_combo = doc(QComboBox(), "setup.challenge")
        for level in ("easy", "normal", "hard"):
            self._challenge_combo.addItem(tr(f"challenge_{level}"), level)
        self._challenge_combo.setCurrentIndex(max(0, self._challenge_combo.findData(load_config().challenge)))
        self._challenge_label = QLabel(tr("challenge"))
        form.addRow(self._challenge_label, self._challenge_combo)
        
        layout.addLayout(form)
        layout.addSpacing(10)

        # Persona Selection
        self._select_persona_label = QLabel(f"<b>{tr('select_persona_label')}</b>")
        layout.addWidget(self._select_persona_label)
        self._persona_list = doc(QListWidget(), "setup.persona_list")
        self._persona_list.setStyleSheet("font-size: 14px;")
        layout.addWidget(self._persona_list)

        self._add_persona_btn = doc(QPushButton(tr("add_persona_btn")), "setup.add_persona")
        self._add_persona_btn.setFixedHeight(35)
        self._add_persona_btn.clicked.connect(self._on_add_persona_clicked)
        layout.addWidget(self._add_persona_btn)
        layout.addStretch()

    def _setup_story_setup_tab(self) -> None:
        layout = QVBoxLayout(self._setup_tab)
        self._setup_scroll = QScrollArea()
        self._setup_scroll.setWidgetResizable(True)
        self._setup_content = QWidget()
        self._setup_form = QFormLayout(self._setup_content)
        self._setup_scroll.setWidget(self._setup_content)
        layout.addWidget(self._setup_scroll)

    def retranslate_ui(self) -> None:
        self._title_label.setText(tr("session_lobby"))
        self._back_btn.setText(tr("hub"))
        self._tabs.setTabText(0, tr("resume_save"))
        self._tabs.setTabText(1, tr("tab_persona"))
        self._tabs.setTabText(2, tr("tab_setup"))
        self._launch_btn.setText(tr("launch_session"))
        self._del_save_btn.setText(tr("delete_save"))
        self._import_save_btn.setText(tr("import_save"))
        self._export_save_btn.setText(tr("export_save"))
        self._duplicate_save_btn.setText(tr("duplicate_save"))
        self._rename_save_btn.setText(tr("rename_save"))
        self._edit_save_btn.setText(tr("edit_save"))
        self._continuous_note.setText(tr("continuous_save_note"))
        # Persona tab (these labels were missed before — they kept the
        # language the view was built in).
        self._select_persona_label.setText(f"<b>{tr('select_persona_label')}</b>")
        self._add_persona_btn.setText(tr("add_persona_btn"))
        self._save_name_label.setText(tr("save_name"))
        self._difficulty_label.setText(tr("difficulty"))
        self._challenge_label.setText(tr("challenge"))
        for i in range(self._challenge_combo.count()):
            self._challenge_combo.setItemText(i, tr(f"challenge_{self._challenge_combo.itemData(i)}"))
        for i in range(self._difficulty_combo.count()):
            data = self._difficulty_combo.itemData(i)  # "Normal"/"Hardcore"/"Companion"
            if data:
                self._difficulty_combo.setItemText(i, tr(data.lower()))

        # Translate sorting controls
        self._sort_label.setText(tr("sort_by"))
        self._sort_combo.setItemText(0, tr("sort_last_updated"))
        self._sort_combo.setItemText(1, tr("sort_creation_date"))
        self._display_saves()

    def load_universe(self, db_path: str) -> None:
        self._db_path = db_path
        self._save_id = None
        self._player_persona = ""
        self._all_personas = []
        self._setup_configs = []
        
        # Clear UI
        self._saves_list.clear()
        self._persona_list.clear()
        self._new_player_name.setText(tr("hero"))
        
        # Clear dynamic setup
        while self._setup_form.count():
            child = self._setup_form.takeAt(0)
            if child.widget():
                child.widget().deleteLater()
        self._setup_widgets = {}

        # 1. Load Saves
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
        self._display_saves()
        
        # If saves exist, default to the Saves tab
        if saves:
            self._tabs.setCurrentIndex(0)
        else:
            self._tabs.setCurrentIndex(1)

    @Slot(int)
    def _on_sort_changed(self, index: int) -> None:
        self._display_saves()

    def _format_datetime(self, dt_str: str) -> str:
        if not dt_str:
            return ""
        try:
            from datetime import datetime
            dt = datetime.fromisoformat(dt_str)
            if dt.tzinfo is not None:
                dt = dt.astimezone()  # Convert UTC to local system time
            return dt.strftime("%Y-%m-%d %H:%M")
        except Exception:
            if len(dt_str) >= 16:
                return dt_str[:16].replace("T", " ")
            return dt_str[:10]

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
            last_up = self._format_datetime(s.get("last_updated") or "")
            created = self._format_datetime(s.get("created_at") or "")
            label = f"{s['player_name']} ({s['difficulty']}) - {tr('sort_last_updated')}: {last_up} | {tr('sort_creation_date')}: {created}"
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, s)
            self._saves_list.addItem(item)
            if s.get("save_id") in selected_ids:
                item.setSelected(True)
                
        self._saves_list.blockSignals(False)
        self._update_save_buttons()

    @Slot(dict)
    def _on_universe_loaded(self, data: dict) -> None:
        from axiom.schema import get_connection
        from axiom.translations import translate_questions
        with get_connection(self._db_path) as conn:
            self._setup_configs = translate_questions(conn, data.get("story_setup", []))
        self._build_dynamic_setup()
        self._tabs.setTabVisible(2, bool(self._setup_configs))
        
        # Check Companion support
        meta = data.get("meta", {})
        from axiom.config import load_config
        from axiom.kernel.loader import is_mod_usable
        companion_enabled = (
            meta.get("companion_mode_enabled") == "1" and is_mod_usable("axiom.companion", load_config())
        )
        
        self._difficulty_combo.clear()
        self._difficulty_combo.addItem(tr("normal"), "Normal")
        self._difficulty_combo.addItem(tr("hardcore"), "Hardcore")
        if companion_enabled:
            self._difficulty_combo.addItem(tr("companion"), "Companion")
        # Multiplayer is always available (the players are added later via the
        # Creator Studio, so we cannot gate it on the universe having ≥2 players).
        self._difficulty_combo.addItem(tr("multiplayer"), "Multiplayer")

    def _build_dynamic_setup(self) -> None:
        for config in self._setup_configs:
            sid = config["setup_id"]
            q_text = config["question"]
            stype = config["type"]
            options = config.get("options", [])
            
            widget: QWidget | None = None
            if stype == "text":
                widget = QLineEdit()
                widget.setPlaceholderText("...")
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
                self._setup_form.addRow(f"<b>{q_text}</b>", widget)
                self._setup_widgets[sid] = widget

    @Slot(list)
    def _on_personas_loaded(self, personas: list[dict]) -> None:
        self._all_personas = personas
        self._persona_list.clear()
        
        # Add a default option
        none_item = QListWidgetItem(tr("no_persona"))
        none_item.setData(Qt.UserRole, "")
        self._persona_list.addItem(none_item)
        
        for p in personas:
            item = QListWidgetItem(p["name"])
            item.setData(Qt.UserRole, p["description"])
            item.setToolTip(p["description"][:200] + "..." if len(p["description"]) > 200 else p["description"])
            self._persona_list.addItem(item)
            
        self._persona_list.setCurrentRow(0)

    def _on_add_persona_clicked(self) -> None:
        dialog = PersonaCreationDialog(self)
        if dialog.exec() == QDialog.Accepted:
            name, desc = dialog.get_data()
            if not name:
                return
                
            new_p = {"persona_id": str(uuid.uuid4()), "name": name, "description": desc}
            self._all_personas.append(new_p)
            
            # Save to global DB
            self._global_worker.save_global_personas(self._all_personas)
            
            # Re-populate list and select the new one
            self._on_personas_loaded(self._all_personas)
            # Select the new one (it's the last one)
            self._persona_list.setCurrentRow(self._persona_list.count() - 1)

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
        if items and self._tabs.currentIndex() == 0:
            if len(items) > 1:
                QMessageBox.warning(self, tr("warning"), tr("choose_one_save"))
                return
            save = items[0].data(Qt.UserRole)
            # §7.6 : la save peut vivre dans son propre fichier (storage='separated').
            save_db = save.get("db_path") or self._db_path
            # Resync (si l'univers a été patché) hors main thread — la recompile
            # in-place peut prendre du temps sur un gros univers (QA-042.6).
            self._launch_btn.setEnabled(False)
            self._pending_launch = {
                "save_id": save["save_id"],
                "persona": save.get("player_persona", ""),
            }
            self._db_worker.prepare_save_for_play(save_db)
            return

        # 2. Check if we are creating a new game
        name = self._new_player_name.text().strip()
        if not name:
            QMessageBox.warning(self, tr("warning"), tr("enter_character_name"))
            return

        # Get Selected Persona
        persona_item = self._persona_list.currentItem()
        persona = persona_item.data(Qt.UserRole) if persona_item else ""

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
