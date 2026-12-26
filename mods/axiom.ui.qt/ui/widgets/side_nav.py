"""ui/widgets/side_nav.py

The pages of a QTabWidget as a list on the left, under a few headings: ten tabs in a row cannot
be read. The tab widget stays in charge, so a mod adds its page as before.
"""

from __future__ import annotations

import unicodedata

from collections.abc import Callable, Sequence

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QAbstractButton, QLabel, QListWidget, QListWidgetItem, QTabWidget, QWidget

from core.localization import tr

from ..theme import look

_PAGE = Qt.ItemDataRole.UserRole


def _plain(text: str) -> str:
    """Without capitals nor accents: "memoire" finds "Mémoire"."""
    return "".join(c for c in unicodedata.normalize("NFD", text.lower()) if not unicodedata.combining(c))


class SideNav(QListWidget):
    """``groups``: ``[(key of the heading, "" for none; [tab ids])]``. ``tab_id(widget)`` names a
    page; the pages of no group come last, under "Mods"."""

    def __init__(self, tabs: QTabWidget, groups: Sequence[tuple[str, Sequence[str]]],
                 tab_id: Callable[[QWidget], str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._tabs, self._groups, self._tab_id = tabs, groups, tab_id
        self._wanted = ""
        look(self, "nav")
        self.setFixedWidth(230)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        look(tabs, "pages")
        tabs.tabBar().hide()
        tabs.currentChanged.connect(self._follow)
        self.currentItemChanged.connect(self._open)
        self.sync()

    def sync(self) -> None:
        """Read the pages again: a mod added one, or the language changed."""
        self.blockSignals(True)
        self.clear()
        pages = {self._tab_id(self._tabs.widget(i)): i for i in range(self._tabs.count())
                 if self._tabs.isTabVisible(i)}
        listed = {page for _, ids in self._groups for page in ids}
        for heading, ids in (*self._groups, ("menu_mods", [p for p in pages if p not in listed])):
            found = [pages[p] for p in ids if p in pages and self._matches(self._tabs.widget(pages[p]), pages[p])]
            if not found:
                continue
            if heading:
                title = QListWidgetItem(tr(heading))
                title.setFlags(Qt.ItemFlag.NoItemFlags)
                font = title.font()
                font.setPointSizeF(max(8.0, font.pointSizeF() - 1))
                font.setBold(True)
                title.setFont(font)
                self.addItem(title)
            for index in found:
                item = QListWidgetItem(self._tabs.tabText(index).replace("&&", "&"))
                item.setData(_PAGE, self._tabs.widget(index))
                item.setToolTip(self._tabs.tabToolTip(index))
                self.addItem(item)
        if self._wanted and not self.count():
            nothing = QListWidgetItem(tr("web_no_answer"))
            nothing.setFlags(Qt.ItemFlag.NoItemFlags)
            self.addItem(nothing)
        self.blockSignals(False)
        self._follow()

    def search(self, text: str) -> None:
        """Keep the pages that hold these words, and show the first one."""
        self._wanted = _plain(text.strip())
        self.sync()
        if self._wanted and self.currentItem() is None:
            first = next((self.item(i) for i in range(self.count()) if self.item(i).data(_PAGE) is not None), None)
            self.setCurrentItem(first)

    def _matches(self, page: QWidget, index: int) -> bool:
        if not self._wanted:
            return True
        words = [self._tabs.tabText(index)]
        for widget in page.findChildren(QWidget):
            if isinstance(widget, QLabel | QAbstractButton):
                words.append(widget.text())
        return self._wanted in _plain(" ".join(words))

    def _follow(self, _index: int = 0) -> None:
        page = self._tabs.currentWidget()
        self.blockSignals(True)
        self.setCurrentItem(next((self.item(i) for i in range(self.count()) if self.item(i).data(_PAGE) is page), None))
        self.blockSignals(False)

    def _open(self, item: QListWidgetItem | None, _old: QListWidgetItem | None = None) -> None:
        if item is not None and item.data(_PAGE) is not None:
            self._tabs.setCurrentWidget(item.data(_PAGE))
