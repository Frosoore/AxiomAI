"""
ui/constants_sidebar.py

Dynamic world-state sidebar for the Tabletop screen.

Displays all entity stats in real time, updated after every turn via
the refresh() slot which is connected to DbWorker.stats_loaded.

THREADING RULE: refresh() MUST only be called from the main thread via
the Signal/Slot mechanism.  Never call it directly from a worker thread.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Slot
from PySide6.QtWidgets import (
    QFormLayout,
    QGroupBox,
    QLabel,
    QProgressBar,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QVBoxLayout,
    QWidget,
)
from core.localization import tr

from .mod_extensions import ModExtensionsBox
from .mod_widgets import ModTabs


def _player_first(snapshots: list) -> list:
    """The player, then who is in the same place, then the others; factions last."""
    rows = [s for s in snapshots if isinstance(s, dict)]
    here = {(s.get("stats") or {}).get("Location") for s in rows if s.get("entity_type") == "player"} - {None, ""}

    def rank(s: dict) -> int:
        if s.get("entity_type") == "player":
            return 0
        if (s.get("stats") or {}).get("Location") in here:
            return 1
        return 3 if s.get("entity_type") == "faction" else 2

    return sorted(rows, key=rank)


def _gauge(value, limits) -> QProgressBar | None:
    """A thin bar under a stat that has a maximum, as on the web page."""
    if limits is None:
        return None
    try:
        low, high = limits
        part = (float(value) - low) / (high - low)
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    bar = QProgressBar()
    bar.setRange(0, 100)
    bar.setValue(round(100 * max(0.0, min(1.0, part))))
    bar.setTextVisible(False)
    bar.setFixedHeight(5)
    bar.setStyleSheet("QProgressBar { background: #313244; border: none; border-radius: 2px; }"
                      "QProgressBar::chunk { background: #a6e3a1; border-radius: 2px; }")
    return bar


class ConstantsSidebar(QWidget):
    """Live entity stats panel for the Tabletop screen.

    Updated via the refresh() slot which is connected to
    DbWorker.stats_loaded after every Arbitrator turn and rewind.
    """

    def __init__(self, parent=None, config=None) -> None:
        super().__init__(parent)
        self._config = config
        self.setMinimumWidth(200)
        self.setMaximumWidth(320)
        self._setup_ui()

    # ------------------------------------------------------------------
    # Setup
    # ------------------------------------------------------------------

    def _setup_ui(self) -> None:
        from PySide6.QtWidgets import QTabWidget
        layout = QVBoxLayout(self)
        layout.setSpacing(4)
        layout.setContentsMargins(4, 4, 4, 4)

        self._header = QLabel(f"<b>{tr('sidebar_world')}</b>")
        layout.addWidget(self._header)

        self._tabs = QTabWidget()
        
        # Stats Tab
        self._stats_scroll = QScrollArea()
        self._stats_scroll.setWidgetResizable(True)
        self._stats_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._stats_content = QWidget()
        self._entities_layout = QVBoxLayout(self._stats_content)
        self._entities_layout.setSpacing(6)
        self._entities_layout.setContentsMargins(2, 2, 2, 2)
        self._entities_layout.addStretch()
        self._stats_scroll.setWidget(self._stats_content)
        
        self._mod_tabs = ModTabs(self._tabs, "axiom.ui.qt:sidebar_widget")
        self._mod_tabs.add_own(self._stats_scroll, tr("stats"))
        from .help_bridge import doc_tab
        doc_tab(self._tabs, 0, "tabletop.sidebar_stats")
        self.extensions = ModExtensionsBox()
        parts = QSplitter(Qt.Vertical)
        parts.addWidget(self._tabs)
        parts.addWidget(self.extensions)
        parts.setSizes([500, 400])
        layout.addWidget(parts, 1)
        self.update_mod_visibility()

    def update_mod_visibility(self, config=None) -> None:
        """Show the tabs of the mods in use (axiom.ui.qt:sidebar_widget)."""
        from axiom.config import load_config
        if config is not None:
            self._config = config
        self._mod_tabs.sync(self._config or load_config())

    def retranslate_ui(self) -> None:
        """Refresh tab titles and header."""
        self._header.setText(f"<b>{tr('sidebar_world')}</b>")
        stats_idx = self._tabs.indexOf(self._stats_scroll)
        if stats_idx != -1:
            self._tabs.setTabText(stats_idx, tr("stats"))
        self._mod_tabs.retranslate()

    @Slot(list)
    def refresh(self, entity_snapshots: list[dict]) -> None:
        """Rebuild the stats display from fresh entity snapshot data."""
        from core.localization import tr, fmt_num
        # Remove all existing widgets (except the trailing stretch)
        while self._entities_layout.count() > 1:
            item = self._entities_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        if not entity_snapshots:
            placeholder = QLabel(f"({tr('no_sessions')})")
            placeholder.setStyleSheet("color: gray;")
            self._entities_layout.insertWidget(0, placeholder)
            return

        for snap in _player_first(entity_snapshots):
            if not isinstance(snap, dict):
                continue
            entity_id: str = snap.get("entity_id", "unknown")
            name: str = snap.get("name", entity_id)
            entity_type: str = snap.get("entity_type", "")
            stats: dict = {k: v for k, v in (snap.get("stats") or {}).items() if not str(k).startswith("__")}
            words: dict = snap.get("words") or {}  # names in the player's language

            group_title = f"{name}"
            if entity_type:
                # Localize entity type
                translated_type = tr(f"entity_{entity_type}")
                # Use localized spacing
                from axiom.config import load_config
                lang = getattr(load_config(), "language", "en")
                if lang in ("zh", "ja", "ko"):
                    group_title += f"[{translated_type}]"
                else:
                    group_title += f" [{translated_type}]"
            group = QGroupBox(group_title)
            group.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            form = QFormLayout(group)
            form.setSpacing(2)

            if stats:
                for stat_key, stat_value in stats.items():
                    # Use stat_fmt if available
                    label_text = tr("stat_fmt", stat=words.get(stat_key, tr("stat_location") if stat_key == "Location" else stat_key), val="").rstrip(":").rstrip(" :").rstrip("：")
                    from axiom.config import load_config
                    lang = getattr(load_config(), "language", "en")
                    colon = "：" if lang in ("zh", "ja") else ":"
                    if lang == "fr": colon = " :"
                    
                    key_label = QLabel(label_text + colon)
                    key_label.setStyleSheet("font-size: 11px;")
                    shown = snap.get("location_name") if stat_key == "Location" else None
                    val_label = QLabel(shown or words.get(str(stat_value), fmt_num(stat_value)))
                    val_label.setWordWrap(True)
                    val_label.setStyleSheet("font-size: 11px; font-weight: bold;")
                    form.addRow(key_label, val_label)
                    bar = _gauge(stat_value, (snap.get("gauges") or {}).get(stat_key))
                    if bar is not None:
                        form.addRow(bar)
            else:
                form.addRow(QLabel(f"({tr('no_sessions')})"))

            # Insert before the trailing stretch
            insert_idx = max(0, self._entities_layout.count() - 1)
            self._entities_layout.insertWidget(insert_idx, group)

    @Slot(dict)
    def refresh_inventory(self, inventory_data: dict) -> None:
        """Hand the inventory to the contributed tabs that show it."""
        self._mod_tabs.call("refresh_inventory", inventory_data)

    @Slot(list)
    def refresh_timeline(self, timeline_events: list[dict]) -> None:
        """Hand the timeline to the contributed tabs that show it."""
        self._mod_tabs.call("refresh_timeline", timeline_events)
