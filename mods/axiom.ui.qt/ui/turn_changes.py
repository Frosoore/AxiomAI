"""ui/turn_changes.py

What the last turn counted (stats, objects, place), told under the story and corrected by a
click: the AI sometimes counts what did not happen. The engine does the work
(``axiom.turn_changes``); here are the words.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QCheckBox, QDialog, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from core.localization import fmt_num, tr

from .theme import look

_ERRORS = {"too_old": "changes_too_old", "moved_on": "changes_moved_on"}


def told(change: dict[str, Any], *, who: bool = True) -> str:
    """One change in a few words: "Ysa · Health: 80 → 72", "Ysa: + 2 Plate"."""
    name = change.get("entity_name") if who else ""
    if change["kind"] == "stat":
        before, after = str(change["before"]), str(change["after"])
        value = " → ".join(fmt_num(v) if v else "—" for v in (before, after))
        return tr("stat_fmt", stat=f"{name} · {change['stat']}" if name else change["stat"], val=value)
    if change["kind"] == "item":
        item = " ".join(filter(None, (fmt_num(change["quantity"]) if change.get("quantity") not in (None, 1) else "",
                                      str(change.get("item_name") or ""))))
        source, target = change.get("from_name") or "", change.get("to_name") or ""
        if change.get("action") == "move":
            return tr("stat_fmt", stat=item, val=f"{source} → {target}")
        sign, holder = ("−", source or name) if change.get("action") == "remove" else ("+", target or name)
        return tr("stat_fmt", stat=holder, val=f"{sign} {item}") if who and holder else f"{sign} {item}"
    text = str(change.get("text") or change["kind"])
    return f"{name}: {text}" if name else text


def worth_telling(change: dict[str, Any], player: str) -> bool:
    """For the line under the story: what the player gained or lost, not every small drift."""
    if not change["counted"]:
        return False
    if change["kind"] != "stat":
        return True
    if change.get("entity_name") != player:
        return False
    try:
        return abs(float(change["after"]) - float(change["before"] or 0)) >= 1
    except ValueError:
        return True


def error_text(code: str) -> str:
    return tr(_ERRORS.get(code, "changes_failed"))


class ChangesDialog(QDialog):
    """One line per change; an unticked line stays, and can be ticked again."""

    counted_changed = Signal(int, bool)

    def __init__(self, changes: list[dict[str, Any]], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("changes_title"))
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)
        intro = look(QLabel(tr("changes_intro")), "muted")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        area = QScrollArea()
        area.setWidgetResizable(True)
        page = QWidget()
        rows = QVBoxLayout(page)
        self.boxes: list[QCheckBox] = []
        for change in changes:
            box = QCheckBox(told(change).replace("&", "&&"))
            box.setChecked(change["counted"])
            box.setEnabled(change["can_change"])
            self._strike(box, change["counted"])
            box.toggled.connect(lambda on, box=box, change=change: (
                self._strike(box, on), self.counted_changed.emit(change["id"], on)))
            rows.addWidget(box)
            self.boxes.append(box)
        rows.addStretch()
        area.setWidget(page)
        layout.addWidget(area, 1)
        close = look(QPushButton(tr("close")), "primary")
        close.clicked.connect(self.accept)
        layout.addWidget(close)

    @staticmethod
    def _strike(box: QCheckBox, counted: bool) -> None:
        font = box.font()
        font.setStrikeOut(not counted)
        box.setFont(font)
