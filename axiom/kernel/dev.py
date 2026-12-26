"""axiom/kernel/dev.py

Mod Development Hot-Reload Mode (`axiom mod dev`).
Watches a mod directory for changes, cleans up registered hooks/slots/patches
via ModContext.cleanup() (Rule D11), revalidates mod.toml, and hot-reloads the Python module.
"""

from __future__ import annotations

from collections.abc import Callable
import importlib
import importlib.util
import os
from pathlib import Path
import sys
import time
from typing import Any

from axiom.kernel.settings import ModSettings, load_config
from axiom.kernel.context import ModContext
from axiom.kernel.manifest import ManifestError, ModManifest, parse_manifest_file
from axiom.kernel.registry import KernelRegistry, SlotRule
from axiom.logger import logger


_EXCLUDED_PARTS = {"__pycache__", ".pytest_cache", ".git", ".DS_Store"}


def get_mod_tree_signature(mod_dir: Path) -> tuple[tuple[str, float], ...]:
    """Return sorted (relative_path, mtime) pairs so edits, additions, AND deletions trigger reload."""
    entries: list[tuple[str, float]] = []
    for p in mod_dir.rglob("*"):
        if not p.is_file():
            continue
        if any(part in _EXCLUDED_PARTS for part in p.relative_to(mod_dir).parts):
            continue
        try:
            entries.append((p.relative_to(mod_dir).as_posix(), p.stat().st_mtime))
        except OSError:
            pass
    entries.sort()
    return tuple(entries)


def get_mod_tree_mtime(mod_dir: Path) -> float:
    """Return the maximum modification timestamp among relevant files in mod_dir."""
    sig = get_mod_tree_signature(mod_dir)
    return max((m for _, m in sig), default=0.0)


def reload_mod_instance(
    mod_dir: Path,
    registry: KernelRegistry,
    current_ctx: ModContext | None = None,
    config: ModSettings | None = None,
) -> tuple[ModManifest, ModContext, Any]:
    """Clean up existing mod context and reload the mod afresh."""
    from axiom.kernel.patcher import PatchingDuringStepError, is_patching_locked, reinstall_patches
    if is_patching_locked():
        raise PatchingDuringStepError("Cannot reload a mod while a turn step is executing.")

    # 1. Clean up existing context if provided (Rule D11)
    if current_ctx is not None:
        try:
            current_ctx.cleanup()
        except Exception as err:
            logger.warning("[ModDev] Error during context cleanup: %s", err)

    # 2. Invalidate import caches & revalidate manifest
    importlib.invalidate_caches()
    manifest_file = mod_dir / "mod.toml"
    if not manifest_file.is_file():
        raise ManifestError(f"Missing mod.toml in {mod_dir}")

    from axiom.kernel.api import KERNEL_API
    manifest = parse_manifest_file(manifest_file)
    if manifest.axiom_api != KERNEL_API:
        raise ManifestError(
            f"Mod '{manifest.id}' requires axiom_api={manifest.axiom_api}; kernel provides {KERNEL_API}."
        )

    new_ctx = ModContext(manifest, registry, config)

    # Re-declare any slots provided by this mod (through the context: undone on cleanup)
    for slot_name, rule_str in getattr(manifest, "provides_slots", {}).items():
        try:
            rule = SlotRule(rule_str.lower())
        except ValueError:
            rule = SlotRule.COLLECT
        new_ctx.declare_slot(slot_name, rule)

    # 3. Reload module
    from axiom.kernel.importer import register_mod_root
    register_mod_root(manifest.id, mod_dir)

    from axiom.kernel.loader import check_manifest_schema, register_manifest_schema

    main_py = mod_dir / "main.py"
    module = None
    if main_py.is_file():
        module_name = f"axiom_mod_{manifest.id.replace('.', '_').replace('-', '_')}"
        spec = importlib.util.spec_from_file_location(
            module_name, main_py, submodule_search_locations=[str(mod_dir)]
        )
        if spec is None or spec.loader is None:
            new_ctx.cleanup()
            raise ImportError(f"Failed to create spec for {main_py}")
        # Drop stale submodules so edited helper files are reloaded too.
        pkg_prefix = f"mods.{manifest.id}"
        pkg_underscored = f"mods.{manifest.id.replace('.', '_')}"
        def _purge_mod_sys_modules() -> None:
            for name in [
                n for n in sys.modules
                if n == module_name or n.startswith(module_name + ".")
                or n == pkg_prefix or n.startswith(pkg_prefix + ".")
                or n == pkg_underscored or n.startswith(pkg_underscored + ".")
            ]:
                sys.modules.pop(name, None)

        _purge_mod_sys_modules()
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        try:
            register_manifest_schema(manifest, mod_dir, new_ctx)
            spec.loader.exec_module(module)
            if hasattr(module, "init") and callable(module.init):
                module.init(new_ctx)
            check_manifest_schema(manifest)
        except BaseException:
            new_ctx.cleanup()  # a broken edit must not leave half a mod registered
            _purge_mod_sys_modules()
            raise
        reinstall_patches((module_name, pkg_prefix, pkg_underscored))

    logger.info("[ModDev] Reloaded mod %s successfully.", manifest.id)
    return manifest, new_ctx, module


