"""
ui/widgets/scheduled_events_editor.py

Visual editor for Scheduled Events and Custom Calendars in the Creator Studio.
Uses a spreadsheet-like grid for events and a form for calendar configuration.
The calendar arithmetic is the `axiom.time` mod's: the Studio shows this editor
only while that mod is active (see CreatorStudioView).
"""

from __future__ import annotations

import uuid
import json
from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QTableWidget,
    QTableWidgetItem, QHeaderView, QAbstractItemView, QLabel, QSpinBox,
    QGroupBox, QFormLayout, QLineEdit, QSplitter, QApplication, QTextEdit, QPlainTextEdit
)
from core.localization import tr, format_time
from ..theme import look
from .advanced_section import AdvancedSection
from .record_view import Field, RecordView, cell_text
from .table_context import selected_rows, set_cell_widget

class ScheduledEventsEditorWidget(QWidget):
    """Widget for managing world events and the universe's calendar."""
    
    changed = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        from mods.axiom.time.time_system import CalendarConfig, TimeSystem
        self._CalendarConfig, self._TimeSystem = CalendarConfig, TimeSystem
        self._calendar = CalendarConfig()
        self._time_system = self._TimeSystem(self._calendar)
        self._setup_ui()
        self.retranslate_ui()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        # --- Top: Calendar Config ---
        self._cal_group = QWidget()
        cal_layout = QHBoxLayout(self._cal_group)
        
        left_form = QFormLayout()
        self._mph_label = QLabel("Minutes per Hour:")
        self._mph_spin = QSpinBox()
        self._mph_spin.setRange(1, 9999)
        self._mph_spin.setValue(60)
        self._mph_spin.setToolTip("How many minutes are in one game hour")
        
        self._hpd_label = QLabel("Hours per Day:")
        self._hpd_spin = QSpinBox()
        self._hpd_spin.setRange(1, 999)
        self._hpd_spin.setValue(24)
        self._hpd_spin.setToolTip("How many hours are in one game day")
        
        self._start_day_label = QLabel("Adventure Start Day:")
        self._start_day_spin = QSpinBox()
        self._start_day_spin.setRange(1, 99999)
        self._start_day_spin.setValue(1)
        self._start_day_spin.setToolTip("The day on which the adventure begins")

        self._start_hour_label = QLabel("Adventure Start Hour:")
        self._start_hour_spin = QSpinBox()
        self._start_hour_spin.setRange(0, 23)
        self._start_hour_spin.setValue(0)
        self._start_hour_spin.setToolTip("The hour of the day on which the adventure begins")

        self._start_minute_label = QLabel("Adventure Start Minute:")
        self._start_minute_spin = QSpinBox()
        self._start_minute_spin.setRange(0, 59)
        self._start_minute_spin.setValue(0)
        self._start_minute_spin.setToolTip("The minute of the hour on which the adventure begins")

        left_form.addRow(self._mph_label, self._mph_spin)
        left_form.addRow(self._hpd_label, self._hpd_spin)
        left_form.addRow(self._start_day_label, self._start_day_spin)
        left_form.addRow(self._start_hour_label, self._start_hour_spin)
        left_form.addRow(self._start_minute_label, self._start_minute_spin)
        cal_layout.addLayout(left_form, 1)
        
        right_form = QFormLayout()
        self._month_label = QLabel("Month Names:")
        self._month_edit = QLineEdit()
        self._month_edit.setPlaceholderText(tr("month_names_placeholder"))
        self._month_edit.setToolTip("Comma-separated list of month names (e.g., 'Aries, Taurus, ...')")
        
        self._preview_start_title_label = QLabel("Preview Start:")
        self._preview_label = QLabel()
        self._preview_label.setStyleSheet("color: #89b4fa; font-weight: bold;")
        
        right_form.addRow(self._month_label, self._month_edit)
        right_form.addRow(self._preview_start_title_label, self._preview_label)
        cal_layout.addLayout(right_form, 2)

        # Connections
        for s in (self._mph_spin, self._hpd_spin, self._start_day_spin, self._start_hour_spin, self._start_minute_spin):
            s.valueChanged.connect(self._on_cal_changed)
        self._month_edit.textChanged.connect(self._on_cal_changed)
        
        # --- Bottom: Events Table ---
        bot_widget = QWidget()
        bot_layout = QVBoxLayout(bot_widget)
        bot_layout.setContentsMargins(0, 0, 0, 0)
        
        toolbar = QHBoxLayout()
        self._add_btn = QPushButton(f"{tr('add_event')} +")
        look(self._add_btn, "primary")
        self._add_btn.setToolTip("Create a new scheduled world event (Enter)")
        self._add_btn.clicked.connect(self._on_add_clicked)
        toolbar.addWidget(self._add_btn)
        
        self._status_label = QLabel(tr("events_info"))
        self._status_label.setStyleSheet("color: gray; font-style: italic;")
        toolbar.addSpacing(20)
        toolbar.addWidget(self._status_label)
        toolbar.addStretch()
        bot_layout.addLayout(toolbar)
        # Events Table
        self._table = QTableWidget(0, 5)
        self._table.setHorizontalHeaderLabels([
            tr("day"), tr("hour"), tr("minute"), 
            tr("title_preview"), tr("description")
        ])
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self._table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self._table.setSelectionBehavior(QAbstractItemView.SelectItems)
        self._table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self._table.setAlternatingRowColors(True)
        self._table.itemChanged.connect(self._on_item_changed)
        bot_layout.addWidget(self._table)
        
        self._del_btn = QPushButton(tr("delete"))
        self._del_btn.setToolTip(f"{tr('delete_event_tooltip')} (Del)")
        self._del_btn.clicked.connect(self._on_delete_clicked)
        bot_layout.addWidget(self._del_btn)

        self.view = RecordView(
            self._table, bot_widget, "tab_events",
            (Field("name", 3), Field("day", 0, "number"), Field("hour", 1, "number", beside=True),
             Field("minute", 2, "number", beside=True), Field("web_cr_content", 4, "text")),
            self._on_add_clicked, self._on_delete_clicked,
            title=lambda row: cell_text(self._table, row, 3),
            about=lambda row: cell_text(self._table, row, 4),
            side=self._when,
            about_key="web_cr_events_d",
        )
        layout.addWidget(self.view, 1)
        self._calendar_section = AdvancedSection(title_key="web_cr_calendar")
        self._calendar_section.form.addRow(self._cal_group)
        layout.addWidget(self._calendar_section)

    def _when(self, row: int) -> str:
        spins = [self._table.cellWidget(row, column) for column in range(3)]
        if not all(spins):
            return ""
        day, hour, minute = (spin.value() for spin in spins)
        return f"{tr('day')} {day}, {hour:02d}:{minute:02d}"

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def retranslate_ui(self) -> None:
        self._calendar_section.retranslate()
        self._mph_label.setText(tr("minutes_per_hour"))
        self._hpd_label.setText(tr("hours_per_day"))
        self._start_day_label.setText(tr("start_day"))
        self._start_hour_label.setText(tr("start_hour"))
        self._start_minute_label.setText(tr("start_minute"))
        self._month_label.setText(tr("month_names_label"))
        self._month_edit.setPlaceholderText(tr("month_names_placeholder"))
        self._preview_start_title_label.setText(tr("preview_start"))
        self._add_btn.setText(f"{tr('add_event')} +")
        self._status_label.setText(tr("events_info"))
        self._del_btn.setText(tr("delete"))
        self._table.setHorizontalHeaderLabels([
            tr("day"), tr("hour"), tr("minute"), 
            tr("title_preview"), tr("description")
        ])
        self.view.retranslate()

    def set_events_and_calendar(self, events: list[dict], meta: dict) -> None:
        """Populate the UI with event and calendar data from Universe_Meta."""
        self._table.blockSignals(True)
        
        # Load Calendar
        cal_str = meta.get("calendar_config", "{}")
        self._calendar = self._CalendarConfig.from_json(cal_str)
        self._time_system = self._TimeSystem(self._calendar)
        
        # Block signals to prevent valueChanged slot (_on_cal_changed) from overwriting
        # the calendar configuration properties before they are fully loaded into the UI.
        self._mph_spin.blockSignals(True)
        self._hpd_spin.blockSignals(True)
        self._start_day_spin.blockSignals(True)
        self._start_hour_spin.blockSignals(True)
        self._start_minute_spin.blockSignals(True)
        self._month_edit.blockSignals(True)
        
        self._mph_spin.setValue(self._calendar.minutes_per_hour)
        self._hpd_spin.setValue(self._calendar.hours_per_day)
        
        # Update spinbox ranges before setting start_hour/start_minute
        self._start_hour_spin.setRange(0, max(0, self._calendar.hours_per_day - 1))
        self._start_minute_spin.setRange(0, max(0, self._calendar.minutes_per_hour - 1))
        
        self._start_day_spin.setValue(self._calendar.start_day)
        self._start_hour_spin.setValue(self._calendar.start_hour)
        self._start_minute_spin.setValue(self._calendar.start_minute)
        
        self._month_edit.setText(", ".join(self._calendar.month_names))
        
        self._mph_spin.blockSignals(False)
        self._hpd_spin.blockSignals(False)
        self._start_day_spin.blockSignals(False)
        self._start_hour_spin.blockSignals(False)
        self._start_minute_spin.blockSignals(False)
        self._month_edit.blockSignals(False)
        
        # Load Events
        self._table.setRowCount(0)
        for event in sorted(events, key=lambda x: x.get("trigger_minute", 0)):
            self._add_event_row(event)
            
        self._update_preview_all()
        self._table.blockSignals(False)

    def collect_data(self) -> tuple[list[dict], dict]:
        """Return (list of events, calendar metadata dict)."""
        # Calendar
        self._calendar.minutes_per_hour = self._mph_spin.value()
        self._calendar.hours_per_day = self._hpd_spin.value()
        self._calendar.start_day = self._start_day_spin.value()
        self._calendar.start_hour = self._start_hour_spin.value()
        self._calendar.start_minute = self._start_minute_spin.value()
        
        raw_months = self._month_edit.text().strip()
        if raw_months:
            self._calendar.month_names = [m.strip() for m in raw_months.split(",") if m.strip()]
        
        meta = {"calendar_config": self._calendar.to_json()}
        
        # Events
        events = []
        for row in range(self._table.rowCount()):
            day_w = self._table.cellWidget(row, 0)
            hour_w = self._table.cellWidget(row, 1)
            min_w = self._table.cellWidget(row, 2)
            
            if not day_w or not hour_w or not min_w: continue
            
            day = int(day_w.value())
            hour = int(hour_w.value())
            minute = int(min_w.value())
            
            # Use current time system to convert components to absolute mins
            trigger_min = self._time_system.components_to_minutes(day, hour, minute)
            
            it_title = self._table.item(row, 3)
            it_desc = self._table.item(row, 4)
            if not it_title or not it_desc: continue
            
            title = it_title.text()
            description = it_desc.text()
            event_id = it_title.data(Qt.UserRole) or str(uuid.uuid4())
            
            events.append({
                "event_id": event_id,
                "trigger_minute": trigger_min,
                "title": title,
                "description": description
            })
        return events, meta

    # ------------------------------------------------------------------
    # Implementation
    # ------------------------------------------------------------------

    def _add_event_row(self, event: dict | None = None) -> None:
        row = self._table.rowCount()
        self._table.insertRow(row)
        
        trigger_min = event.get("trigger_minute", 0) if event else 0
        day, hour, minute = self._time_system.minutes_to_components(trigger_min)
        
        day_spin = QSpinBox()
        day_spin.setRange(1, 99999)
        day_spin.setValue(day)
        
        hour_spin = QSpinBox()
        hour_spin.setRange(0, max(0, self._calendar.hours_per_day - 1))
        hour_spin.setValue(hour)
        
        min_spin = QSpinBox()
        min_spin.setRange(0, max(0, self._calendar.minutes_per_hour - 1))
        min_spin.setValue(minute)
        
        for s in (day_spin, hour_spin, min_spin):
            s.valueChanged.connect(lambda _: self._update_preview(row))
            s.valueChanged.connect(lambda _: self.changed.emit())
            
        set_cell_widget(self._table, row, 0, day_spin)
        set_cell_widget(self._table, row, 1, hour_spin)
        set_cell_widget(self._table, row, 2, min_spin)
        
        title_text = event.get("title", tr("new_event")) if event else tr("new_event")
        it_title = QTableWidgetItem(title_text)
        it_title.setIcon(self.style().standardIcon(self.style().StandardPixmap.SP_FileDialogDetailedView))
        it_title.setData(Qt.UserRole, event.get("event_id") if event else str(uuid.uuid4()))
        
        it_desc = QTableWidgetItem(event.get("description", "") if event else "")
        
        self._table.setItem(row, 3, it_title)
        self._table.setItem(row, 4, it_desc)
        self._update_preview(row)

    def _update_preview(self, row: int) -> None:
        day_w = self._table.cellWidget(row, 0)
        hour_w = self._table.cellWidget(row, 1)
        min_w = self._table.cellWidget(row, 2)
        if not day_w or not hour_w or not min_w: return
        
        day = int(day_w.value())
        hour = int(hour_w.value())
        minute = int(min_w.value())
        
        total_mins = self._time_system.components_to_minutes(day, hour, minute)
        time_str = format_time(self._time_system, total_mins)
        
        it_title = self._table.item(row, 3)
        if it_title:
            it_title.setToolTip(f"{tr('triggers_at')} {time_str}")

    def _update_preview_all(self) -> None:
        for r in range(self._table.rowCount()):
            self._update_preview(r)
        self._preview_label.setText(format_time(self._time_system, 0))

    @Slot()
    def _on_cal_changed(self) -> None:
        self._calendar.minutes_per_hour = self._mph_spin.value()
        self._calendar.hours_per_day = self._hpd_spin.value()
        self._calendar.start_day = self._start_day_spin.value()
        self._calendar.start_hour = self._start_hour_spin.value()
        self._calendar.start_minute = self._start_minute_spin.value()
        
        raw_months = self._month_edit.text().strip()
        if raw_months:
            self._calendar.month_names = [m.strip() for m in raw_months.split(",") if m.strip()]
            # One length per month: keep the known ones, 30 days for an added month.
            n = len(self._calendar.month_names)
            kept = list(self._calendar.days_per_month)[:n]
            self._calendar.days_per_month = kept + [30] * (n - len(kept))

        self._time_system = self._TimeSystem(self._calendar)
        
        # Update start hour/start minute ranges based on hpd/mph values
        self._start_hour_spin.setRange(0, max(0, self._calendar.hours_per_day - 1))
        self._start_minute_spin.setRange(0, max(0, self._calendar.minutes_per_hour - 1))
        
        # Update all spinbox ranges
        for r in range(self._table.rowCount()):
            h_spin = self._table.cellWidget(r, 1)
            m_spin = self._table.cellWidget(r, 2)
            if h_spin: h_spin.setRange(0, max(0, self._calendar.hours_per_day - 1))
            if m_spin: m_spin.setRange(0, max(0, self._calendar.minutes_per_hour - 1))
            self._update_preview(r)
        
        self._preview_label.setText(format_time(self._time_system, 0))
        self.changed.emit()

    @Slot()
    def _on_add_clicked(self) -> None:
        self._add_event_row()
        self.changed.emit()

    @Slot()
    def _on_delete_clicked(self) -> None:
        for r in reversed(selected_rows(self._table)):
            self._table.removeRow(r)
        self.changed.emit()

    def context_targets(self):
        return [(self._table, self._on_delete_clicked)]

    def context_add(self, under=None) -> None:
        self._on_add_clicked()

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if self._table.signalsBlocked():
            return

        selected = self._table.selectedItems()
        if len(selected) > 1 and item in selected:
            self._table.blockSignals(True)
            new_text = item.text()
            col = item.column()
            for other in selected:
                if other != item and other.column() == col:
                    # Column 0,1,2 are spinboxes, so handle only 3 and 4
                    if other.column() >= 3:
                        other.setText(new_text)
            self._table.blockSignals(False)

        self.changed.emit()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Delete:
            focus_widget = QApplication.focusWidget()
            if isinstance(focus_widget, (QLineEdit, QTextEdit, QPlainTextEdit)):
                super().keyPressEvent(event)
                return
            if selected_rows(self._table):
                self._on_delete_clicked()
                return
            super().keyPressEvent(event)
        elif event.key() == Qt.Key_Return or event.key() == Qt.Key_Enter:
            self._on_add_clicked()
        else:
            super().keyPressEvent(event)

