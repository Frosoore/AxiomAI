"""
ui/creator_studio_view.py

Creator Studio screen for Axiom AI.
The pages are on the left; each one is a list and a form (widgets/record_view.py).
"""

from __future__ import annotations

from typing import TYPE_CHECKING
from pathlib import Path

from PySide6.QtCore import Qt, Slot
from PySide6.QtGui import QShortcut, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QMenu,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .theme import look
from .widgets.advanced_section import AdvancedSection
from .widgets.entity_editor import EntityEditorWidget
from .widgets.lore_book_editor import LoreBookEditorWidget
from .widgets.rule_editor import RuleEditorWidget
from .widgets.side_nav import SideNav
from .widgets.stat_definition_editor import StatDefinitionEditorWidget
from .widgets.story_setup_editor import StorySetupEditorWidget
from .widgets.populate_tab import PopulateTabWidget
from .widgets.map_editor import MapEditorWidget
from .widgets.table_context import select_row_at
from .widgets.universe_files_tab import UniverseFilesTabWidget
from workers.db_worker import DbWorker
from axiom.config import load_config
from core.localization import tr

if TYPE_CHECKING:
    from .main_window import MainWindow


def _meta_float(meta: dict, key: str, default: float) -> float:
    """Read a numeric Universe_Meta value, tolerating malformed content."""
    try:
        return float(meta.get(key, default))
    except (TypeError, ValueError):
        return default


def _service(name: str):
    """A service of the process modpack (None when its mod is off)."""
    from axiom.kernel.loader import get_kernel_registry
    return get_kernel_registry().get_service(name)


# The pages, in the list on the left.
_PAGES = (
    ("web_cr_world", ("creator_meta", "creator_map", "creator_lore")),
    ("studio_people", ("creator_entities",)),
    ("studio_rules", ("creator_stats", "creator_rules", "creator_events")),
    ("studio_beginning", ("creator_setup",)),
    ("mods_group_tools", ("creator_populate", "creator_files")),
)


