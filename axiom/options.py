"""axiom/options.py

Options that a mod lets the player turn down to spare the computer or the AI: what they
cost, what is lost without them (TICKET-173).

A mod declares its options in the slot ``axiom.options:entries`` and reads them here. The mod
``axiom.options`` gathers them and holds the choices of the player; without it, every option
has its normal value.
"""

from __future__ import annotations

from typing import Any

SLOT = "axiom.options:entries"
SERVICE = "options"


def option_value(option_id: str, normal: Any) -> Any:
    """The value of an option ("mod.id:name") in this game; ``normal`` when nothing says otherwise."""
    from axiom.kernel.registry import get_active_registry

    registry = get_active_registry()
    service = registry.get_service(SERVICE) if registry is not None else None
    return normal if service is None else service.value(option_id, normal)
