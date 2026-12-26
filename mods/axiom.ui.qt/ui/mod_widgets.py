"""ui/mod_widgets.py

The tabs mods contribute to a QTabWidget (slots ``axiom.ui.qt:sidebar_widget`` and
``axiom.ui.qt:settings_tab``). Official mods have no other way in (D2).

A contribution is a QWidget class, a ``(title, class)`` pair, or a dict with ``title`` and
``widget`` (a class) or ``factory(config)``. Never a widget already built: Qt destroys it with
the window, and the next one could not show it. Optional class attributes:
``title_key`` (translated title), ``widget_id`` / ``tab_id``, ``order`` (place among the tabs,
default 100; the application's own tabs start at 0) and ``help_ref`` (help entry of the tab).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtWidgets import QTabWidget, QWidget

from core.localization import tr

_DEFAULT_ORDER = 100


class _ModTab:
    def __init__(self, mod_id: str, item: Any, widget: QWidget, title: str, order: int) -> None:
        self.mod_id, self.item, self.widget, self.title, self.order = mod_id, item, widget, title, order

    @property
    def tab_id(self) -> str:
        return getattr(self.widget, "tab_id", "") or getattr(self.widget, "widget_id", "")

    def label(self) -> str:
        key = getattr(self.widget, "title_key", None)
        return tr(key) if key else self.title


class ModTabs:
    """Keeps the contributed tabs of ``tabs`` in step with the running mods."""

    def __init__(self, tabs: QTabWidget, slot: str, on_added: Callable[[QWidget], None] | None = None) -> None:
        self._tabs = tabs
        self._slot = slot
        self._on_added = on_added
        self._entries: list[_ModTab] = []
        self._own_order: dict[QWidget, int] = {}

    def add_own(self, widget: QWidget, title: str, order: int = 0) -> None:
        """Add a tab of the application itself."""
        self._own_order[widget] = order
        self._tabs.addTab(widget, title)

    def widgets(self) -> list[QWidget]:
        return [e.widget for e in self._entries]

    def get(self, tab_id: str) -> QWidget | None:
        return next((e.widget for e in self._entries if e.tab_id == tab_id), None)

    def sync(self, config: Any) -> None:
        """Add the tabs of the mods in use, remove the others."""
        from axiom.kernel.loader import is_mod_usable
        from axiom.kernel.registry import get_active_registry

        registry = get_active_registry()
        wanted = [
            (mod_id, item)
            for mod_id, item in (registry.get_slot_entries(self._slot) if registry else [])
            if not mod_id or is_mod_usable(mod_id, config, registry)
        ]
        for entry in list(self._entries):
            if not any(entry.item is item for _, item in wanted):
                self._entries.remove(entry)
                self._tabs.removeTab(self._tabs.indexOf(entry.widget))
                entry.widget.deleteLater()
        for mod_id, item in wanted:
            if any(entry.item is item for entry in self._entries):
                continue
            try:
                self._add(mod_id, item, config)
            except (Exception, SystemExit) as err:  # sys.exit() would close the window
                registry.report_fault(mod_id, f"slot '{self._slot}'", err)

    def call(self, method: str, *args: Any) -> list[tuple[str, Any]]:
        """Call ``method`` on every contributed widget that has it: [(mod id, result)].
        An error is a fault of its mod, not of the application."""
        return [(entry.mod_id, value) for entry, value in self._ask(method, *args)]

    def _ask(self, method: str, *args: Any) -> list[tuple[_ModTab, Any]]:
        from axiom.kernel.registry import get_active_registry

        results = []
        for entry in list(self._entries):
            func = getattr(entry.widget, method, None)
            if not callable(func):
                continue
            try:
                results.append((entry, func(*args)))
            except (Exception, SystemExit) as err:  # sys.exit() would close the window
                registry = get_active_registry()
                if registry is None:
                    raise
                registry.report_fault(entry.mod_id, f"{method} of a tab in '{self._slot}'", err)
        return results

    def focus(self, config: Any) -> None:
        """Show the tab that asks for it (``wants_focus(config)``)."""
        for entry, wanted in self._ask("wants_focus", config):
            if wanted:
                self._tabs.setCurrentWidget(entry.widget)

    def retranslate(self) -> None:
        for entry in self._entries:
            self._tabs.setTabText(self._tabs.indexOf(entry.widget), entry.label())
        self.call("retranslate_ui")

    def _add(self, mod_id: str, item: Any, config: Any) -> None:
        title, built = "", False
        if isinstance(item, dict):
            title, built = item["title"], "widget" not in item
            made = item["factory"](config) if built else item["widget"]
        elif isinstance(item, tuple):
            title, made = item
        else:
            made = item
        if isinstance(made, type):
            title = title or made.__name__
            try:
                made = made(parent=self._tabs)
            except TypeError:
                made = made()
        elif not built:
            raise TypeError("a widget class (or a dict with a `factory`) is expected, not a widget already built")
        entry = _ModTab(mod_id, item, made, str(title), getattr(made, "order", _DEFAULT_ORDER))
        if self._on_added is not None:
            try:
                self._on_added(made)
            except Exception:
                made.deleteLater()
                raise
        orders = {e.widget: e.order for e in self._entries} | self._own_order
        position = sum(
            1 for i in range(self._tabs.count())
            if orders.get(self._tabs.widget(i), 0) <= entry.order
        )
        self._tabs.insertTab(position, made, entry.label())
        self._entries.append(entry)
        if getattr(made, "help_ref", None):
            from .help_bridge import doc_tab
            doc_tab(self._tabs, position, made.help_ref)
