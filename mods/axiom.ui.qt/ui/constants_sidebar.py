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
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)
from core.localization import fmt_num, tr

from .mod_extensions import ModExtensionsBox
from .mod_widgets import ModTabs
from .theme import look


def _groups(snapshots: list) -> tuple[list, list, list]:
    """The player(s), who is in the same place, and everybody else (factions last)."""
    rows = [s for s in snapshots if isinstance(s, dict)]
    players = [s for s in rows if s.get("entity_type") == "player"]
    places = {(s.get("stats") or {}).get("Location") for s in players} - {None, ""}
    others = [s for s in rows if s not in players]
    near = [s for s in others if (s.get("stats") or {}).get("Location") in places]
    far = [s for s in others if s not in near]
    return players, near, sorted(far, key=lambda s: s.get("entity_type") == "faction")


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
        self.setMinimumWidth(220)
        self.setMaximumWidth(360)
        self._far_open = False
        self._setup_ui()

    # ------------------------------------------------------------------
    # Setup
    # ------------------------------------------------------------------

    def _setup_ui(self) -> None:
        from PySide6.QtWidgets import QTabWidget
        layout = QVBoxLayout(self)
        layout.setSpacing(4)
        layout.setContentsMargins(0, 0, 0, 0)

        self._tabs = QTabWidget()
        look(self._tabs, "side")
        
        # Stats Tab
        self._stats_scroll = QScrollArea()
        self._stats_scroll.setWidgetResizable(True)
        self._stats_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._stats_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._stats_content = QWidget()
        self._entities_layout = QVBoxLayout(self._stats_content)
        self._entities_layout.setSpacing(10)
        self._entities_layout.setContentsMargins(10, 10, 10, 10)
        self._entities_layout.addStretch()
        self._stats_scroll.setWidget(self._stats_content)
        
        self._mod_tabs = ModTabs(self._tabs, "axiom.ui.qt:sidebar_widget")
        self._mod_tabs.add_own(self._stats_scroll, tr("sidebar_people"))
        from .help_bridge import doc_tab
        doc_tab(self._tabs, 0, "tabletop.sidebar_stats")
        self.extensions = ModExtensionsBox(self)  # the game screen shows it on the other side
        layout.addWidget(self._tabs, 1)
        layout.addWidget(self.extensions)
        self.update_mod_visibility()

    def update_mod_visibility(self, config=None) -> None:
        """Show the tabs of the mods in use (axiom.ui.qt:sidebar_widget)."""
        from axiom.config import load_config
        if config is not None:
            self._config = config
        self._mod_tabs.sync(self._config or load_config())

    def retranslate_ui(self) -> None:
        """Refresh the titles of the tabs."""
        stats_idx = self._tabs.indexOf(self._stats_scroll)
        if stats_idx != -1:
            self._tabs.setTabText(stats_idx, tr("sidebar_people"))
        self._mod_tabs.retranslate()

    @Slot(list)
    def refresh(self, entity_snapshots: list[dict]) -> None:
        """Rebuild the cards: the player, who is there, and the others on demand."""
        while self._entities_layout.count() > 1:  # all but the trailing stretch
            item = self._entities_layout.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()

        players, near, far = _groups(entity_snapshots or [])
        for snap in players:
            self._add(self._card(snap, player=True))
        if near:
            self._add(look(QLabel(tr("web_people_here")), "heading"))
            for snap in near:
                self._add(self._card(snap))
        if far:
            from .help_bridge import doc

            box = QWidget()
            cards = QVBoxLayout(box)
            cards.setContentsMargins(0, 0, 0, 0)
            for snap in far:
                cards.addWidget(self._card(snap))
            title = tr("web_people_elsewhere" if players else "web_people_others", count=len(far))
            fold = look(doc(QPushButton(), "tabletop.elsewhere"), "link")

            def show(opened: bool) -> None:
                self._far_open = opened
                fold.setText(("▾ " if opened else "▸ ") + title)
                box.setVisible(opened)

            fold.setCheckable(True)
            fold.setChecked(self._far_open)
            fold.toggled.connect(show)
            self._add(fold)
            self._add(box)
            show(self._far_open)

    def _add(self, widget: QWidget) -> None:
        self._entities_layout.insertWidget(self._entities_layout.count() - 1, widget)

    @staticmethod
    def _card(snap: dict, *, player: bool = False) -> QFrame:
        """A character: the gauges first, then the other stats."""
        card = look(QFrame(), "row")
        box = QVBoxLayout(card)
        box.setContentsMargins(12, 10, 12, 12)
        box.setSpacing(6)

        def line(left: str, right: str, left_look: str = "", right_look: str = "") -> None:
            row = QHBoxLayout()
            for text, name in ((left, left_look), (right, right_look)):
                label = QLabel(text)
                label.setTextFormat(Qt.TextFormat.PlainText)
                label.setWordWrap(True)
                if name:
                    look(label, name)
                row.addWidget(label, 0 if name == right_look and text == right else 1)
            row.itemAt(1).widget().setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            row.itemAt(1).widget().setMaximumWidth(170)
            box.addLayout(row)

        words: dict = snap.get("words") or {}  # names in the player's language
        kind = snap.get("entity_type") or ""
        name = str(snap.get("name", snap.get("entity_id", "?")))
        line(words.get(name, name), tr("web_you") if player else tr(f"entity_{kind}") if kind not in ("", "npc") else "",
             "name", "muted")
        stats = {k: v for k, v in (snap.get("stats") or {}).items() if not str(k).startswith("__")}
        gauges = snap.get("gauges") or {}
        rest = []
        for key, value in stats.items():
            bar = _gauge(value, gauges.get(key))
            if key == "Location":
                if not player:  # the player's is at the top of the story
                    rest.insert(0, (tr("stat_location"), str(snap.get("location_name") or value)))
            elif bar is None:
                rest.append((words.get(key, key), words.get(str(value), fmt_num(value))))
            else:
                line(words.get(key, key), fmt_num(round(float(value))), "", "value")
                box.addWidget(bar)
        for key, value in rest:
            line(key, value, "", "value")
        for note in snap.get("notes") or []:  # added by mods: what they think of the player...
            line(note["title"], note["text"], "", {"good": "good", "bad": "bad"}.get(note["tone"], "value"))
            if note["detail"]:
                why = look(QLabel(note["detail"]), "muted")
                why.setTextFormat(Qt.TextFormat.PlainText)
                why.setWordWrap(True)
                box.addWidget(why)
        return card

    @Slot(dict)
    def refresh_inventory(self, inventory_data: dict) -> None:
        """Hand the inventory to the contributed tabs that show it."""
        self._mod_tabs.call("refresh_inventory", inventory_data)

    @Slot(list)
    def refresh_timeline(self, timeline_events: list[dict]) -> None:
        """Hand the timeline to the contributed tabs that show it."""
        self._mod_tabs.call("refresh_timeline", timeline_events)
