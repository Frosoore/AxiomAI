"""mods/axiom.help_system/main.py

Implementation of official Integrated Help & Tooltips mod for Axiom AI.
Registers the 'help_system' service and manages lifecycle (installing tooltip gate,
providing access to documentation dialogs).
"""

from __future__ import annotations

from typing import Any

from axiom.kernel.context import ModContext
from axiom.logger import logger


class HelpSystemService:
    """Public service exposed by axiom.help_system."""

    def __init__(self, ctx: ModContext) -> None:
        self._ctx = ctx

    def get_pages(self) -> dict[str, tuple[str, ...]]:
        """Return the documentation pages registry."""
        from mods.axiom.help_system.ui import help_system
        return help_system.PAGES

    def contents(self) -> dict[str, Any]:
        """What another interface needs: pages, tutorials, and those already seen."""
        from axiom.config import load_config
        from mods.axiom.help_system.tutorials import TUTORIALS, done
        from mods.axiom.help_system.ui import help_system
        return {"pages": help_system.PAGES, "tutorials": TUTORIALS, "done": done(load_config())}

    def mark_done(self, tutorial: str) -> None:
        from mods.axiom.help_system.tutorials import mark_done
        mark_done(tutorial)

    def install_gate(self, app: Any = None) -> None:
        """Install tooltip gate on the given or current QApplication."""
        try:
            from PySide6.QtWidgets import QApplication
            from mods.axiom.help_system.ui import help_system
        except ImportError:
            return
        target_app = app or QApplication.instance()
        if target_app is not None:
            help_system.install_tooltip_gate(target_app)

    def uninstall_gate(self, app: Any = None) -> None:
        """Uninstall tooltip gate."""
        try:
            from PySide6.QtWidgets import QApplication
            from mods.axiom.help_system.ui import help_system
        except ImportError:
            return
        target_app = app or QApplication.instance()
        if target_app is not None:
            help_system.uninstall_tooltip_gate(target_app)

    def is_available(self) -> bool:
        """Return True when service is active."""
        return True


_service_instance: HelpSystemService | None = None


def get_service() -> HelpSystemService | None:
    """Return active HelpSystemService instance if mod is loaded."""
    from axiom.kernel.registry import get_active_registry
    reg = get_active_registry()
    if reg is not None:
        svc = reg.get_service("help_system")
        if svc is not None:
            return svc
    return _service_instance


def init(ctx: ModContext) -> None:
    """Mod entry point (headless-safe: PySide6 is imported lazily only when Qt is running)."""
    global _service_instance
    service = HelpSystemService(ctx)
    _service_instance = service
    ctx.register_service("help_system", service)

    # Automatically install the tooltip gate if PySide6 and QApplication are active
    try:
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance()
        if app is not None:
            service.install_gate(app)
    except ImportError:
        logger.debug("PySide6 not installed; axiom.help_system running in headless mode.")

    def _teardown() -> None:
        global _service_instance
        service.uninstall_gate()
        if _service_instance is service:
            _service_instance = None

    ctx.on_cleanup(_teardown)
    logger.info("Mod 'axiom.help_system' initialized successfully.")
