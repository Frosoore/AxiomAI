"""ui/first_mods_dialog.py — first launch: which mods to use (DOC §4.4)."""

from __future__ import annotations

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QCommandLinkButton, QComboBox, QDialog, QLabel, QVBoxLayout, QWidget

from core.localization import SUPPORTED_LANGUAGES, _current_language, set_language, tr

CHOICES = ("all", "minimal", "choose")


class FirstModsDialog(QDialog):
    """Three buttons; closing the window is the same as the first one."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.choice = "all"
        self.setMinimumWidth(480)
        layout = QVBoxLayout(self)
        self.language = _current_language()
        self.language_combo = QComboBox()
        for code, name in SUPPORTED_LANGUAGES.items():
            self.language_combo.addItem(name, code)
        self.language_combo.setCurrentIndex(max(0, self.language_combo.findData(self.language)))
        self.language_combo.currentIndexChanged.connect(self._on_language)
        layout.addWidget(self.language_combo)
        self._intro = intro = QLabel()
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.buttons: dict[str, QCommandLinkButton] = {}
        for choice in CHOICES:
            button = QCommandLinkButton("")
            button.setIcon(QIcon())  # the default arrow is black on a dark theme
            button.clicked.connect(lambda _=False, c=choice: self._choose(c))
            layout.addWidget(button)
            self.buttons[choice] = button
        self._retranslate()

    def _retranslate(self) -> None:
        self.setWindowTitle(tr("first_mods_title"))
        self._intro.setText(tr("first_mods_intro"))
        for choice, button in self.buttons.items():
            button.setText(tr(f"first_mods_{choice}"))
            button.setDescription(tr(f"first_mods_{choice}_d"))

    def _on_language(self) -> None:
        self.language = self.language_combo.currentData()
        set_language(self.language)
        self._retranslate()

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
    config.language = dialog.language
    turned_off = choose_mods(config, "minimal" if dialog.choice == "minimal" else "all")
    save_config(config)
    for mod_id in turned_off:
        disable_mod_hot(mod_id)
    return dialog.choice