class CreatorStudioView(QWidget):
    """The universe builder screen."""

    def __init__(self, main_window: "MainWindow" | None = None, parent=None) -> None:
        super().__init__(parent)
        self._main_window = main_window
        self._db_path: str | None = None
        self._db_worker: DbWorker | None = None
        self._save_worker: DbWorker | None = None
        self._snapshot = ""  # what was loaded or saved, to notice unsaved edits
        
        # Pending AI operations (Chain: Save -> AI Task)
        self._pending_ai_tasks: list[str] = []
        self._pending_ai_mode: str = "auto"
        self._pending_ai_text: str | None = None
        self._pending_ai_preview: bool = False  # TICKET-030

        self._setup_ui()
        self._setup_shortcuts()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        # Header
        from .help_bridge import doc, doc_tab, make_help_button

        header = QHBoxLayout()
        self._back_btn = look(doc(QPushButton(f"← {tr('hub')}"), "creator.back"), "small")
        self._universe_label = look(QLabel(), "title")
        self._studio_label = look(QLabel(tr("creator_studio")), "muted")
        header.addWidget(self._back_btn)
        header.addWidget(self._universe_label)
        header.addWidget(self._studio_label)
        header.addStretch()

        self._save_btn = look(doc(QPushButton(tr("save")), "creator.save"), "primary")
        self._save_btn.setToolTip("Ctrl+S")
        self._check_btn = doc(QPushButton(tr("world_check_btn")), "creator.check")
        self._check_btn.clicked.connect(self._on_check_clicked)
        self._checking = False
        header.addWidget(self._check_btn)
        header.addWidget(self._save_btn)
        # Tab-aware: the Information button explains the tab you're on, not the
        # whole Studio (Metadata, Stats, Rules… each have their own page).
        self._help_btn = make_help_button(self.current_doc_page, self)
        header.addWidget(self._help_btn)
        layout.addLayout(header)

        # Tabs
        self._tabs = QTabWidget()
        self._entity_editor = EntityEditorWidget()
        self._rule_editor = RuleEditorWidget()
        self._stat_editor = StatDefinitionEditorWidget()
        self._lore_book_editor = LoreBookEditorWidget()
        # Scheduled events + calendar: the axiom.time mod's (absent when it is off).
        self._scheduled_events_editor = None
        if _service("time") is not None:
            from .widgets.scheduled_events_editor import ScheduledEventsEditorWidget
            self._scheduled_events_editor = ScheduledEventsEditorWidget()
        self._story_setup_editor = StorySetupEditorWidget()
        self._map_editor = MapEditorWidget()
        self._populate_tab = PopulateTabWidget()
        self._files_tab = UniverseFilesTabWidget()

        self._meta_tab = self._build_lore_tab()
        self._tab_specs: list[tuple[QWidget, str, str, str]] = [
            (self._meta_tab, "web_cr_basics", "creator.tab_meta", "creator_meta"),
            (self._map_editor, "studio_places", "creator.tab_map", "creator_map"),
            (self._lore_book_editor, "web_cr_lore", "creator.tab_lore", "creator_lore"),
            (self._entity_editor, "web_tab_people", "creator.tab_entities", "creator_entities"),
            (self._stat_editor, "stats", "creator.tab_stats", "creator_stats"),
            (self._rule_editor, "tab_rules", "creator.tab_rules", "creator_rules"),
        ]
        if self._scheduled_events_editor is not None:
            self._tab_specs.append(
                (self._scheduled_events_editor, "tab_events", "creator.tab_events", "creator_events")
            )
        self._tab_specs.extend([
            (self._story_setup_editor, "web_cr_questions", "creator.tab_setup", "creator_setup"),
            (self._populate_tab, "web_cr_ai", "creator.tab_populate", "creator_populate"),
            (self._files_tab, "tab_files", "creator.tab_files", "creator_files"),  # TICKET-029
        ])
        for idx, (widget, title_key, doc_ref, _page_id) in enumerate(self._tab_specs):
            self._tabs.addTab(widget, tr(title_key))
            doc_tab(self._tabs, idx, doc_ref)
        names = {widget: page_id for widget, _title, _ref, page_id in self._tab_specs}
        self._nav = doc(SideNav(self._tabs, _PAGES, lambda page: names.get(page, "")), "creator.pages")
        body = QHBoxLayout()
        body.setSpacing(14)
        body.addWidget(self._nav)
        body.addWidget(self._tabs, 1)
        layout.addLayout(body, 1)

        # Connections
        self._tabs.currentChanged.connect(self._on_tab_changed)
        self._save_btn.clicked.connect(self._on_save_clicked)
        self._back_btn.clicked.connect(self._on_back_clicked)
        
        self._lore_book_editor.populate_requested.connect(self._on_populate_requested_single)
        self._populate_tab.populate_requested.connect(self._on_populate_requested)
        self._map_editor.populate_requested.connect(self._on_map_populate_requested)
        self._files_tab.file_saved.connect(self._on_source_file_saved)
        self._files_tab.convert_requested.connect(self._on_convert_requested)
        self.update_mod_visibility()

    def update_mod_visibility(self, config=None) -> None:
        """Update visibility of mod-dependent UI elements in CreatorStudioView."""
        from axiom.config import load_config
        from axiom.kernel.loader import is_mod_usable

        cfg = config or load_config()
        help_enabled = is_mod_usable("axiom.help_system", cfg)
        if hasattr(self, "_help_btn") and self._help_btn is not None:
            self._help_btn.setVisible(help_enabled)
        if hasattr(self, "_belief_missions_group") and self._belief_missions_group is not None:
            self._belief_missions_group.setVisible(is_mod_usable("axiom.living_memory", cfg))
        if self._scheduled_events_editor is not None:
            ev_idx = self._tabs.indexOf(self._scheduled_events_editor)
            if ev_idx != -1:
                self._tabs.setTabVisible(ev_idx, is_mod_usable("axiom.time", cfg))
                self._nav.sync()

    def _setup_shortcuts(self) -> None:
        self._save_shortcut = QShortcut(QKeySequence("Ctrl+S"), self)
        self._save_shortcut.activated.connect(self._on_save_clicked)
        
        # Page navigation (Ctrl+1 to Ctrl+9)
        for i in range(9):
            shortcut = QShortcut(QKeySequence(f"Ctrl+{i+1}"), self)
            shortcut.activated.connect(lambda idx=i: self._tabs.setCurrentIndex(idx))

    def _build_lore_tab(self) -> QWidget:
        from .help_bridge import doc

        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(0, 0, 12, 0)
        layout.setSpacing(14)
        tab = QScrollArea()
        tab.setWidgetResizable(True)
        tab.setFrameShape(QFrame.Shape.NoFrame)
        tab.setWidget(inner)
        self._advanced = AdvancedSection()

        self._lore_group = QGroupBox(tr("web_cr_world"))
        lore_layout = QVBoxLayout(self._lore_group)
        self._lore_edit = doc(QPlainTextEdit(), "creator_meta.world_lore")
        self._lore_edit.setPlaceholderText(tr("global_lore_placeholder"))
        lore_layout.addWidget(self._lore_edit)
        self._lore_edit.setMinimumHeight(170)
        layout.addWidget(self._lore_group)

        self._desc_group = QGroupBox(tr("universe_description_title"))
        desc_layout = QVBoxLayout(self._desc_group)
        self._description_edit = doc(QPlainTextEdit(), "creator_meta.description")
        self._description_edit.setPlaceholderText(tr("universe_description_placeholder"))
        self._description_edit.setMaximumHeight(80)
        desc_layout.addWidget(self._description_edit)
        layout.addWidget(self._desc_group)

        self._prompt_group = QGroupBox(tr("sys_prompt_override"))
        prompt_layout = QVBoxLayout(self._prompt_group)
        self._system_prompt_edit = doc(QPlainTextEdit(), "creator_meta.system_prompt")
        self._system_prompt_edit.setPlaceholderText(tr("system_prompt_placeholder"))
        self._system_prompt_edit.setMinimumHeight(130)
        prompt_layout.addWidget(self._system_prompt_edit)
        layout.addWidget(self._prompt_group)

        self._first_msg_group = QGroupBox(tr("init_narrative"))
        first_msg_layout = QVBoxLayout(self._first_msg_group)
        self._first_message_edit = doc(QPlainTextEdit(), "creator_meta.first_message")
        self._first_message_edit.setPlaceholderText(tr("first_msg_placeholder"))
        self._first_message_edit.setMinimumHeight(130)
        first_msg_layout.addWidget(self._first_message_edit)
        layout.addWidget(self._first_msg_group)

        # B-3: per-character memory styles (one "Name: what they remember" per
        # line). Stored in Universe_Meta as belief_missions JSON; drives how the
        # living-memory consolidator forms beliefs for each character.
        self._belief_missions_group = QGroupBox(tr("belief_missions_title"))
        bm_layout = QVBoxLayout(self._belief_missions_group)
        self._belief_missions_edit = doc(QPlainTextEdit(), "creator_meta.belief_missions")
        self._belief_missions_edit.setPlaceholderText(tr("belief_missions_placeholder"))
        self._belief_missions_edit.setMinimumHeight(60)
        bm_layout.addWidget(self._belief_missions_edit)
        self._advanced.form.addRow(self._belief_missions_group)
        # Memory styles drive the axiom.living_memory consolidator: shown with it only.
        self._belief_missions_group.setVisible(_service("living_memory") is not None)

        self._tension_group = QGroupBox(tr("world_tension_level"))
        tension_form = QFormLayout(self._tension_group)
        self._tension_spin = doc(QDoubleSpinBox(), "creator_meta.tension")
        self._tension_spin.setRange(0.0, 1.0)
        self._tension_spin.setSingleStep(0.05)
        self._tension_label_row = QLabel(tr("web_cr_tension_d"))
        tension_form.addRow(self._tension_label_row, self._tension_spin)

        self._temp_spin = doc(QDoubleSpinBox(), "creator_meta.llm_temp")
        self._temp_spin.setRange(0.0, 1.0)
        self._temp_spin.setSingleStep(0.05)
        self._temp_label_row = QLabel(tr("llm_temp"))
        self._advanced.form.addRow(self._temp_label_row, self._temp_spin)

        self._top_p_spin = doc(QDoubleSpinBox(), "creator_meta.llm_top_p")
        self._top_p_spin.setRange(0.0, 1.0)
        self._top_p_spin.setSingleStep(0.05)
        self._top_p_label_row = QLabel(tr("llm_top_p"))
        self._advanced.form.addRow(self._top_p_label_row, self._top_p_spin)

        from PySide6.QtWidgets import QComboBox, QCheckBox
        self._verbosity_combo = doc(QComboBox(), "creator_meta.verbosity")
        # TICKET-032 : la valeur CANONIQUE vit dans itemData, le texte affiché
        # n'est que la traduction (sinon « équilibré » finissait en base).
        for level in ("short", "balanced", "talkative"):
            self._verbosity_combo.addItem(tr(level), level)
        from axiom.config import get_default_verbosity
        _dv = get_default_verbosity()
        _di = self._verbosity_combo.findData(_dv)
        self._verbosity_combo.setCurrentIndex(_di if _di >= 0 else 2)
        self._verbosity_label_row = QLabel(f"{tr('verbosity')}:")
        tension_form.addRow(self._verbosity_label_row, self._verbosity_combo)

        # Companion Mode Feature
        self._companion_group = QGroupBox(tr("companion_feature"))
        companion_layout = QFormLayout(self._companion_group)
        self._companion_enabled_check = doc(QCheckBox(tr("enable_companion_mode")), "creator_meta.companion")
        self._companion_hero_combo = doc(QComboBox(), "creator_meta.companion")
        companion_layout.addRow(self._companion_enabled_check)
        companion_layout.addRow(tr("main_hero"), self._companion_hero_combo)
        layout.addWidget(self._companion_group)

        layout.addWidget(self._tension_group)
        layout.addWidget(self._advanced)
        layout.addStretch()
        return tab

    # ------------------------------------------------------------------
    # Global right-click menu (Delete on an item, Add for the current tab)
    # ------------------------------------------------------------------

    def contextMenuEvent(self, event) -> None:
        """Editors opt in via context_targets()/context_add() (table_context.py).

        Tabs that handle right-click themselves (map) or have no editor
        (populate, files) never reach here with an opted-in widget.
        """
        editor = self._tabs.currentWidget()
        has_add = hasattr(editor, "context_add")
        targets = editor.context_targets() if hasattr(editor, "context_targets") else []
        if not has_add and not targets:
            return super().contextMenuEvent(event)

        gp = event.globalPos()
        under = QApplication.widgetAt(gp)
        menu = QMenu(self)
        delete_fn = None
        for view, fn in targets:
            if under is not None and (view is under or view.isAncestorOf(under)):
                if select_row_at(view, gp):
                    delete_fn = fn
                break
        if delete_fn is not None:
            menu.addAction(tr("delete")).triggered.connect(delete_fn)
        if has_add:
            label = f"{tr('add')} : {self._tabs.tabText(self._tabs.currentIndex())}"
            menu.addAction(label).triggered.connect(lambda: editor.context_add(under))
        menu.exec(gp)
        event.accept()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def show_page(self, page_id: str) -> None:
        for widget, _title, _ref, name in self._tab_specs:
            if name == page_id:
                self._tabs.setCurrentWidget(widget)

    def current_doc_page(self) -> str:
        """Doc page id for the active tab (drives the tab-aware Information/F1)."""
        current_widget = self._tabs.currentWidget()
        for widget, _title_key, _doc_ref, page_id in getattr(self, "_tab_specs", []):
            if widget is current_widget:
                return page_id
        return "creator"

    def retranslate_ui(self) -> None:
        self._studio_label.setText(tr("creator_studio"))
        self._save_btn.setText(tr("save"))
        self._check_btn.setText(tr("world_check_btn"))
        self._back_btn.setText(f"← {tr('hub')}")
        self._advanced.retranslate()
        for widget, title_key, _doc_ref, _page_id in getattr(self, "_tab_specs", []):
            idx = self._tabs.indexOf(widget)
            if idx != -1:
                self._tabs.setTabText(idx, tr(title_key))
        self._nav.sync()
        self._map_editor.retranslate_ui()
        self._files_tab.retranslate_ui()

        self._lore_group.setTitle(tr("web_cr_world"))
        self._desc_group.setTitle(tr("universe_description_title"))
        self._prompt_group.setTitle(tr("sys_prompt_override"))
        self._first_msg_group.setTitle(tr("init_narrative"))
        self._belief_missions_group.setTitle(tr("belief_missions_title"))
        self._belief_missions_edit.setPlaceholderText(tr("belief_missions_placeholder"))
        self._tension_group.setTitle(tr("world_tension_level"))
        self._tension_label_row.setText(tr("web_cr_tension_d"))
        self._temp_label_row.setText(tr("llm_temp"))
        self._top_p_label_row.setText(tr("llm_top_p"))
        self._verbosity_label_row.setText(f"{tr('verbosity')}:")
        for i in range(self._verbosity_combo.count()):
            self._verbosity_combo.setItemText(i, tr(self._verbosity_combo.itemData(i)))
        
        self._lore_edit.setPlaceholderText(tr("global_lore_placeholder"))
        self._description_edit.setPlaceholderText(tr("universe_description_placeholder"))
        self._system_prompt_edit.setPlaceholderText(tr("system_prompt_placeholder"))
        self._first_message_edit.setPlaceholderText(tr("first_msg_placeholder"))

        self._entity_editor.retranslate_ui()
        self._rule_editor.retranslate_ui()
        self._stat_editor.retranslate_ui()
        self._lore_book_editor.retranslate_ui()
        if self._scheduled_events_editor is not None:
            self._scheduled_events_editor.retranslate_ui()
        self._story_setup_editor.retranslate_ui()
        
        self._companion_group.setTitle(tr("companion_feature"))
        self._companion_enabled_check.setText(tr("enable_companion_mode"))

    def load_universe(self, db_path: str) -> None:
        self._db_path = db_path
        self._db_worker = DbWorker(db_path)
        self._db_worker.full_universe_loaded.connect(self._on_full_universe_loaded)
        self._db_worker.error_occurred.connect(self._on_worker_error)
        self._db_worker.status_update.connect(self._main_window.on_status_update)
        self._db_worker.load_full_universe()
        self._files_tab.set_universe(db_path)  # TICKET-029
        # TICKET-030 : preview de Populate (sandbox + diff) si univers-dossier.
        from axiom.library import universe_root_for
        self._populate_tab.set_preview_supported(universe_root_for(db_path) is not None)
        self._db_worker.populate_previewed.connect(self._on_populate_previewed)
        self._db_worker.staged_applied.connect(self._on_staged_applied)
        # TICKET-029 : refresh/conversion passent par CE worker (pas d'instance
        # jetable par action : une référence écrasée en plein vol risque le GC).
        self._db_worker.definition_refreshed.connect(self._on_definition_refreshed)
        self._db_worker.universe_converted.connect(self._on_universe_converted)
        # TICKET-033 : annulation volontaire ≠ erreur (pas de popup).
        self._db_worker.generation_cancelled.connect(
            lambda _msg: self._main_window.on_status_update(tr("generation_cancelled")))

    # ------------------------------------------------------------------
    # Slots
    # ------------------------------------------------------------------

    @Slot(dict)
    def _on_full_universe_loaded(self, data: dict) -> None:
        sdefs = data.get("stat_definitions", [])
        self._stat_editor.populate(sdefs)
        
        entities = data.get("entities", [])
        self._entity_editor.populate(entities)
        self._entity_editor.set_stat_definitions(sdefs)
        
        # Populate Hero Selector
        self._companion_hero_combo.clear()
        for e in entities:
            name = e.get("name", e["entity_id"])
            self._companion_hero_combo.addItem(name, e["entity_id"])

        self._rule_editor.populate(data.get("rules", []))
        self._rule_editor.set_stat_definitions(sdefs)
        self._lore_book_editor.populate(data.get("lore_book", []))
        if self._scheduled_events_editor is not None:
            self._scheduled_events_editor.set_events_and_calendar(data.get("scheduled_events", []), data.get("meta", {}))
        self._story_setup_editor.populate(data.get("story_setup", []))
        self._map_editor.populate(data.get("locations", []), data.get("connections", []))
        self._on_meta_loaded(data.get("meta", {}))
        self._snapshot = repr(self._collect())

    @Slot(int)
    def _on_tab_changed(self, index: int) -> None:
        active_widget = self._tabs.widget(index)
        if active_widget in (self._entity_editor, self._rule_editor):
            sdefs = self._stat_editor.collect_data()
            self._entity_editor.set_stat_definitions(sdefs)
            self._rule_editor.set_stat_definitions(sdefs)
        # TICKET-029 : la source bouge après chaque save Studio (TICKET-027),
        # l'onglet Fichiers se relit à chaque activation.
        if active_widget is self._files_tab:
            self._files_tab.refresh()

    @Slot()
    def _on_save_clicked(self):
        if not self._db_path: return
        data = self._collect()
        self._snapshot = repr(data)

        self._save_worker = DbWorker(self._db_path)
        self._save_worker.save_complete.connect(self._on_save_complete)
        self._save_worker.error_occurred.connect(self._on_worker_error)
        self._save_worker.save_full_universe(
            data["entities"], data["rules"], data["meta"], 
            data["lore_book"], data["stat_definitions"], data["scheduled_events"],
            data["story_setup"], data["locations"], data["connections"]
        )

    @Slot()
    def _on_check_clicked(self) -> None:
        """Save, then list what is unfinished in the world."""
        self._checking = True
        self._on_save_clicked()

    def _collect(self) -> dict:
        """What the editors hold, as "Save" would write it."""
        # Without the editor (axiom.time off), events and calendar are left untouched.
        events, cal_meta = (
            self._scheduled_events_editor.collect_data()
            if self._scheduled_events_editor is not None else (None, {})
        )
        locs, conns = self._map_editor.collect_data()
        from axiom.config import get_default_verbosity

        meta = {
            "global_lore": self._lore_edit.toPlainText().strip(),
            "universe_description": self._description_edit.toPlainText().strip(),
            "system_prompt": self._system_prompt_edit.toPlainText().strip(),
            "first_message": self._first_message_edit.toPlainText().strip(),
            "world_tension_level": str(self._tension_spin.value()),
            "llm_temperature": str(self._temp_spin.value()),
            "llm_top_p": str(self._top_p_spin.value()),
            "llm_verbosity": self._verbosity_combo.currentData() or get_default_verbosity(),
            "companion_mode_enabled": "1" if self._companion_enabled_check.isChecked() else "0",
            "companion_hero_id": self._companion_hero_combo.currentData() or "",
        }
        if "calendar_config" in cal_meta:
            meta["calendar_config"] = cal_meta["calendar_config"]
        # B-3: per-character memory styles → belief_missions JSON (empty = absent).
        # Without axiom.living_memory the field is hidden and the stored value kept.
        if _service("living_memory") is not None:
            import json as _json
            from mods.axiom.living_memory.missions import parse_missions_text
            _bm = parse_missions_text(self._belief_missions_edit.toPlainText())
            meta["belief_missions"] = _json.dumps(_bm, ensure_ascii=False) if _bm else ""

        return {
            "meta": meta,
            "stat_definitions": self._stat_editor.collect_data(),
            "entities": self._entity_editor.collect_data(),
            "rules": self._rule_editor.collect_data(),
            "lore_book": self._lore_book_editor.collect_data(),
            "scheduled_events": events,
            "story_setup": self._story_setup_editor.collect_data(),
            "locations": locs,
            "connections": conns
        }

    def confirm_leave(self) -> bool:
        """False when the user wants to stay and save their changes."""
        if not self._snapshot or repr(self._collect()) == self._snapshot:
            return True
        return QMessageBox.question(
            self, tr("app_title"), tr("unsaved_changes_prompt"),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes

    @Slot()
    def _on_save_complete(self) -> None:
        self._main_window.on_status_update(tr("universe_saved"))
        if self._checking:
            self._checking = False
            from axiom.world_check import check_world
            points = "\n".join(f"• {tr(key, **values)}" for key, values in check_world(self._db_path))
            QMessageBox.information(
                self, tr("world_check_btn"), f"{tr('world_check_title')}\n\n{points}" if points else tr("world_check_fine"))
            return
        pending_map_text = getattr(self, "_pending_map_populate_text", None)
        if pending_map_text is not None:
            self._pending_map_populate_text = None
            self._map_populate_worker = DbWorker(self._db_path)
            self._map_populate_worker.full_universe_loaded.connect(self._on_full_universe_loaded)
            self._map_populate_worker.status_update.connect(self._main_window.on_status_update)
            self._map_populate_worker.error_occurred.connect(self._on_worker_error)
            self._map_populate_worker.populate_map(custom_text=pending_map_text)
            return
        if self._pending_ai_tasks:
            tasks = list(self._pending_ai_tasks)
            self._pending_ai_tasks = []
            # TICKET-030 : mode preview — tout le lot part dans une sandbox,
            # le diff texte sera proposé avant application.
            if self._pending_ai_preview:
                self._pending_ai_preview = False
                self._db_worker.preview_populate(
                    tasks, self._pending_ai_mode, self._pending_ai_text)
                return
            # One after the other: each generation reads what the previous one wrote.
            self._db_worker.run_populate(tasks, self._pending_ai_mode, self._pending_ai_text)

    @Slot(list, str, object, bool)
    def _on_populate_requested(self, tasks: list[str], mode: str, text: str | None,
                               preview: bool = False) -> None:
        from axiom.populate import ordered_targets
        self._pending_ai_tasks = ordered_targets(tasks)
        self._pending_ai_mode = mode
        self._pending_ai_text = text
        self._pending_ai_preview = preview
        self._on_save_clicked()

    @Slot(str, object)
    def _on_populate_requested_single(self, task: str, text: str | None) -> None:
        """Helper for single-tab populate buttons."""
        self._on_populate_requested([task], "auto", text, False)

    def _on_meta_loaded(self, meta: dict) -> None:
        name = meta.get("universe_name", "Universe")
        self._universe_label.setText(name)
        self._lore_edit.setPlainText(meta.get("global_lore", ""))
        self._description_edit.setPlainText(meta.get("universe_description", ""))
        self._system_prompt_edit.setPlainText(meta.get("system_prompt", ""))
        self._first_message_edit.setPlainText(meta.get("first_message", ""))
        # B-3: belief_missions JSON → "Name: mission" lines.
        if _service("living_memory") is not None:
            from mods.axiom.living_memory.missions import get_belief_missions_from_value, missions_to_text
            self._belief_missions_edit.setPlainText(
                missions_to_text(get_belief_missions_from_value(meta.get("belief_missions", "")))
            )
        # Meta values come from user-editable sources (universe.toml, imported
        # .axiom) — a malformed number must not crash the Studio.
        self._tension_spin.setValue(_meta_float(meta, "world_tension_level", 0.3))
        self._temp_spin.setValue(_meta_float(meta, "llm_temperature", load_config().llm_temperature))
        self._top_p_spin.setValue(_meta_float(meta, "llm_top_p", load_config().llm_top_p))
        
        # TICKET-032 : normalise les valeurs historiques stockées localisées.
        from core.localization import canonical_verbosity
        from axiom.config import get_default_verbosity
        fallback = get_default_verbosity()
        stored = (meta.get("llm_verbosity") or "").strip()
        v = canonical_verbosity(stored, default=fallback)
        idx = self._verbosity_combo.findData(v)
        self._verbosity_combo.setCurrentIndex(
            idx if idx >= 0 else self._verbosity_combo.findData(fallback)
        )

        # Companion Feature
        enabled = meta.get("companion_mode_enabled") == "1"
        self._companion_enabled_check.setChecked(enabled)
        
        hero_id = meta.get("companion_hero_id", "")
        if hero_id:
            h_idx = self._companion_hero_combo.findData(hero_id)
            if h_idx >= 0:
                self._companion_hero_combo.setCurrentIndex(h_idx)

    @Slot()
    def _on_back_clicked(self) -> None:
        if self.confirm_leave():
            self._snapshot = ""  # the edits are saved or given up
            self._main_window.show_hub()

    @Slot(str)
    def _on_map_populate_requested(self, custom_text: str) -> None:
        if not self._db_path:
            return
        # Queue map population to run AFTER save completes (prevents concurrent SQLite
        # write race and keeps the worker anchored on self._map_populate_worker).
        self._pending_map_populate_text = custom_text
        self._on_save_clicked()

    # --- TICKET-029 : onglet « Fichiers » -------------------------------

    @Slot(str)
    def _on_source_file_saved(self, _path: str) -> None:
        """Un fichier source a été écrit : recompile la définition in-place,
        puis recharge les vues classiques du Studio (texte = vérité)."""
        if not self._db_path:
            return
        from axiom.library import universe_root_for
        src_root = universe_root_for(self._db_path)
        if src_root is None:
            return
        self._db_worker.refresh_definition_from(str(src_root))

    @Slot()
    def _on_definition_refreshed(self) -> None:
        self._main_window.on_status_update(tr("files_saved_refreshed"))
        self._db_worker.load_full_universe()

    @Slot()
    def _on_convert_requested(self) -> None:
        """Convertit le .db plat courant en univers-dossier puis recharge le Studio."""
        if not self._db_path:
            return
        self._db_worker.convert_flat_to_folder()

    @Slot(dict)
    def _on_universe_converted(self, info: dict) -> None:
        self._main_window.on_status_update(tr("files_converted_msg"))
        # Recharge le Studio sur le nouveau cache (l'onglet Fichiers passe en mode arbo).
        self.load_universe(info["db_path"])

    # --- TICKET-030 : Populate ciblé avec prévisualisation ---------------

    @Slot(dict)
    def _on_populate_previewed(self, info: dict) -> None:
        if not info.get("diffs"):
            QMessageBox.information(self, tr("populate"), tr("preview_no_changes"))
            return
        from .widgets.diff_preview_dialog import DiffPreviewDialog
        dialog = DiffPreviewDialog(info["diffs"], self)
        if dialog.exec() == QDialog.Accepted:
            self._db_worker.apply_staged(info["staged_dir"], info["src_dir"])
        else:
            from workers.db_tasks import discard_staged_source
            discard_staged_source(info["staged_dir"])

    @Slot()
    def _on_staged_applied(self) -> None:
        self._main_window.on_status_update(tr("staged_applied_msg"))
        self._db_worker.load_full_universe()
        if self._tabs.currentWidget() is self._files_tab:
            self._files_tab.refresh()

    @Slot(str)
    def _on_worker_error(self, message: str) -> None:
        self._pending_ai_tasks = []
        self._pending_ai_preview = False
        QMessageBox.critical(self, tr("error"), message)