def poll_mod_once(
    mod_dir: Path | str,
    last_mtime: float,
    current_ctx: ModContext | None,
    registry: KernelRegistry,
    config: ModSettings | None = None,
    *,
    last_signature: tuple[tuple[str, float], ...] | None = None,
) -> tuple[float, bool, ModContext | None]:
    """Check if mod files changed, and reload if so.

    Returns:
        (new_mtime, reloaded_bool, updated_context)
    """
    path = Path(mod_dir).resolve()
    current_sig = get_mod_tree_signature(path)
    current_mtime = max((m for _, m in current_sig), default=0.0)

    if last_signature is not None:
        if current_sig == last_signature:
            return last_mtime, False, current_ctx
    elif current_mtime <= last_mtime and last_mtime > 0:
        return last_mtime, False, current_ctx

    try:
        _, new_ctx, _ = reload_mod_instance(path, registry, current_ctx, config)
        return current_mtime, True, new_ctx
    except Exception as exc:
        logger.error("[ModDev] Failed to reload mod: %s", exc)
        raise


def watch_mod(
    mod_dir: Path | str,
    interval: float = 1.0,
    on_event: Callable[[str], None] = print,
    should_stop: Callable[[], bool] | None = None,
    registry: KernelRegistry | None = None,
) -> None:
    """Watch mod directory and hot-reload upon file save.

    Args:
        mod_dir: Directory containing mod.toml and main.py.
        interval: Polling frequency in seconds.
        on_event: Notification callback.
        should_stop: Optional predicate to terminate loop (useful for tests).
        registry: Optional custom KernelRegistry (creates fresh one if None).
    """
    path = Path(mod_dir).resolve()
    if not path.is_dir():
        raise FileNotFoundError(f"Mod directory does not exist: {path}")

    if registry is None:
        registry = KernelRegistry(activate=False)

    config = load_config()
    current_ctx: ModContext | None = None
    last_mtime: float = 0.0
    last_sig: tuple[tuple[str, float], ...] | None = None
    first = True

    on_event(f"[ModDev] Watching mod directory: {path}")

    try:
        while True:
            if should_stop is not None and should_stop():
                return

            try:
                cur_sig = get_mod_tree_signature(path)
                new_mtime, reloaded, updated_ctx = poll_mod_once(
                    path,
                    last_mtime,
                    current_ctx,
                    registry,
                    config,
                    last_signature=last_sig,
                )
                if reloaded:
                    current_ctx = updated_ctx
                    last_mtime = new_mtime
                    last_sig = cur_sig
                    mod_id = current_ctx.mod_id if current_ctx else "unknown"
                    if first:
                        on_event(f"[ModDev] Initialized mod '{mod_id}' successfully.")
                    else:
                        on_event(f"[ModDev] Reloaded mod {mod_id} successfully.")
            except Exception as err:
                # Advance signature/mtime & clear cleaned-up context so watch_mod awaits a real edit
                # instead of spam-looping every interval (M4).
                current_ctx = None
                last_sig = get_mod_tree_signature(path)
                last_mtime = max((m for _, m in last_sig), default=0.0)
                on_event(f"[ModDev] Error (awaiting fix): {err}")

            first = False
            time.sleep(interval)
    finally:
        if current_ctx is not None:
            current_ctx.cleanup()
