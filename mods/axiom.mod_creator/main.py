"""mods/axiom.mod_creator/main.py

Official mod: axiom.mod_creator. Writes mods with the LLM (`axiom mods generate`, web UI).
"""

from __future__ import annotations

from axiom.kernel.context import ModContext
from mods.axiom.mod_creator import creator


def init(ctx: ModContext) -> None:
    """Service `mod_creator`: `generate_mod`, `change_mod`, `can_change`, `fix_mod`, `apply_generated_mod`, `start_applied_mod`,
    `get_default_staged_mods_dir`, `ModTestsFailedError` (see creator.py)."""
    ctx.register_service("mod_creator", creator)
