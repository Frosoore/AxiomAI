"""
ui/settings_dialog.py

Settings dialog for Axiom AI.

The dialog owns the narration parameters, personas, audio and display tabs. The others
(LLM providers, images, memory...) are contributed by the mods (see mod_widgets.py).
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
    QComboBox,
    QCheckBox,
    QTextEdit,
)

from axiom.config import (
    AppConfig,
    save_config,
)
from core.localization import tr, SUPPORTED_LANGUAGES
from .mod_widgets import ModTabs
from .theme import look
from .widgets.advanced_section import AdvancedSection
from .widgets.persona_editor import PersonaEditorWidget
from .widgets.side_nav import SideNav
from workers.db_worker import DbWorker


def _create_slider_spin(
    min_val: float,
    max_val: float,
    step: float,
    default_val: float,
    decimals: int = 2,
    doc_key: str | None = None,
) -> tuple[QHBoxLayout, QSlider, QDoubleSpinBox]:
    """Create a coupled QSlider and QDoubleSpinBox inside a QHBoxLayout."""
    from .help_bridge import doc

    layout = QHBoxLayout()
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)

    slider = QSlider(Qt.Horizontal)
    spin = QDoubleSpinBox()

    scale = 100
    slider.setRange(int(round(min_val * scale)), int(round(max_val * scale)))
    slider.setSingleStep(int(round(step * scale)))
    slider.setPageStep(int(round(step * scale * 2)))

    spin.setRange(min_val, max_val)
    spin.setSingleStep(step)
    spin.setDecimals(decimals)
    spin.setMinimumWidth(65)

    def on_slider_changed(val: int) -> None:
        spin.blockSignals(True)
        spin.setValue(val / float(scale))
        spin.blockSignals(False)

    def on_spin_changed(val: float) -> None:
        slider.blockSignals(True)
        slider.setValue(int(round(val * scale)))
        slider.blockSignals(False)

    slider.valueChanged.connect(on_slider_changed)
    spin.valueChanged.connect(on_spin_changed)

    slider.setValue(int(round(default_val * scale)))
    spin.setValue(default_val)

    if doc_key:
        doc(spin, doc_key)
        doc(slider, doc_key)

    layout.addWidget(slider, 1)
    layout.addWidget(spin, 0)
    return layout, slider, spin


# The pages, in the list on the left.
_PAGES = (
    ("", ("general",)),
    ("settings_ai", ("universal_llm", "cloud_llm", "options")),
    ("settings_game", ("story", "personas", "living_memory", "illustrations")),
)


class SettingsDialog(QDialog):
    """LLM backend and application settings dialog.

    Loads its fields from an AppConfig on construction, and returns the
    updated AppConfig via collect_config() when the user presses Save.

    Args:
        config:  The current AppConfig to display.
        db_path: Optional path to the active universe database.
        parent:  Optional Qt parent widget.

    Signals:
        extract_now_requested(): The user clicked "Extract memory now" on the
            Memory tab; the owner wires this to the live session's extractor.
        view_memory_requested(): The user clicked "Browse memory"; the owner opens
            the read-only memory browser on the live session (it has the save id /
            current turn the dialog does not).
    """

    extract_now_requested = Signal()
    view_memory_requested = Signal()

    def __init__(self, config: AppConfig, db_path: str | None = None, parent=None,
                 can_browse_memory: bool = False) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("settings_title"))
        self.setMinimumSize(720, 520)
        screen = self.screen()
        height = screen.availableGeometry().height() - 60 if screen else 620
        self.resize(1060, min(760, max(520, height)))
        self._config = config
        self._as_opened: AppConfig | None = None  # once shown: what Cancel would lose
        self._db_path = db_path
        self._can_browse_memory = can_browse_memory
        self._db_worker: DbWorker | None = None
        self._universe_meta: dict = {}

        self._setup_ui()
        self.load_from_config(config)

        # Asynchronously load global personas from SQLite
        self._load_personas_async()

    # ------------------------------------------------------------------
    # Setup
    # ------------------------------------------------------------------

    def _setup_ui(self) -> None:
        from .help_bridge import doc, doc_tab

        layout = QVBoxLayout(self)

        self._tabs = QTabWidget()
        # Tabs of the mods (axiom.providers, axiom.illustrations, axiom.living_memory...).
        self._mod_tabs = ModTabs(self._tabs, "axiom.ui.qt:settings_tab", on_added=self._prepare_mod_tab)
        self._tabs.currentChanged.connect(self._on_tab_changed)

        # ---- 3. Universe Parameters tab (Core) ----
        self._univ_params_widget = QWidget()
        story_form = QFormLayout(self._univ_params_widget)
        story_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        story_form.setVerticalSpacing(12)
        self._advanced = AdvancedSection()
        univ_params_form = self._advanced.form

        temp_layout, self._temp_slider, self._temp_spin = _create_slider_spin(
            min_val=0.0,
            max_val=2.0,
            step=0.05,
            default_val=getattr(self._config, "llm_temperature", 1.12),
            doc_key="settings.llm_temp",
        )
        top_p_layout, self._top_p_slider, self._top_p_spin = _create_slider_spin(
            min_val=0.0,
            max_val=1.0,
            step=0.01,
            default_val=getattr(self._config, "llm_top_p", 1.0),
            doc_key="settings.llm_top_p",
        )
        min_p_layout, self._min_p_slider, self._min_p_spin = _create_slider_spin(
            min_val=0.0,
            max_val=1.0,
            step=0.01,
            default_val=getattr(self._config, "llm_min_p", 0.1),
            doc_key="settings.llm_min_p",
        )
        dry_layout, self._dry_slider, self._dry_spin = _create_slider_spin(
            min_val=0.0,
            max_val=2.0,
            step=0.05,
            default_val=getattr(self._config, "llm_dry_multiplier", 0.8),
            doc_key="settings.llm_dry",
        )

        self._llm_temp_label = QLabel(tr("llm_temp"))
        self._llm_top_p_label = QLabel(tr("llm_top_p"))
        self._llm_min_p_label = QLabel(tr("llm_min_p"))
        self._llm_dry_label = QLabel(tr("llm_dry"))

        univ_params_form.addRow(self._llm_temp_label, temp_layout)
        univ_params_form.addRow(self._llm_top_p_label, top_p_layout)
        univ_params_form.addRow(self._llm_min_p_label, min_p_layout)
        univ_params_form.addRow(self._llm_dry_label, dry_layout)

        self._univ_params_info = QLabel(tr("univ_params_info"))
        self._univ_params_info.setWordWrap(True)
        story_form.addRow(self._univ_params_info)

        self._mod_tabs.add_own(self._univ_params_widget, tr("univ_params"))
        doc_tab(self._tabs, self._tabs.indexOf(self._univ_params_widget), "settings.tab_params")

        # ---- 4. Personas tab (Core) ----
        self._persona_editor = PersonaEditorWidget()
        self._mod_tabs.add_own(self._persona_editor, tr("persona_template").replace(":", ""))
        doc_tab(self._tabs, self._tabs.indexOf(self._persona_editor), "settings.tab_personas")

        # ---- 8. Display & UI tab (Core) ----
        self._ui_widget = QWidget()
        general_form = QFormLayout(self._ui_widget)
        general_form.setVerticalSpacing(12)
        self._audio_cb = doc(QCheckBox(tr("enable_audio")), "settings.audio")

        self._lang_combo = doc(QComboBox(), "settings.language")
        for code, name in SUPPORTED_LANGUAGES.items():
            self._lang_combo.addItem(name, code)

        self._chronicler_spin = doc(QSpinBox(), "settings.chronicler")
        self._chronicler_spin.setRange(5, 100000)
        self._chronicler_spin.setSuffix(" min")

        self._font_size_spin = doc(QSpinBox(), "settings.font_size")
        self._font_size_spin.setRange(8, 36)

        self._rag_chunk_spin = doc(QSpinBox(), "settings.rag_chunks")
        self._rag_chunk_spin.setRange(1, 20)

        self._timekeeper_cb = doc(QCheckBox(tr("timekeeper_enabled")), "settings.timekeeper")
        self._doc_tooltips_cb = doc(QCheckBox(tr("show_doc_tooltips")), "settings.doc_tooltips")
        self._trim_sentences_cb = doc(QCheckBox(tr("trim_sentences")), "settings.trim_sentences")

        self._wallpaper_edit = doc(QLineEdit(), "settings.wallpaper")
        self._wallpaper_edit.setPlaceholderText(tr("wallpaper_placeholder"))
        self._wallpaper_btn = doc(QPushButton(tr("browse")), "settings.wallpaper")
        self._wallpaper_btn.clicked.connect(self._on_browse_wallpaper)

        self._wallpaper_layout = QHBoxLayout()
        self._wallpaper_layout.addWidget(self._wallpaper_edit)
        self._wallpaper_layout.addWidget(self._wallpaper_btn)

        self._basic_prompt = doc(QTextEdit(), "settings.basic_prompt")
        self._basic_prompt.setAcceptRichText(False)
        self._basic_prompt.setFixedHeight(90)
        self._basic_prompt.setPlaceholderText(tr("basic_prompt_placeholder"))

        self._negative_prompt = doc(QTextEdit(), "settings.negative_prompt")
        self._negative_prompt.setAcceptRichText(False)
        self._negative_prompt.setFixedHeight(90)
        self._negative_prompt.setPlaceholderText(tr("negative_prompt_placeholder"))

        self._lang_label = QLabel(tr("language"))
        self._chronicler_label = QLabel(tr("chronicler_minutes_label"))
        self._font_size_label = QLabel(tr("ui_font_size"))
        self._rag_chunks_label = QLabel(tr("rag_chunks"))
        self._wallpaper_label = QLabel(tr("custom_wallpaper"))
        self._basic_prompt_label = QLabel(tr("basic_prompt_label"))
        self._negative_prompt_label = QLabel(tr("negative_prompt_label"))

        general_form.addRow(self._lang_label, self._lang_combo)
        general_form.addRow(self._font_size_label, self._font_size_spin)
        general_form.addRow("", self._doc_tooltips_cb)
        general_form.addRow(self._wallpaper_label, self._wallpaper_layout)
        general_form.addRow("", self._audio_cb)
        story_form.insertRow(0, self._basic_prompt_label, self._basic_prompt)
        story_form.insertRow(1, self._negative_prompt_label, self._negative_prompt)
        story_form.addRow(self._advanced)
        self._advanced.form.addRow(self._chronicler_label, self._chronicler_spin)
        self._advanced.form.addRow(self._rag_chunks_label, self._rag_chunk_spin)
        self._advanced.form.addRow("", self._timekeeper_cb)
        self._advanced.form.addRow("", self._trim_sentences_cb)

        self._mod_tabs.add_own(self._ui_widget, tr("tab_general"), order=90)
        doc_tab(self._tabs, self._tabs.indexOf(self._ui_widget), "settings.language")

        self._mod_tabs.sync(self._config)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(self._tabs)
        # A page asks for its own height, not for that of the tallest one.
        self._tabs.currentChanged.connect(lambda _i: scroll.verticalScrollBar().setValue(0))
        self._nav = doc(SideNav(self._tabs, _PAGES, self._page_id), "settings.pages")
        self._title_label = look(QLabel(tr("settings_title")), "title")
        self._search = doc(QLineEdit(), "settings.search")
        self._search.setPlaceholderText(tr("settings_search"))
        self._search.setClearButtonEnabled(True)
        self._search.setMaximumWidth(280)
        self._search.textChanged.connect(self._nav.search)
        head = QHBoxLayout()
        head.addWidget(self._title_label)
        head.addStretch()
        head.addWidget(self._search, 1)
        layout.addLayout(head)
        body = QHBoxLayout()
        body.setSpacing(14)
        body.addWidget(self._nav)
        body.addWidget(scroll, 1)
        layout.addLayout(body, 1)

        # ---- Buttons ----
        self._buttons = QDialogButtonBox(
            QDialogButtonBox.Save | QDialogButtonBox.Cancel | QDialogButtonBox.Help
        )
        look(self._buttons.button(QDialogButtonBox.Save), "primary").setText(tr("save"))
        self._buttons.button(QDialogButtonBox.Cancel).setText(tr("cancel"))
        help_btn = self._buttons.button(QDialogButtonBox.Help)
        help_btn.setText("?")
        help_btn.setToolTip(tr("explain_page_btn"))
        self._buttons.helpRequested.connect(self._show_help)

        self._buttons.accepted.connect(self._on_save)
        self._buttons.rejected.connect(self.reject)
        layout.addWidget(self._buttons)

    def page_now(self) -> str:
        return self._page_id(self._tabs.currentWidget())

    def show_page(self, wanted: tuple[str, ...]) -> bool:
        """Show the first of these pages that exists."""
        for index in range(self._tabs.count()):
            if self._page_id(self._tabs.widget(index)) in wanted and self._tabs.isTabVisible(index):
                self._tabs.setCurrentIndex(index)
                return True
        return False

    def _page_id(self, page: QWidget) -> str:
        own = {self._univ_params_widget: "story", self._persona_editor: "personas", self._ui_widget: "general"}
        return own.get(page) or getattr(page, "tab_id", "") or f"mod-{id(page)}"

    def _prepare_mod_tab(self, tab: QWidget) -> None:
        """Give a contributed tab what it may ask for (every method and signal is optional):

        - ``set_session_context(db_path, can_browse_memory)``: the open game;
        - ``load_from_config(config)``: fill the fields;
        - signals ``extract_now_requested`` / ``view_memory_requested``: actions on the open game.

        ``collect_config() -> dict`` is read on save, ``on_tab_selected(tab)`` tells which tab is
        shown, ``wants_focus(config) -> bool`` asks to be the first one shown.
        """
        if hasattr(tab, "set_session_context"):
            tab.set_session_context(self._db_path, self._can_browse_memory)
        if hasattr(tab, "load_from_config"):
            tab.load_from_config(self._config)
        for name in ("extract_now_requested", "view_memory_requested"):
            if hasattr(tab, name):
                getattr(tab, name).connect(getattr(self, name))

    @Slot()
    def _on_browse_wallpaper(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            tr("select_wallpaper_title"),
            self._wallpaper_edit.text().strip(),
            "Images (*.png *.jpg *.jpeg *.bmp)"
        )
        if file_path:
            self._wallpaper_edit.setText(file_path)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def update_mod_tabs(self, config: AppConfig | None = None) -> None:
        """Dynamically add or remove mod-dependent tabs based on active mods."""
        if config is not None:
            self._config = config

        self._mod_tabs.sync(self._config)
        self._nav.sync()

    def mod_tab(self, tab_id: str) -> QWidget | None:
        """The contributed tab ``tab_id`` (None when its mod is off)."""
        return self._mod_tabs.get(tab_id)

    def retranslate_ui(self) -> None:
        """Refresh all UI text for the current language."""
        self.setWindowTitle(tr("settings_title"))
        
        self._mod_tabs.retranslate()

        # Core: Universe Params
        idx = self._tabs.indexOf(self._univ_params_widget)
        if idx >= 0:
            self._tabs.setTabText(idx, tr("univ_params"))
        self._llm_temp_label.setText(tr("llm_temp"))
        self._llm_top_p_label.setText(tr("llm_top_p"))
        self._llm_min_p_label.setText(tr("llm_min_p"))
        self._llm_dry_label.setText(tr("llm_dry"))
        self._univ_params_info.setText(tr("univ_params_info"))

        # Core: Personas
        idx = self._tabs.indexOf(self._persona_editor)
        if idx >= 0:
            self._tabs.setTabText(idx, tr("persona_template").replace(":", ""))

        # Core: Display & UI
        if hasattr(self, "_ui_widget"):
            idx = self._tabs.indexOf(self._ui_widget)
            if idx >= 0:
                self._tabs.setTabText(idx, tr("tab_general"))
            self._audio_cb.setText(tr("enable_audio"))
            self._lang_label.setText(tr("language"))
            self._advanced.retranslate()
            self._chronicler_label.setText(tr("chronicler_minutes_label"))
            self._font_size_label.setText(tr("ui_font_size"))
            self._rag_chunks_label.setText(tr("rag_chunks"))
            self._timekeeper_cb.setText(tr("timekeeper_enabled"))
            self._doc_tooltips_cb.setText(tr("show_doc_tooltips"))
            self._trim_sentences_cb.setText(tr("trim_sentences"))
            self._wallpaper_label.setText(tr("custom_wallpaper"))
            self._wallpaper_edit.setPlaceholderText(tr("wallpaper_placeholder"))
            self._wallpaper_btn.setText(tr("browse"))
            self._basic_prompt_label.setText(tr("basic_prompt_label"))
            self._basic_prompt.setPlaceholderText(tr("basic_prompt_placeholder"))
            self._negative_prompt_label.setText(tr("negative_prompt_label"))
            self._negative_prompt.setPlaceholderText(tr("negative_prompt_placeholder"))

        # Sub-widgets
        if hasattr(self._persona_editor, "retranslate_ui"):
            self._persona_editor.retranslate_ui()

        self._title_label.setText(tr("settings_title"))
        self._search.setPlaceholderText(tr("settings_search"))
        self._nav.sync()

        # Buttons
        self._buttons.button(QDialogButtonBox.Save).setText(tr("save"))
        self._buttons.button(QDialogButtonBox.Cancel).setText(tr("cancel"))

    def load_from_config(self, config: AppConfig) -> None:
        """Populate all form fields from an AppConfig."""
        self._config = config

        self._mod_tabs.call("load_from_config", config)
        self._mod_tabs.focus(config)

        # Core fields
        if hasattr(self, "_temp_spin"):
            self._temp_spin.setValue(getattr(config, "llm_temperature", 1.12))
        if hasattr(self, "_top_p_spin"):
            self._top_p_spin.setValue(getattr(config, "llm_top_p", 1.0))
        if hasattr(self, "_min_p_spin"):
            self._min_p_spin.setValue(getattr(config, "llm_min_p", 0.1))
        if hasattr(self, "_dry_spin"):
            self._dry_spin.setValue(getattr(config, "llm_dry_multiplier", 0.8))

        self._chronicler_spin.setValue(config.chronicler_minutes_interval)
        self._font_size_spin.setValue(config.ui_font_size)
        self._rag_chunk_spin.setValue(config.rag_chunk_count)
        self._audio_cb.setChecked(config.enable_audio)
        self._timekeeper_cb.setChecked(config.timekeeper_enabled)
        self._doc_tooltips_cb.setChecked(config.doc_tooltips_enabled)
        self._trim_sentences_cb.setChecked(config.trim_sentences)
        self._wallpaper_edit.setText(config.custom_wallpaper)
        self._basic_prompt.setPlainText(config.basic_prompt)
        self._negative_prompt.setPlainText(getattr(config, "negative_prompt", ""))

        idx = self._lang_combo.findData(config.language)
        if idx >= 0:
            self._lang_combo.setCurrentIndex(idx)

    def collect_config(self) -> AppConfig:
        """Read all form fields and return an updated AppConfig.
        Preserves settings from disabled/unmounted tabs from self._config.
        """
        # Core fields
        data = {
            "enable_audio": self._audio_cb.isChecked() if hasattr(self, "_audio_cb") else self._config.enable_audio,
            "language": self._lang_combo.currentData() if hasattr(self, "_lang_combo") and self._lang_combo.currentData() else self._config.language,
            "chronicler_minutes_interval": self._chronicler_spin.value() if hasattr(self, "_chronicler_spin") else self._config.chronicler_minutes_interval,
            "ui_font_size": self._font_size_spin.value() if hasattr(self, "_font_size_spin") else self._config.ui_font_size,
            "rag_chunk_count": self._rag_chunk_spin.value() if hasattr(self, "_rag_chunk_spin") else self._config.rag_chunk_count,
            "timekeeper_enabled": self._timekeeper_cb.isChecked() if hasattr(self, "_timekeeper_cb") else self._config.timekeeper_enabled,
            "doc_tooltips_enabled": self._doc_tooltips_cb.isChecked() if hasattr(self, "_doc_tooltips_cb") else self._config.doc_tooltips_enabled,
            "trim_sentences": self._trim_sentences_cb.isChecked() if hasattr(self, "_trim_sentences_cb") else self._config.trim_sentences,
            "custom_wallpaper": self._wallpaper_edit.text().strip() if hasattr(self, "_wallpaper_edit") else self._config.custom_wallpaper,
            "basic_prompt": self._basic_prompt.toPlainText().strip() if hasattr(self, "_basic_prompt") else self._config.basic_prompt,
            "negative_prompt": self._negative_prompt.toPlainText().strip() if hasattr(self, "_negative_prompt") else getattr(self._config, "negative_prompt", ""),
            "llm_temperature": self._temp_spin.value() if hasattr(self, "_temp_spin") else getattr(self._config, "llm_temperature", 1.12),
            "llm_top_p": self._top_p_spin.value() if hasattr(self, "_top_p_spin") else getattr(self._config, "llm_top_p", 1.0),
            "llm_min_p": self._min_p_spin.value() if hasattr(self, "_min_p_spin") else getattr(self._config, "llm_min_p", 0.1),
            "llm_dry_multiplier": self._dry_spin.value() if hasattr(self, "_dry_spin") else getattr(self._config, "llm_dry_multiplier", 0.8),
            "universal_temperature": self._temp_spin.value() if hasattr(self, "_temp_spin") else getattr(self._config, "universal_temperature", 1.12),
            "universal_min_p": self._min_p_spin.value() if hasattr(self, "_min_p_spin") else getattr(self._config, "universal_min_p", 0.1),
            "universal_dry_multiplier": self._dry_spin.value() if hasattr(self, "_dry_spin") else getattr(self._config, "universal_dry_multiplier", 0.8),
        }

        import copy
        from dataclasses import fields, replace

        # A field of AppConfig goes there; any other one is a setting of the mod itself.
        known = {f.name for f in fields(AppConfig)} - {"mod_settings"}
        mod_settings = copy.deepcopy(self._config.mod_settings)
        for mod_id, values in self._mod_tabs.call("collect_config"):
            for key, value in (values or {}).items():
                if key in known:
                    data[key] = value
                elif mod_id:
                    mod_settings.setdefault(mod_id, {})[key] = value

        # Everything not shown here (tabs of the mods that are off included) stays as it was.
        return replace(self._config, mod_settings=mod_settings, **data)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _load_personas_async(self) -> None:
        from axiom.config import _resolve_global_db_file
        db_file = _resolve_global_db_file()
        db_file.parent.mkdir(parents=True, exist_ok=True)
        self._db_worker = DbWorker(str(db_file))
        self._db_worker.personas_loaded.connect(self._persona_editor.populate)
        self._db_worker.load_global_personas()

    def _save_personas_async(self) -> None:
        from axiom.config import _resolve_global_db_file
        db_file = _resolve_global_db_file()
        db_file.parent.mkdir(parents=True, exist_ok=True)
        personas = self._persona_editor.collect_data()
        self._save_worker = DbWorker(str(db_file))
        # Connect signals BEFORE starting the background task (avoids missed save_complete race).
        self._save_worker.save_complete.connect(self.accept)
        self._save_worker.error_occurred.connect(
            lambda msg: QMessageBox.critical(self, tr("error"), msg)
        )
        self._save_worker.save_global_personas(personas)

    # ------------------------------------------------------------------
    # Slots
    # ------------------------------------------------------------------

    @Slot(int)
    def _on_tab_changed(self, _index: int) -> None:
        self._mod_tabs.call("on_tab_selected", self._tabs.currentWidget())

    @Slot()
    def _show_help(self) -> None:
        """TICKET-057 : open the 'explain this page' dialog for the active tab.

        Tab-aware (like the Creator Studio): maps the active widget to its canonical
        SETTINGS_TAB_PAGES index even when optional mod tabs are hidden.
        """
        from .help_bridge import ExplainPageDialog, settings_tab_help_html
        cur = self._tabs.currentWidget()
        help_idx = getattr(cur, "help_page", 0)
        if cur is self._univ_params_widget:
            help_idx = 2
        elif cur is self._persona_editor:
            help_idx = 3
        title, html = settings_tab_help_html(help_idx)
        ExplainPageDialog("settings", self, html=html, title=title).exec()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._as_opened is None:
            self._as_opened = self.collect_config()

    def reject(self) -> None:
        """Escape, the cross or Cancel: a setting changed is not lost without a question."""
        if self._as_opened is not None and self.collect_config() != self._as_opened and QMessageBox.question(
                self, self.windowTitle(), tr("web_drop_typed_q")) != QMessageBox.StandardButton.Yes:
            return
        super().reject()

    @Slot()
    def _on_save(self) -> None:
        config = self.collect_config()
        try:
            save_config(config)
            self._config = config
            from axiom.kernel.registry import get_active_registry
            registry = get_active_registry()
            if registry is not None and registry.load_state is not None:
                registry.load_state.refresh_settings(config)
        except Exception as err:
            QMessageBox.critical(self, tr("error"), f"{tr('error')}: {err}")
            return

        self._save_personas_async()
