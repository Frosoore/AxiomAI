"""
ui/widgets/populate_tab.py

Consolidated AI Population tab for the Creator Studio.
Allows generating entities and lore entries from existing context or custom text.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtWidgets import (
    QCheckBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
    QButtonGroup,
)
from core.localization import tr


class PopulateTabWidget(QWidget):
    """Refactored AI Population interface."""

    # Emits (targets: list[str], mode: str, text: str|None, preview: bool)
    # targets may contain: "meta", "stats", "lore", "map", "entities", "rules", "events"
    # preview (TICKET-030) : True = sandbox + diff texte à valider avant application
    populate_requested = Signal(list, str, object, bool)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._setup_ui()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(15)

        self._header = QLabel(f"<b>{tr('web_cr_ai')}</b>")
        self._header.setStyleSheet("font-size: 18px;")
        layout.addWidget(self._header)

        # --- Target Group ---
        self._target_group = QGroupBox(tr("generation_target"))
        target_layout = QGridLayout(self._target_group)

        self._check_all = QCheckBox(tr("populate_all"))
        self._check_all.setStyleSheet("font-weight: bold;")
        self._check_meta = QCheckBox(tr("web_cr_basics"))
        self._check_stats = QCheckBox(tr("stats"))
        self._check_entities = QCheckBox(tr("web_tab_people"))
        self._check_entities.setChecked(True)
        self._check_rules = QCheckBox(tr("tab_rules"))
        self._check_events = QCheckBox(tr("tab_events"))
        self._check_lore = QCheckBox(tr("web_cr_lore"))
        self._check_map = QCheckBox(tr("studio_places"))
        
        # Four per row, so the button below stays on screen.
        for i, box in enumerate((self._check_all, *self._target_boxes())):
            target_layout.addWidget(box, i // 4, i % 4)
        self._check_all.clicked.connect(self._on_check_all)
        for box in self._target_boxes():
            box.toggled.connect(self._sync_check_all)
        layout.addWidget(self._target_group)

        # --- Source Group ---
        self._source_group = QGroupBox(tr("generation_source"))
        source_layout = QVBoxLayout(self._source_group)
        
        self._source_btn_group = QButtonGroup(self)
        
        self._radio_auto = QRadioButton(tr("populate_auto"))
        self._radio_auto.setChecked(True)
        self._source_btn_group.addButton(self._radio_auto)
        
        self._radio_custom = QRadioButton(tr("populate_custom"))
        self._source_btn_group.addButton(self._radio_custom)
        
        self._custom_text = QPlainTextEdit()
        self._custom_text.setPlaceholderText(tr("populate_example_placeholder"))
        self._custom_text.setVisible(False)
        self._custom_text.setMaximumHeight(150)
        
        self._radio_custom.toggled.connect(self._custom_text.setVisible)
        
        source_layout.addWidget(self._radio_auto)
        source_layout.addWidget(self._radio_custom)
        source_layout.addWidget(self._custom_text)
        layout.addWidget(self._source_group)

        # TICKET-030 : prévisualisation du diff texte (univers-dossier requis).
        self._preview_check = QCheckBox(tr("populate_preview_check"))
        self._preview_check.setChecked(True)
        layout.addWidget(self._preview_check)

        # --- Actions ---
        layout.addStretch()
        
        self._warning_label = QLabel(f"<i>{tr('populate_warning')}</i>")
        self._warning_label.setStyleSheet("color: #a6adc8;")
        self._warning_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self._warning_label)

        self._start_btn = QPushButton(f"{tr('start_generation')}")
        self._start_btn.setMinimumHeight(50)
        self._start_btn.setStyleSheet("background-color: #89b4fa; color: #11111b; font-weight: bold; font-size: 14px;")
        self._start_btn.clicked.connect(self._on_start_clicked)
        layout.addWidget(self._start_btn)

    def retranslate_ui(self) -> None:
        self._header.setText(f"<b>{tr('web_cr_ai')}</b>")
        self._target_group.setTitle(tr("generation_target"))
        self._check_meta.setText(tr("web_cr_basics"))
        self._check_stats.setText(tr("stats"))
        self._check_entities.setText(tr("web_tab_people"))
        self._check_rules.setText(tr("tab_rules"))
        self._check_events.setText(tr("tab_events"))
        self._check_lore.setText(tr("web_cr_lore"))
        self._check_map.setText(tr("studio_places"))
        self._check_all.setText(tr("populate_all"))
        
        self._source_group.setTitle(tr("generation_source"))
        self._radio_auto.setText(tr("populate_auto"))
        self._radio_custom.setText(tr("populate_custom"))
        
        self._custom_text.setPlaceholderText(tr("populate_example_placeholder"))
        self._warning_label.setText(f"<i>{tr('populate_warning')}</i>")
        self._start_btn.setText(f"{tr('start_generation')}")
        self._preview_check.setText(tr("populate_preview_check"))

    @Slot()
    def _on_start_clicked(self) -> None:
        targets = []
        if self._check_meta.isChecked(): targets.append("meta")
        if self._check_stats.isChecked(): targets.append("stats")
        if self._check_entities.isChecked(): targets.append("entities")
        if self._check_rules.isChecked(): targets.append("rules")
        if self._check_events.isChecked(): targets.append("events")
        if self._check_lore.isChecked(): targets.append("lore")
        if self._check_map.isChecked(): targets.append("map")

        if not targets:
            return

        mode = "auto" if self._radio_auto.isChecked() else "custom"
        text = self._custom_text.toPlainText().strip() if mode == "custom" else None

        preview = self._preview_check.isEnabled() and self._preview_check.isChecked()
        self.populate_requested.emit(targets, mode, text, preview)

    def _target_boxes(self) -> tuple[QCheckBox, ...]:
        return (self._check_meta, self._check_stats, self._check_entities, self._check_rules,
                self._check_events, self._check_lore, self._check_map)

    @Slot(bool)
    def _on_check_all(self, checked: bool) -> None:
        for box in self._target_boxes():
            box.setChecked(checked)

    @Slot()
    def _sync_check_all(self) -> None:
        self._check_all.setChecked(all(box.isChecked() for box in self._target_boxes()))

    def set_preview_supported(self, supported: bool) -> None:
        """La prévisualisation exige un univers-dossier (source texte)."""
        self._preview_check.setEnabled(supported)
        self._preview_check.setToolTip("" if supported else tr("uac_folder_required"))
