"""ui/first_mods_dialog.py — first launch: which mods to use (DOC §4.4)."""

from __future__ import annotations

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QCommandLinkButton, QDialog, QLabel, QVBoxLayout, QWidget

from core.localization import tr

CHOICES = ("all", "minimal", "choose")


class FirstModsDialog(QDialog):
    """Three buttons; closing the window is the same as the first one."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.choice = "all"
        self.setWindowTitle(tr("first_mods_title"))
        self.setMinimumWidth(480)
        layout = QVBoxLayout(self)
        intro = QLabel(tr("first_mods_intro"))
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.buttons: dict[str, QCommandLinkButton] = {}
        for choice in CHOICES:
            button = QCommandLinkButton(tr(f"first_mods_{choice}"), tr(f"first_mods_{choice}_d"))
            button.setIcon(QIcon())  # the default arrow is black on a dark theme
            button.clicked.connect(lambda _=False, c=choice: self._choose(c))
            layout.addWidget(button)
            self.buttons[choice] = button

    def _choose(self, choice: str) -> None:
        self.choice = choice
        self.accept()


def ask_first_mods(parent: QWidget | None = None) -> str:
    """Ask, save and apply the choice. Returns "all", "minimal" or "choose"."""
    from axiom.config import load_config, save_config
    from axiom.kernel.loader import choose_mods, disable_mod_hot

    dialog = FirstModsDialog(parent)
    dialog.exec()
    config = load_config()
    turned_off = choose_mods(config, "minimal" if dialog.choice == "minimal" else "all")
    save_config(config)
    for mod_id in turned_off:
        disable_mod_hot(mod_id)
    return dialog.choice
