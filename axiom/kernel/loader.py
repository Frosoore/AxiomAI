"""axiom/kernel/loader.py

Runtime loader for Axiom AI mods (.axmod archives or unpacked directories).
Instantiates ModContext and calls the mod entry point `init(ctx)`.

Main entry points:
- `discover_mods()`: installed mods, from the official mods folder (next to the
  installation) and the user mods folder (`axiom.paths.get_mods_dir()`), never from
  the current directory;
- `plan_modpack()`: what would load and why the rest would not, computed from the
  manifests without running any mod code (D13) — used by `axiom mods list`;
- `bootstrap_all_mods()`: loads a modpack into a registry and records the real status
  of every mod (`registry.load_state`);
- `get_kernel_registry()`: the process-wide registry, bootstrapped once (D-4);
- `disable_mod_hot()`: disables one loaded mod (at once, or "at next launch", D-5).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import importlib.util
import logging
import os
from pathlib import Path
import shutil
import sys
import threading
from typing import Any
import zipfile
import zlib

from axiom.kernel.settings import ModSettings
from axiom.kernel.api import KERNEL_API
from axiom.kernel.context import ModContext
from axiom.kernel.importer import register_mod_root, unregister_mod_root
from axiom.kernel.manifest import (
    ManifestError,
    ModManifest,
    load_manifest_from_archive,
    parse_manifest_file,
)
from axiom.kernel.registry import KernelRegistry, SlotRule
from axiom.logger import logger


class ModLoadError(Exception):
    """Raised when a mod cannot be loaded or initialized."""


_SAFE_MODE: bool = False


def set_safe_mode(enabled: bool) -> None:
    """Toggle kernel safe mode (§4.1, owner decision 2026-10-03): only the mods shipped
    with the installation that declare `[mod] safe_mode = true` are loaded — the
    interfaces and the minimal chat — whatever the user's choices. Nothing else."""
    global _SAFE_MODE
    _SAFE_MODE = bool(enabled)


def is_safe_mode() -> bool:
    """Return whether safe mode is active."""
    return _SAFE_MODE


def is_official_mod(mod_id: str) -> bool:
    """Deprecated: a name prefix does not make a mod official and grants nothing.

    Kept for backward compatibility of imports; no kernel decision uses it any more (D2).
    """
    return mod_id.startswith("axiom.") or mod_id.startswith("core.")


def get_user_mod_order(config: ModSettings | None) -> list[str]:
    """User load order (§8), stored in the mods config: mod_settings["axiom.kernel"]["mod_order"]
    (a top-level mod_settings["mod_order"] list is accepted too)."""
    if config is None or not isinstance(getattr(config, "mod_settings", None), dict):
        return []
    section = config.mod_settings.get("axiom.kernel")
    order = section.get("mod_order") if isinstance(section, dict) else None
    if order is None:
        order = config.mod_settings.get("mod_order")
    if isinstance(order, list):
        return [str(m) for m in order]
    return []


def set_user_mod_order(config: ModSettings, order: list[str]) -> None:
    """Store the user load order in the mods config (caller saves the config)."""
    config.mod_settings.setdefault("axiom.kernel", {})["mod_order"] = list(order)


def set_mod_enabled(config: ModSettings, mod_id: str, enabled: bool) -> None:
    """Persist a mod's enabled/disabled choice cleanly (also clearing legacy disabled_mods)."""
    config.mod_settings.setdefault(mod_id, {})["enabled"] = bool(enabled)
    disabled = getattr(config, "disabled_mods", None)
    if enabled and isinstance(disabled, list) and mod_id in disabled:
        config.disabled_mods = [m for m in disabled if m != mod_id]
    elif enabled and isinstance(disabled, set) and mod_id in disabled:
        disabled.discard(mod_id)


def _is_explicitly_disabled(mod_id: str, config: ModSettings | None) -> bool:
    """True when the user explicitly turned ``mod_id`` off in ``config``."""
    if config is None:
        return False
    disabled = getattr(config, "disabled_mods", None)
    if disabled and mod_id in disabled:
        return True
    settings = (getattr(config, "mod_settings", {}) or {}).get(mod_id, {})
    return isinstance(settings, dict) and settings.get("enabled") is False


# Ids of discovered mods whose manifest says `[mod] enabled_by_default = false`
# (example / opt-in mods): off until the user enables them explicitly.
_DEFAULT_DISABLED: set[str] = set()


# Ids of discovered mods allowed in safe mode (shipped with the installation and
# declaring `[mod] safe_mode = true`).
_SAFE_MODE_ELIGIBLE: set[str] = set()

SAFE_MODE_REASON = (
    "Safe mode: only the interfaces, the AI providers and the minimal chat shipped with Axiom are loaded."
)


def is_safe_mode_eligible(manifest: ModManifest, path: Path | None) -> bool:
    """`[mod] safe_mode = true` honoured only for a mod of the official folder: a third-party
    mod cannot put itself in the recovery mode meant to get away from it."""
    mod_section = manifest.raw_data.get("mod", {}) if isinstance(manifest.raw_data, dict) else {}
    if not (isinstance(mod_section, dict) and mod_section.get("safe_mode") is True):
        return False
    if path is None:
        return False
    return Path(path).resolve().parent == get_official_mods_dir()


def is_enabled_by_default(manifest: ModManifest) -> bool:
    """Manifest field `[mod] enabled_by_default` (default true)."""
    mod_section = manifest.raw_data.get("mod", {}) if isinstance(manifest.raw_data, dict) else {}
    return bool(mod_section.get("enabled_by_default", True)) if isinstance(mod_section, dict) else True


def is_mod_enabled_in_config(
    mod_id: str,
    config: ModSettings | None = None,
    manifest: ModManifest | None = None,
) -> bool:
    """User's persisted enable/disable choice (ignores safe mode so UIs can edit next-launch config)."""
    if config is not None:
        if hasattr(config, "disabled_mods") and getattr(config, "disabled_mods") and mod_id in config.disabled_mods:
            return False
        if hasattr(config, "mod_settings") and isinstance(config.mod_settings, dict):
            settings = config.mod_settings.get(mod_id, {})
            if isinstance(settings, dict) and "enabled" in settings:
                return bool(settings["enabled"])
    if manifest is not None:
        return is_enabled_by_default(manifest)
    return mod_id not in _DEFAULT_DISABLED


def is_mod_enabled(
    mod_id: str,
    config: ModSettings | None = None,
    manifest: ModManifest | None = None,
) -> bool:
    """Check if a mod is enabled by the user (and not in safe mode).

    This is the user's choice only; the real status (dependencies, conflicts,
    API, faults...) is given by `get_mod_status()` / `plan_modpack()`. Without an
    explicit choice, a mod declared `enabled_by_default = false` is off.
    """
    if is_safe_mode():
        if not _SAFE_MODE_ELIGIBLE:
            try:
                discover_mods()
            except Exception:
                pass
        return mod_id in _SAFE_MODE_ELIGIBLE
    return is_mod_enabled_in_config(mod_id, config, manifest)


def choose_mods(config: ModSettings, choice: str) -> list[str]:
    """Write in ``config`` the choice of an installation (DOC §4.4); the caller saves it.

    - ``"all"``: the mods shipped with Axiom are as intended by default;
    - ``"minimal"``: only the base stays on (what the safe mode keeps: interfaces, AI
      providers, minimal chat).
    Mods that stand in for others are never forced: they start when they are needed.
    Returns the ids turned off.
    """
    if choice not in ("all", "minimal"):
        raise ValueError(f"Unknown choice '{choice}': expected 'all' or 'minimal'.")
    turned_off = []
    for manifest, path in discover_mods():
        if manifest.ordering.fallback_for:
            # Neither forced on nor off by an earlier choice.
            config.mod_settings.get(manifest.id, {}).pop("enabled", None)
            continue
        if choice == "all":
            if path.resolve().parent == get_official_mods_dir() and is_enabled_by_default(manifest):
                set_mod_enabled(config, manifest.id, True)
        elif not is_safe_mode_eligible(manifest, path):
            if is_mod_enabled_in_config(manifest.id, config, manifest):
                turned_off.append(manifest.id)
            set_mod_enabled(config, manifest.id, False)
    return turned_off


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------

def get_official_mods_dir() -> Path:
    """Folder of the mods shipped with the installation: the repository `mods/`, or
    `axiom/bundled_mods/` in the pip package (see `export_engine.py`)."""
    env = os.environ.get("AXIOM_OFFICIAL_MODS_DIR")
    if env:
        return Path(env).resolve()
    engine = Path(__file__).resolve().parent.parent
    bundled = engine / "bundled_mods"
    return bundled if bundled.is_dir() else engine.parent / "mods"


def get_user_mods_dir() -> Path:
    """Folder where the user, the store and the mod creator install mods."""
    from axiom.paths import get_mods_dir
    return get_mods_dir().resolve()


def get_mod_search_dirs(extra_dirs: list[Path] | None = None) -> list[Path]:
    """Absolute discovery folders: official, user, then extra ones. Never cwd-relative,
    never `dist/` (build artefacts)."""
    dirs = [get_official_mods_dir(), get_user_mods_dir()]
    for d in extra_dirs or []:
        dirs.append(Path(d).resolve())
    unique: list[Path] = []
    for d in dirs:
        if d not in unique:
            unique.append(d)
    return unique


#: Mods whose mod.toml could not be read at the last scan: (name of the folder or file, why).
_unreadable_mods: list[tuple[str, str]] = []


def unreadable_mods() -> list[tuple[str, str]]:
    """What the last `discover_mods` had to leave out, to be told to whoever wrote it."""
    return list(_unreadable_mods)


def discover_mods(extra_dirs: list[Path] | None = None) -> list[tuple[ModManifest, Path]]:
    """Scan the mod folders for installed mods (.axmod archives or unpacked dirs).

    When the same id is found twice, the first folder wins (official before user)
    and an unpacked folder wins over an archive in the same folder.
    """
    found: dict[str, tuple[ModManifest, Path]] = {}
    seen_paths: set[Path] = set()
    _unreadable_mods.clear()

    for base_dir in get_mod_search_dirs(extra_dirs):
        if not base_dir.is_dir():
            continue
        local: dict[str, tuple[ModManifest, Path]] = {}

        for sub_dir in sorted(base_dir.iterdir()):
            if sub_dir.name.startswith(".") or not sub_dir.is_dir() or not (sub_dir / "mod.toml").is_file():
                continue
            real = sub_dir.resolve()
            if real in seen_paths:  # e.g. a symlink alias of another mod folder
                continue
            seen_paths.add(real)
            try:
                manifest = parse_manifest_file(sub_dir / "mod.toml")
            except Exception as err:
                logger.warning("Ignoring mod folder %s: invalid manifest: %s", sub_dir, err)
                _unreadable_mods.append((sub_dir.name, str(err)))
                continue
            local.setdefault(manifest.id, (manifest, sub_dir))

        for archive_file in sorted(base_dir.glob("*.axmod")):
            try:
                manifest = load_manifest_from_archive(archive_file)
            except Exception as err:
                logger.warning("Ignoring archive %s: %s", archive_file, err)
                _unreadable_mods.append((archive_file.name, str(err)))
                continue
            local.setdefault(manifest.id, (manifest, archive_file))

        for mod_id, entry in local.items():
            if mod_id in found:
                logger.warning("Mod '%s' in %s is shadowed by %s", mod_id, entry[1], found[mod_id][1])
                continue
            found[mod_id] = entry

    if extra_dirs is None:
        _SAFE_MODE_ELIGIBLE.clear()
        _DEFAULT_DISABLED.clear()
    for mod_id, entry in found.items():
        if is_safe_mode_eligible(entry[0], entry[1]):
            _SAFE_MODE_ELIGIBLE.add(mod_id)
        else:
            _SAFE_MODE_ELIGIBLE.discard(mod_id)
        if is_enabled_by_default(entry[0]):
            _DEFAULT_DISABLED.discard(mod_id)
        else:
            _DEFAULT_DISABLED.add(mod_id)

    return sorted(found.values(), key=lambda t: t[0].id)


# ---------------------------------------------------------------------------
# Status / plan (static, from manifests)
# ---------------------------------------------------------------------------

STATE_ACTIVE = "active"                  # loaded in this process
STATE_ENABLED = "enabled"                # will load (plan computed without running code)
STATE_DISABLED = "disabled"              # disabled by the user
STATE_SAFE_MODE = "safe_mode"            # not loaded in safe mode (only the recovery set is)
STATE_MISSING_PY = "missing_python_deps"
STATE_REJECTED = "rejected"              # set aside by the resolver (API, deps, conflict, cycle)
STATE_FAILED = "failed"                  # error while loading / in init()
STATE_FAULTED = "faulted"                # disabled at runtime after raising
STATE_NEXT_LAUNCH = "disabled_next_launch"  # disabled, takes effect at next launch (D-5)


@dataclass
class ModStatus:
    mod_id: str
    state: str
    reason: str = ""
    path: Path | None = None
    manifest: ModManifest | None = None
    order: int | None = None
    content_hash: str = ""   # computed once per load (get_active_modpack)

    @property
    def is_loaded(self) -> bool:
        return self.state in (STATE_ACTIVE, STATE_NEXT_LAUNCH)


@dataclass
class ModpackPlan:
    statuses: dict[str, ModStatus] = field(default_factory=dict)
    load_order: list[str] = field(default_factory=list)
    report: Any = None
    exclusive_conflicts: list[tuple[str, list[str]]] = field(default_factory=list)


def _provides(manifest: ModManifest | None, role: str) -> bool:
    return manifest is not None and (manifest.id == role or role in manifest.ordering.provides)


def _fallback_roles(statuses: dict[str, ModStatus]) -> list[str]:
    """Provided ids for which an installed mod declares itself as a fallback."""
    return list(dict.fromkeys(
        role for st in statuses.values() if st.manifest for role in st.manifest.ordering.fallback_for
    ))


def _fallback_candidates(
    statuses: dict[str, ModStatus],
    role: str,
    config: ModSettings | None,
    user_order: list[str] | None,
) -> list[str]:
    """Installed mods declaring `fallback_for = [role]`, in the user's order, without
    those the user turned off or that already failed."""
    found = [
        mid for mid, st in statuses.items()
        if st.manifest and st.path is not None and role in st.manifest.ordering.fallback_for
        and st.state not in (STATE_FAILED, STATE_FAULTED)
        and not _is_explicitly_disabled(mid, config)
    ]
    return _compute_effective_order(found, user_order)


def plan_modpack(
    installed: list[tuple[ModManifest, Path]] | None = None,
    config: ModSettings | None = None,
    user_order: list[str] | None = None,
) -> ModpackPlan:
    """Compute, from the manifests only, which mods would load, in which order, and why
    the others would not (user choice, safe mode, Python packages, API, dependencies with
    cascade, conflicts, cycles)."""
    from axiom.kernel.dependencies import check_mod_python_dependencies
    from axiom.kernel.resolver import compute_exclusive_conflicts, resolve_load_order

    if installed is None:
        installed = discover_mods()
    if user_order is None:
        user_order = get_user_mod_order(config)

    plan = ModpackPlan()
    candidates: dict[str, ModManifest] = {}
    unavailable: dict[str, str] = {}
    for manifest, path in installed:
        st = ModStatus(manifest.id, STATE_ENABLED, path=path, manifest=manifest)
        plan.statuses[manifest.id] = st
        if is_safe_mode() and not is_safe_mode_eligible(manifest, path):
            st.state, st.reason = STATE_SAFE_MODE, SAFE_MODE_REASON
        elif not is_safe_mode() and not is_mod_enabled(manifest.id, config, manifest):
            st.state, st.reason = STATE_DISABLED, (
                "Disabled by the user." if is_enabled_by_default(manifest)
                or "enabled" in (getattr(config, "mod_settings", {}) or {}).get(manifest.id, {})
                else "Disabled by default (enable it to use it)."
            )
        else:
            missing = check_mod_python_dependencies(manifest)
            if missing:
                st.state, st.reason = STATE_MISSING_PY, "; ".join(missing)
            else:
                candidates[manifest.id] = manifest
                continue
        unavailable[manifest.id] = st.reason

    unavailable_manifests = {m.id: m for m, _p in installed if m.id in unavailable}
    report = resolve_load_order(
        candidates,
        user_order=user_order,
        unavailable=unavailable,
        unavailable_manifests=unavailable_manifests,
    )

    # Fallbacks (M3 / TICKET-118, TICKET-128): a role that no mod of the resolved load
    # order provides goes to an installed mod declaring `fallback_for` this role.
    for role in ([] if is_safe_mode() else _fallback_roles(plan.statuses)):
        for mid in _fallback_candidates(plan.statuses, role, config, user_order):
            if any(_provides(candidates[m], role) for m in report.load_order):
                break
            if mid in candidates:  # already tried: rejected by the resolver
                continue
            st = plan.statuses[mid]
            missing = check_mod_python_dependencies(st.manifest)
            if missing:
                st.state, st.reason = STATE_MISSING_PY, "; ".join(missing)
                continue
            candidates[mid] = st.manifest
            unavailable.pop(mid, None)
            unavailable_manifests.pop(mid, None)
            st.state, st.reason = STATE_ENABLED, f"Promoted as fallback for '{role}'."
            report = resolve_load_order(
                candidates,
                user_order=user_order,
                unavailable=unavailable,
                unavailable_manifests=unavailable_manifests,
            )

    for mod_id, reason in report.disabled_mods.items():
        st = plan.statuses[mod_id]
        st.state, st.reason = STATE_REJECTED, reason
    for i, mod_id in enumerate(report.load_order):
        plan.statuses[mod_id].order = i
    plan.load_order = list(report.load_order)
    plan.report = report
    plan.exclusive_conflicts = compute_exclusive_conflicts(candidates, report.load_order, user_order=user_order)
    return plan


# ---------------------------------------------------------------------------
# Loading one mod
# ---------------------------------------------------------------------------

def _module_name(manifest: ModManifest) -> str:
    name = f"axiom_mod_{manifest.id.replace('.', '_').replace('-', '_')}"
    if "-" in manifest.id or "_" in manifest.id:  # "a.b-c" and "a.b_c" are two mods
        name += f"_{zlib.crc32(manifest.id.encode()):08x}"
    return name


def _purge_modules(prefix: str) -> None:
    for name in [n for n in sys.modules if n == prefix or n.startswith(prefix + ".")]:
        sys.modules.pop(name, None)


def _load_mod_root(
    root: Path,
    manifest: ModManifest,
    registry: KernelRegistry,
    config: ModSettings | None,
    origin: str,
) -> tuple[ModManifest, ModContext, Any]:
    """Common loading path: declared slots, locales, main.py executed as a package
    (`from . import helpers` works), `init(ctx)`. Any failure undoes everything."""
    register_mod_root(manifest.id, root)
    mod_ctx = ModContext(manifest, registry, config)
    module_name = _module_name(manifest)
    module = None
    try:
        for slot_name, rule_str in getattr(manifest, "provides_slots", {}).items():
            try:
                rule = SlotRule(rule_str.lower())
            except ValueError:
                rule = SlotRule.COLLECT
            mod_ctx.declare_slot(slot_name, rule)

        # Register mod locales automatically via ModContext into axiom.kernel:locales slot
        if getattr(manifest, "locales", None):
            for lang_code, strings in manifest.locales.items():
                if isinstance(strings, dict):
                    mod_ctx.contribute_slot("axiom.kernel:locales", (lang_code, strings))

        # Content without code (DOC §6): read by the engine, removed with the mod.
        data_dir = root / "data"
        if data_dir.is_dir():
            import axiom
            axiom.check_mod_content(data_dir)  # a mistake in a file is said now, not in the middle of a game
            mod_ctx.contribute_slot("axiom.kernel:data_folders", data_dir)

        # Declarative storage policies of the manifest (DOC §10.2, K9); already done
        # at bootstrap for every installed mod, done here for a mod loaded alone.
        declare_mod_storage(manifest, root)
        register_manifest_schema(manifest, root, mod_ctx)

        main_py = root / "main.py"
        if main_py.is_file():
            spec = importlib.util.spec_from_file_location(
                module_name, main_py, submodule_search_locations=[str(root)]
            )
            if spec is None or spec.loader is None:
                raise ModLoadError(f"Failed to create module spec for {main_py}")
            module = importlib.util.module_from_spec(spec)
            sys.modules[module_name] = module
            try:
                spec.loader.exec_module(module)
            except (Exception, SystemExit) as err:  # a mod's sys.exit() must not close Axiom
                raise ModLoadError(f"Failed to execute mod '{manifest.id}' code: {err}") from err

            if hasattr(module, "init") and callable(module.init):
                logger.info("Starting mod '%s'...", manifest.id)  # names the one that never returns
                try:
                    module.init(mod_ctx)
                except KeyboardInterrupt:
                    raise
                except BaseException as err:  # SystemExit, asyncio.CancelledError...
                    raise ModLoadError(f"Error during init() of mod '{manifest.id}': {err}") from err

        _check_custom_storage_registered(manifest)
        check_manifest_schema(manifest)
    except BaseException:
        # I4 / K5: nothing of a failed mod stays registered (including submodules & import root).
        try:
            mod_ctx.cleanup()
        finally:
            _purge_modules(module_name)
            _purge_modules(f"mods.{manifest.id}")
            _purge_modules(f"mods.{manifest.id.replace('.', '_')}")
            if not _DECLARED_STORAGE.get(manifest.id):
                _DECLARED_STORAGE.pop(manifest.id, None)
                unregister_mod_root(manifest.id)
        raise

    logger.info("Loaded mod '%s' (v%s) from %s", manifest.id, manifest.version, origin)
    return manifest, mod_ctx, module


def take_stopped_mods() -> list[str]:
    """Names of the mods that stopped on an error since the last call, to tell the player."""
    from axiom.kernel.registry import get_active_registry

    registry = get_active_registry()
    names = []
    for mod_id in registry.take_new_faults() if registry else {}:
        ctx = registry._contexts.get(mod_id)
        names.append(ctx.manifest.localized_name() if ctx is not None else mod_id)
    return names


# Storage declared by each installed mod's manifest: {mod_id: [registered specs]}.
# Kept while the mod is disabled — the kernel still rewinds/forks its data with
# its storage code only (owner decision 2026-10-03).
_DECLARED_STORAGE: dict[str, list[Any]] = {}


def _resolve_storage_handler(manifest: ModManifest, root: Path, ref: str, section: str = "storage") -> Any:
    """``"module:function"`` of the mod. Only that module is imported (as
    ``mods.<mod_id>.<module>``): no hook, prompt or UI of the mod runs."""
    module_name, func_name = ref.split(":", 1)
    register_mod_root(manifest.id, root)
    try:
        module = importlib.import_module(f"mods.{manifest.id}.{module_name}")
    except (Exception, SystemExit) as err:
        raise ModLoadError(f"[{section}] cannot import '{module_name}' of mod '{manifest.id}': {err}") from err
    func = getattr(module, func_name, None)
    if not callable(func):
        raise ModLoadError(f"[{section}] '{ref}' of mod '{manifest.id}' is not a function.")
    return func


def register_manifest_schema(manifest: ModManifest, root: Path, mod_ctx: ModContext) -> None:
    """Register the migrations named by `[schema]` (before ``init``; undone with the context)."""
    if manifest.schema_migrate is None:
        return
    migrate = _resolve_storage_handler(manifest, root, manifest.schema_migrate, "schema")
    mod_ctx.register_migrations(manifest.schema_version, {
        step: (lambda conn, step=step: migrate(conn, step)) for step in range(manifest.schema_version)
    })


def check_manifest_schema(manifest: ModManifest) -> None:
    """The version of `[schema]` is the one really registered once ``init`` has run (D13)."""
    from axiom.storage_registry import get_registered_mod_migrations

    if not manifest.schema_version:
        return
    found = [e.target_version for e in get_registered_mod_migrations() if e.mod_id == manifest.id]
    if found != [manifest.schema_version]:
        raise ModLoadError(
            f"[schema] version {manifest.schema_version} is declared but init() registered "
            f"{'version ' + str(found[0]) if found else 'no migration'} "
            "(set `migrate` in [schema], or call ctx.register_migrations)."
        )


def declare_mod_storage(manifest: ModManifest, root: Path, run_code: bool = True) -> list[Any]:
    """Register the save data declared by a mod's `[storage]` (idempotent).

    Called for every installed mod, enabled or not: ``step_keyed_table`` data is
    rewound/forked generically, ``custom`` data by the handlers the manifest names
    (``rewind`` / ``fork`` / ``snapshot``). ``events`` / ``versioned_kv`` live in
    kernel tables. A table already registered differently or by another owner is a
    conflict (ModLoadError, nothing registered for that mod). ``run_code=False`` (safe mode)
    declares only what needs none of the mod's code: its step-keyed tables still follow rewinds.
    """
    from axiom.storage_registry import (
        StoragePolicy,
        TableStorageSpec,
        find_storage_spec,
        register_table_storage,
        unregister_storage,
    )

    if manifest.id in _DECLARED_STORAGE:
        return _DECLARED_STORAGE[manifest.id]
    registered: list[Any] = []
    try:
        for name, decl in (manifest.storage or {}).items():
            policy = decl["policy"]
            if policy in ("events", "versioned_kv") or (policy == "custom" and not run_code):
                continue
            if policy == "custom" and not any(
                h in decl for h in ("rewind", "fork", "snapshot", "state", "load", "diff", "time_provider", "create")
            ):
                continue  # registered by init() (checked once it has run)
            table = decl.get("table") or name
            existing = find_storage_spec(table)
            time_provider = None
            if "time_provider" in decl and run_code:
                time_provider = _resolve_storage_handler(manifest, root, decl["time_provider"])
            create_table = _resolve_storage_handler(manifest, root, decl["create"]) if "create" in decl and run_code else None
            if policy == "step_keyed_table":
                if existing is not None and existing.owner is None and existing.policy is StoragePolicy.STEP_KEYED \
                        and (existing.step_column or "").lower() == decl["step_column"].lower():
                    continue  # handled by the kernel itself
                spec = TableStorageSpec(
                    table_name=table,
                    policy=StoragePolicy.STEP_KEYED,
                    step_column=decl["step_column"],
                    columns=tuple(decl["columns"]),
                    time_provider=time_provider,
                    create_table=create_table,
                    id_column=decl["id_column"],
                    id_autoincrement=decl["id_autoincrement"],
                    fork_with=decl.get("fork_with"),
                    owner=manifest.id,
                )
            else:
                handlers = {h: _resolve_storage_handler(manifest, root, decl[h])
                            for h in ("rewind", "fork", "snapshot", "state", "load", "diff") if h in decl}
                external = "table" not in decl
                spec = TableStorageSpec(
                    table_name=table,
                    policy=StoragePolicy.CUSTOM,
                    step_column=None,
                    is_runtime=True,
                    custom_rewind=handlers.get("rewind"),
                    custom_fork=handlers.get("fork"),
                    custom_snapshot=handlers.get("snapshot"),
                    section=decl.get("section"),
                    custom_state=handlers.get("state"),
                    custom_load=handlers.get("load"),
                    custom_diff=handlers.get("diff"),
                    time_provider=time_provider,
                    create_table=create_table,
                    save_scoped=not external,
                    external=external,
                    owner=manifest.id,
                )
            if existing is not None:
                raise ModLoadError(
                    f"[storage] '{name}': table '{table}' is already registered "
                    f"({existing.policy.value}, by {'mod ' + existing.owner if existing.owner else 'the kernel'})."
                )
            register_table_storage(spec)
            registered.append(spec)
    except BaseException:
        for spec in registered:
            unregister_storage(spec)
        raise
    _DECLARED_STORAGE[manifest.id] = registered
    return registered


def ensure_installed_storage_declared() -> None:
    """Declare the `[storage]` of every installed mod (no mod code runs but their
    storage handlers). Called by the storage registry before its first rewind,
    fork or purge when no modpack was bootstrapped in this process."""
    try:
        installed = discover_mods()
    except Exception:
        logger.exception("Mod discovery failed: mods' save data not declared")
        return
    for manifest, path in installed:
        try:
            root = path if path.is_dir() else _extract_archive(path, manifest)
            declare_mod_storage(manifest, root)
        except Exception as err:
            logger.error("Storage of mod '%s' could not be declared: %s", manifest.id, err)


def forget_declared_storage() -> None:
    """Unregister every manifest-declared storage (a new modpack is being loaded)."""
    from axiom.storage_registry import (
        _REGISTRY_LOCK,
        _SHADOWED,
        CORE_STORAGE_REGISTRY,
        register_time_provider,
        reset_mod_storage,
    )

    with _REGISTRY_LOCK:
        CORE_STORAGE_REGISTRY[:] = [s for s in CORE_STORAGE_REGISTRY if s.owner is None]
        _SHADOWED.clear()
    _DECLARED_STORAGE.clear()
    reset_mod_storage()
    register_time_provider(None)


def _check_custom_storage_registered(manifest: ModManifest) -> None:
    """A declared ``custom`` storage must exist once ``init`` has run (D13: no
    declaration without behaviour)."""
    from axiom.storage_registry import find_storage_spec

    for name, decl in (manifest.storage or {}).items():
        if decl["policy"] != "custom":
            continue
        target = decl.get("table", name)
        spec = find_storage_spec(target)
        if spec is None or (spec.owner not in (None, manifest.id)):
            raise ModLoadError(
                f"[storage] '{name}': declared `custom` but '{target}' was not registered "
                f"(storage handlers in the manifest, or ctx.register_storage / "
                f"ctx.register_table_storage in init())."
            )


def load_mod_from_dir(
    dir_path: Path | str,
    registry: KernelRegistry,
    config: ModSettings | None = None,
    *,
    force_enabled: bool = False,
) -> tuple[ModManifest, ModContext | None, Any]:
    """Load and initialize a mod from an unpacked directory.

    Returns (manifest, None, None) when the mod is disabled (user, safe mode) or a
    Python package it requires is missing. Raises ModLoadError on any other failure
    (nothing stays registered).
    """
    path = Path(dir_path).resolve()
    if not path.is_dir():
        raise ModLoadError(f"Mod directory not found: {path}")

    manifest_file = path / "mod.toml"
    if not manifest_file.is_file():
        raise ModLoadError(f"Missing mod.toml in {path}")

    manifest = parse_manifest_file(manifest_file)
    if not _precheck(manifest, config, force_enabled=force_enabled):
        return manifest, None, None
    return _load_mod_root(path, manifest, registry, config, f"directory {path}")


def _precheck(manifest: ModManifest, config: ModSettings | None, *, force_enabled: bool = False) -> bool:
    if not force_enabled and not is_mod_enabled(manifest.id, config, manifest):
        logger.info("Mod '%s' is disabled (safe_mode=%s), skipping.", manifest.id, is_safe_mode())
        return False
    if manifest.axiom_api != KERNEL_API:
        raise ModLoadError(
            f"Mod '{manifest.id}' requires axiom_api={manifest.axiom_api}, kernel provides {KERNEL_API}."
        )
    from axiom.kernel.dependencies import check_mod_python_dependencies
    missing_deps = check_mod_python_dependencies(manifest)
    if missing_deps:
        for msg in missing_deps:
            logger.warning("[PythonDeps] %s", msg)
        return False
    return True


def get_archive_cache_dir() -> Path:
    """Where .axmod archives are extracted to be imported as packages."""
    return get_user_mods_dir() / ".axmod-cache"


def _extract_archive(path: Path, manifest: ModManifest) -> Path:
    """Extract an archive once into the cache (keyed by its SHA-256) and return the root."""
    digest = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    dest = get_archive_cache_dir() / f"{manifest.id}-{manifest.version}-{digest}"
    if (dest / "mod.toml").is_file():
        return dest
    tmp = dest.with_name(dest.name + f".tmp{os.getpid()}-{threading.get_ident()}")
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    with zipfile.ZipFile(path, "r") as zf:
        infos = zf.infolist()
        norm_names = [info.filename.replace("\\", "/") for info in infos]
        toml_entries = [
            n for n in norm_names
            if n.lower() == "mod.toml" or n.lower().endswith("/mod.toml")
        ]
        top = ""
        if "mod.toml" not in [n.lower() for n in norm_names] and toml_entries:
            # archive packed with a top folder: <folder>/mod.toml (pick shallowest)
            best = min(toml_entries, key=lambda n: (n.count("/"), len(n), n))
            top = best[: -len("mod.toml")]
        for info, norm in zip(infos, norm_names):
            unix_mode = (info.external_attr >> 16) & 0o170000
            if unix_mode == 0o120000:
                shutil.rmtree(tmp, ignore_errors=True)
                raise ModLoadError(f"Symlink entry refused in archive {path}: {info.filename!r}")
            if top and not norm.startswith(top):
                continue
            rel = norm[len(top):]
            if not rel or rel.endswith("/"):
                continue
            if "\x00" in rel or rel.startswith("/") or (len(rel) >= 2 and rel[1] == ":") or ".." in Path(rel).parts:
                shutil.rmtree(tmp, ignore_errors=True)
                raise ModLoadError(f"Unsafe path '{info.filename}' in archive {path}")
            target = (tmp / rel).resolve()
            if tmp.resolve() not in target.parents:
                shutil.rmtree(tmp, ignore_errors=True)
                raise ModLoadError(f"Unsafe path '{info.filename}' in archive {path}")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(zf.read(info.filename))
        # Normalize case-variant MOD.TOML -> mod.toml on case-sensitive filesystems
        if not (tmp / "mod.toml").is_file():
            for child in tmp.iterdir():
                if child.is_file() and child.name.lower() == "mod.toml":
                    child.rename(tmp / "mod.toml")
                    break
    try:
        tmp.rename(dest)
    except OSError as err:
        shutil.rmtree(tmp, ignore_errors=True)
        if not (dest / "mod.toml").is_file():
            raise ModLoadError(f"Failed to finalize archive cache {dest}: {err}") from err
    return dest


def load_mod_from_archive(
    archive_path: Path | str,
    registry: KernelRegistry,
    config: ModSettings | None = None,
    *,
    force_enabled: bool = False,
) -> tuple[ModManifest, ModContext | None, Any]:
    """Load and initialize a mod from a .axmod (ZIP) archive.

    The archive is extracted once into a cache folder and imported as a package, so
    multi-file mods (relative imports or `mods.<id>.<module>` imports) work without
    their sources anywhere else on disk.
    """
    path = Path(archive_path).resolve()
    if not path.is_file():
        raise ModLoadError(f"Mod archive not found: {path}")

    manifest = load_manifest_from_archive(path)
    if not _precheck(manifest, config, force_enabled=force_enabled):
        return manifest, None, None
    try:
        root = _extract_archive(path, manifest)
    except (OSError, zipfile.BadZipFile) as err:
        raise ModLoadError(f"Failed to extract archive {path}: {err}") from err
    return _load_mod_root(root, manifest, registry, config, f"archive {path}")


def load_mod(
    path: Path | str,
    registry: KernelRegistry,
    config: ModSettings | None = None,
    *,
    force_enabled: bool = False,
) -> tuple[ModManifest, ModContext | None, Any]:
    """Load and initialize a mod from either a directory or a .axmod archive."""
    p = Path(path).resolve()
    if p.is_dir():
        return load_mod_from_dir(p, registry, config, force_enabled=force_enabled)
    elif p.is_file() and p.suffix in (".axmod", ".zip"):
        return load_mod_from_archive(p, registry, config, force_enabled=force_enabled)
    raise ModLoadError(f"Invalid mod path (must be directory or .axmod archive): {path}")


# ---------------------------------------------------------------------------
# Modpack loading and runtime state
# ---------------------------------------------------------------------------

class ModLoadState:
    """Real status of every installed mod for one registry (D13)."""

    def __init__(self, registry: KernelRegistry, plan: ModpackPlan) -> None:
        self.registry = registry
        self.plan = plan
        self.statuses: dict[str, ModStatus] = plan.statuses
        self.contexts: dict[str, ModContext] = {}
        self.modules: dict[str, Any] = {}
        self.load_order: list[str] = []
        self.config: ModSettings | None = None
        self.user_order: list[str] | None = None

    # -- queries -------------------------------------------------------
    def get_status(self, mod_id: str) -> ModStatus | None:
        return self.statuses.get(mod_id)

    def is_active(self, mod_id: str) -> bool:
        st = self.statuses.get(mod_id)
        return bool(st and st.state == STATE_ACTIVE)

    def dependents_of(self, mod_id: str) -> list[str]:
        """Loaded mods that need `mod_id` (directly, or through a virtual id it alone provides)."""
        manifests = {m: self.statuses[m].manifest for m in self.contexts if self.statuses[m].manifest}
        provided = {mod_id}
        if mod_id in self.statuses and self.statuses[mod_id].manifest:
            provided |= set(self.statuses[mod_id].manifest.ordering.provides)
        from axiom.kernel.api import version_satisfies
        result = []
        for other, m in manifests.items():
            if other == mod_id or not self.statuses[other].is_loaded:
                continue
            for dep_name, dep in m.dependencies.items():
                if dep.optional or dep_name not in provided:
                    continue
                alt = [
                    p for p, pm in manifests.items()
                    if p not in (mod_id, other) and self.statuses[p].is_loaded
                    and (p == dep_name or dep_name in pm.ordering.provides)
                    and version_satisfies(pm.version, dep.version_spec)
                ]
                if not alt:
                    result.append(other)
                    break
        return sorted(result)

    # -- changes -------------------------------------------------------
    def _on_fault(self, mod_id: str, reason: str) -> None:
        st = self.statuses.get(mod_id)
        if st is not None:
            st.state, st.reason = STATE_FAULTED, reason
        # Fallbacks come BEFORE the forced cascade, so that mods depending on a provided id
        # (e.g. the interfaces) stay alive when its provider faults.
        if st is not None and st.manifest:
            for role in _fallback_roles(self.statuses):
                if _provides(st.manifest, role):
                    self.promote_fallback(role, exclude={mod_id})
        for dep in self.dependents_of(mod_id):
            # The faulted dependency is already purged: force cleanup of its dependents
            # so no broken mod keeps running without a required dependency (K5/C3).
            self.disable(
                dep,
                f"Required dependency '{mod_id}' was disabled: {reason}",
                cascade=True,
                _force_hot=True,
            )

    def _can_cascade_hot(self, root_mod_id: str, replacements: dict[str, str] | None = None) -> bool:
        """True if root_mod_id and every transitive dependent can be disabled hot (D-5).

        `replacements` maps a role to the version of the fallback about to take it over:
        a mod that only needs these roles will survive, so it does not count."""
        from axiom.kernel.api import version_satisfies

        replacements = replacements or {}
        queue = [root_mod_id]
        visited: set[str] = set()
        while queue:
            cur = queue.pop(0)
            if cur in visited:
                continue
            visited.add(cur)
            cur_ctx = self.contexts.get(cur)
            if cur_ctx is not None and not cur_ctx.can_disable_hot:
                return False
            cur_st = self.statuses.get(cur)
            for dep in self.dependents_of(cur):
                needs = {
                    name: spec for name, spec in self.statuses[dep].manifest.dependencies.items()
                    if not spec.optional
                }
                needed_from_cur = [name for name in needs if _provides(cur_st.manifest if cur_st else None, name)]
                if root_mod_id not in needs and all(
                    name != cur and name in replacements
                    and version_satisfies(replacements[name], needs[name].version_spec)
                    for name in needed_from_cur
                ):
                    continue
                queue.append(dep)
        return True

    def _roles_lost_without(self, mod_id: str, cascade: bool) -> tuple[list[str], set[str]]:
        """(roles having a fallback that nobody would provide any more, mods that would go)."""
        going = {mod_id}
        queue = list(self.dependents_of(mod_id)) if cascade else []
        while queue:
            cur = queue.pop(0)
            if cur not in going:
                going.add(cur)
                queue.extend(self.dependents_of(cur))
        lost = [
            role for role in _fallback_roles(self.statuses)
            if any(_provides(self.statuses[m].manifest, role) for m in going)
            and not any(
                _provides(st.manifest, role) for m, st in self.statuses.items()
                if m not in going and st.is_loaded
            )
        ]
        return lost, going

    def promote_fallback(self, role: str, exclude: set[str] | frozenset[str] = frozenset()) -> bool:
        """Load a mod declaring `fallback_for = [role]` when no loaded mod outside
        `exclude` provides the role. True if a fallback was loaded."""
        if is_safe_mode() or any(
            _provides(st.manifest, role) for m, st in self.statuses.items()
            if m not in exclude and st.is_loaded
        ):
            return False
        for mid in _fallback_candidates(self.statuses, role, self.config, self.user_order):
            if mid in exclude:
                continue
            st = self.statuses[mid]
            try:
                _m, ctx, module = load_mod(st.path, self.registry, self.config, force_enabled=True)
            except Exception as err:
                st.state, st.reason = STATE_FAILED, f"Fallback load failed: {err}"
                logger.error("Failed to load '%s' as fallback for '%s': %s", mid, role, err)
                continue
            if ctx is None:
                st.state, st.reason = STATE_FAILED, "Fallback could not be loaded (missing Python package?)."
                continue
            st.state, st.reason = STATE_ACTIVE, f"Promoted as fallback for '{role}'."
            self.contexts[mid] = ctx
            self.modules[mid] = module
            if mid not in self.load_order:
                self.load_order.append(mid)
            st.order = len(self.load_order) - 1
            self._apply_order()
            return True
        return False

    def refresh_settings(self, config: ModSettings) -> None:
        """Give the running mods the settings just saved by an interface (`ctx.config`)."""
        for mid, ctx in self.contexts.items():
            mine = config.mod_settings.get(mid)
            ctx.config.update(mine if isinstance(mine, dict) else {})

    def _apply_order(self) -> None:
        """Rank hooks, slots and patches after a change of `load_order`."""
        from axiom.kernel.patcher import set_patch_mod_order

        effective = _compute_effective_order(self.load_order, self.user_order)
        self.registry.set_mod_order(self.load_order)
        self.registry.set_exclusive_order(effective)
        set_patch_mod_order(effective)

    def enable(self, mod_id: str, config: ModSettings | None = None) -> str:
        """Load a mod the user has just enabled in `config`, without reloading the others (D-5).

        The modpack is planned again as at launch; what the plan adds is loaded (the mod, those
        that were waiting for it) and the fallbacks it replaces are removed. Returns "now",
        "restored" (it was still running until next launch), "failed" (see its status),
        "next_launch" (patches, raw code, or a plan that needs a restart) or "not_loaded"
        (unknown mod)."""
        if self.cancel_next_launch(mod_id, config=config):
            return "restored"
        st = self.statuses.get(mod_id)
        if st is None:
            # Installed since the launch.
            found = {m.id: (m, path) for m, path in discover_mods()}.get(mod_id)
            if found is None:
                return "not_loaded"
            st = self.statuses[mod_id] = ModStatus(mod_id, STATE_DISABLED, path=found[1], manifest=found[0])
        if st.state == STATE_ACTIVE:
            return "now"
        if is_safe_mode():
            return "next_launch"

        # A mod that crashed provides nothing until the next launch: its fallback stays.
        known = [
            (s.manifest, s.path) for s in self.statuses.values()
            if s.manifest and s.path and s.state not in (STATE_FAILED, STATE_FAULTED)
        ]
        plan = plan_modpack(known, config, self.user_order)
        target = plan.load_order
        planned = plan.statuses.get(mod_id)
        if planned is not None and planned.state == STATE_REJECTED:
            st.state, st.reason = STATE_REJECTED, planned.reason  # a restart would not help
            return "failed"

        if any(st.state == STATE_ACTIVE and plan.statuses[m].state == STATE_REJECTED
               and not st.manifest.ordering.fallback_for
               for m, st in self.statuses.items() if m in plan.statuses and st.manifest):
            return "next_launch"  # it takes the place of a mod in use

        # What can start right now, in plan order: idle mods without patches nor raw code
        # whose dependencies run or start too. A mod that crashed waits for the next launch.
        starting: list[str] = []
        for mid in target:
            cur = self.statuses[mid]
            if cur.is_loaded or cur.state not in (STATE_DISABLED, STATE_REJECTED):
                continue
            contributes = cur.manifest.contributes
            if contributes.patches or getattr(contributes, "raw_code", False):
                continue
            ready = [m for m in target if m in starting or self.is_active(m)]
            if all(
                dep.optional or any(_provides(self.statuses[m].manifest, name) for m in ready)
                for name, dep in cur.manifest.dependencies.items()
            ):
                starting.append(mid)

        def replaced_by(providers: list[str]) -> list[str]:
            """Running fallbacks the plan does without, whose every role has a provider."""
            return [
                m for m in self.contexts
                if self.statuses[m].state == STATE_ACTIVE and m not in target
                and self.statuses[m].manifest.ordering.fallback_for
                and all(
                    any(p != m and _provides(self.statuses[p].manifest, role) for p in providers)
                    for role in self.statuses[m].manifest.ordering.fallback_for
                )
            ]

        replaced = replaced_by([m for m in target if m in starting or self.is_active(m)])
        if mod_id not in starting or not all(self.contexts[m].can_disable_hot for m in replaced):
            return "next_launch"

        self.config = config
        for mid in starting:
            cur = self.statuses[mid]
            if any(
                not dep.optional and not _dependency_loaded(self, name, dep.version_spec)
                for name, dep in cur.manifest.dependencies.items()
            ):
                continue  # its dependency failed just now
            try:
                _m, ctx, module = load_mod(cur.path, self.registry, config, force_enabled=True)
                if ctx is None:
                    raise ModLoadError("Not loaded (missing Python package?).")
            except Exception as err:
                cur.state, cur.reason = STATE_FAILED, str(err)
                logger.error("Failed to load mod '%s': %s", mid, err, exc_info=True)
                continue
            cur.state, cur.reason = STATE_ACTIVE, ""
            self.contexts[mid], self.modules[mid] = ctx, module
            if mid not in self.load_order:
                self.load_order.append(mid)
        for mid in replaced_by([m for m in target if self.is_active(m)]):
            self.disable(mid, "Its replacement was enabled.", _allow_fallback=False)
        rank = {m: i for i, m in enumerate(target)}
        self.load_order.sort(key=lambda m: rank.get(m, len(rank)))
        for i, mid in enumerate(self.load_order):
            self.statuses[mid].order = i
        self._apply_order()
        return "now" if self.is_active(mod_id) else "failed"

    def disable(
        self,
        mod_id: str,
        reason: str = "Disabled by the user.",
        cascade: bool = True,
        *,
        _allow_fallback: bool = True,
        _force_hot: bool = False,
    ) -> str:
        """Disable one loaded mod. Returns "now", "next_launch" or "not_loaded" (D-5)."""
        ctx = self.contexts.get(mod_id)
        st = self.statuses.get(mod_id)
        if ctx is None or st is None or st.state not in (STATE_ACTIVE, STATE_NEXT_LAUNCH):
            return "not_loaded"

        # Roles this change leaves empty, directly or by cascade (e.g. disabling axiom.world
        # takes the turn down): their fallback is loaded BEFORE the cascade reaches the
        # mods that depend on them (interfaces).
        lost_roles, going = self._roles_lost_without(mod_id, cascade) if _allow_fallback else ([], {mod_id})
        replacements: dict[str, str] = {}
        if not is_safe_mode():
            for role in lost_roles:
                ready = [
                    m for m in _fallback_candidates(self.statuses, role, self.config, self.user_order)
                    if m not in going
                ]
                if ready:
                    replacements[role] = self.statuses[ready[0]].manifest.version

        # Decide hot vs next_launch BEFORE mutating anything: if a transitive dependent
        # cannot be disabled hot, defer the whole sub-graph to next_launch so a running
        # raw_code/patch child never loses its required parent mid-session (C3).
        needs_next_launch = not _force_hot and (
            not ctx.can_disable_hot
            or (cascade and not self._can_cascade_hot(mod_id, replacements))
        )
        if needs_next_launch:
            st.state = STATE_NEXT_LAUNCH
            if not ctx.can_disable_hot:
                st.reason = f"{reason} Takes effect at next launch (the mod uses patches or raw code)."
            else:
                st.reason = f"{reason} Takes effect at next launch (a dependent mod uses patches or raw code)."
            outcome = "next_launch"
        else:
            ctx.cleanup()
            self.registry.purge_mod(mod_id)
            st.state, st.reason = STATE_DISABLED, reason
            outcome = "now"

        if outcome == "now":
            for role in replacements:
                self.promote_fallback(role, exclude=going)

        if cascade:
            if outcome == "next_launch":
                # Recursive cascade: transitive dependents (C -> B -> A) also wait for next launch (K7).
                queue = list(self.dependents_of(mod_id))
                visited: set[str] = {mod_id}
                while queue:
                    dep = queue.pop(0)
                    if dep in visited:
                        continue
                    visited.add(dep)
                    dep_st = self.statuses.get(dep)
                    if dep_st and dep_st.state == STATE_ACTIVE:
                        dep_st.state = STATE_NEXT_LAUNCH
                        dep_st.reason = f"Required dependency '{mod_id}' will be disabled at next launch."
                        queue.extend(self.dependents_of(dep))
            else:
                for dep in self.dependents_of(mod_id):
                    self.disable(
                        dep,
                        f"Required dependency '{mod_id}' was disabled.",
                        cascade=True,
                        _allow_fallback=False,
                        _force_hot=_force_hot,
                    )

        return outcome

    def cancel_next_launch(self, mod_id: str, config: ModSettings | None = None) -> bool:
        """Undo a pending next-launch disable when the user re-enables a still-running mod.

        Also restores dependents that were only flagged STATE_NEXT_LAUNCH because of it
        (provided those dependents are enabled in config and have all required deps active).
        """
        st = self.statuses.get(mod_id)
        if st is None or st.state != STATE_NEXT_LAUNCH or mod_id not in self.contexts:
            return False
        # Do not reactivate `mod_id` if any of its own required dependencies is still pending disable.
        if st.manifest is not None:
            own_reqs_active = all(
                _dependency_loaded(self, req_name, req_spec.version_spec)
                for req_name, req_spec in st.manifest.dependencies.items()
                if not req_spec.optional
            )
            if not own_reqs_active:
                return False
        st.state = STATE_ACTIVE
        st.reason = ""
        # Restore dependents that were cascaded to STATE_NEXT_LAUNCH when mod_id was disabled.
        queue = list(self.dependents_of(mod_id))
        visited: set[str] = {mod_id}
        while queue:
            dep = queue.pop(0)
            if dep in visited:
                continue
            visited.add(dep)
            dep_st = self.statuses.get(dep)
            if (
                dep_st is None
                or dep_st.state != STATE_NEXT_LAUNCH
                or dep not in self.contexts
            ):
                continue
            if config is not None and not is_mod_enabled_in_config(dep, config, dep_st.manifest):
                continue
            # Ensure all required dependencies of `dep` are now STATE_ACTIVE.
            if dep_st.manifest is not None:
                all_reqs_active = all(
                    _dependency_loaded(self, req_name, req_spec.version_spec)
                    for req_name, req_spec in dep_st.manifest.dependencies.items()
                    if not req_spec.optional
                )
                if not all_reqs_active:
                    continue
            dep_st.state = STATE_ACTIVE
            dep_st.reason = ""
            queue.extend(self.dependents_of(dep))
        return True


_PATCH_FAULT_LISTENER: Any = None


def _compute_effective_order(load_order: list[str], user_order: list[str] | None) -> list[str]:
    """Order used for exclusive slot candidates and equal-priority patches.
    User preferences take precedence over dependency load order."""
    if not user_order:
        return list(load_order)
    user_set = set()
    effective: list[str] = []
    for mid in user_order:
        if mid in load_order and mid not in user_set:
            effective.append(mid)
            user_set.add(mid)
    for mid in load_order:
        if mid not in user_set:
            effective.append(mid)
            user_set.add(mid)
    return effective


def bootstrap_all_mods(
    registry: KernelRegistry | None = None,
    config: ModSettings | None = None,
    extra_dirs: list[Path] | None = None,
    user_order: list[str] | None = None,
) -> KernelRegistry:
    """Bootstrap all enabled mods into a KernelRegistry according to the load order.

    Never fails as a whole: a mod that is rejected (API, dependency, conflict, cycle),
    fails in init() or depends on a failed mod is set aside with its reason, and the
    others load. The result is in `registry.load_state` (see `get_mod_status`).
    Prefer `get_kernel_registry()` to share one modpack per process (D-4).
    """
    from axiom.kernel.settings import load_config
    from axiom.kernel.patcher import (
        add_patch_fault_listener,
        remove_patch_fault_listener,
        set_patch_mod_order,
    )
    from axiom.kernel.registry import set_active_registry

    if config is None:
        config = load_config()
    if registry is None:
        registry = KernelRegistry()
    set_active_registry(registry)

    try:
        installed = discover_mods(extra_dirs)
    except Exception as err:
        logger.warning("Error discovering installed mods during bootstrap: %s", err)
        installed = []

    plan = plan_modpack(installed, config, user_order)

    # Save data of EVERY installed mod, loaded or not: a disabled mod's data keeps
    # following rewinds and forks (only its storage code runs).
    from axiom.storage_registry import mark_mod_storage_ready
    forget_declared_storage()
    mark_mod_storage_ready()
    # Prioritize enabled mods (plan.load_order) before disabled mods so a disabled mod
    # cannot hijack a SQL table declaration from an enabled mod (K9).
    load_rank = {mid: idx for idx, mid in enumerate(plan.load_order)}
    ordered_installed = sorted(
        installed,
        key=lambda item: (0 if item[0].id in load_rank else 1, load_rank.get(item[0].id, 0), item[0].id),
    )
    for manifest, path in ordered_installed:
        # The recovery mode runs no code of a third-party mod.
        run_code = not is_safe_mode() or path.resolve().parent == get_official_mods_dir()
        st = plan.statuses.get(manifest.id)
        try:
            root = path if path.is_dir() else _extract_archive(path, manifest)
            declare_mod_storage(manifest, root, run_code)
        except (Exception, SystemExit) as err:
            logger.error("Storage of mod '%s' could not be declared: %s", manifest.id, err)
            if st is not None and st.state == STATE_ENABLED:
                st.state, st.reason = STATE_FAILED, f"Storage declaration failed: {err}"
                if manifest.id in plan.load_order:
                    plan.load_order.remove(manifest.id)

    if user_order is None:
        user_order = get_user_mod_order(config)
    effective_order = _compute_effective_order(plan.load_order, user_order)
    state = ModLoadState(registry, plan)
    state.config = config
    state.user_order = user_order
    registry.load_state = state
    # Hooks, chains, and collect slots respect dependency/before/after constraints (plan.load_order, DOC §8);
    # exclusive slot winners and equal-priority patches honour user_order preference (effective_order, K3).
    registry.set_mod_order(plan.load_order)
    if hasattr(registry, "set_exclusive_order"):
        registry.set_exclusive_order(effective_order)
    set_patch_mod_order(effective_order)
    registry.add_fault_listener(state._on_fault)

    def _patch_fault(mod_id: str, reason: str) -> None:
        if mod_id in state.contexts and state.statuses[mod_id].state in (STATE_ACTIVE, STATE_NEXT_LAUNCH):
            registry.disable_mod(mod_id, reason)
    # Patches are process-wide: only the latest modpack listens to their faults
    # (one listener, not one more per bootstrap).
    global _PATCH_FAULT_LISTENER
    if _PATCH_FAULT_LISTENER is not None:
        remove_patch_fault_listener(_PATCH_FAULT_LISTENER)
    _PATCH_FAULT_LISTENER = _patch_fault
    add_patch_fault_listener(_patch_fault)

    for mod_id, st in plan.statuses.items():
        if st.state not in (STATE_ENABLED,):
            level = logging.INFO if st.state == STATE_DISABLED else logging.WARNING  # disabled: as wished
            logger.log(level, "Mod '%s' not loaded (%s): %s", mod_id, st.state, st.reason)

    fallback_roles = _fallback_roles(plan.statuses)

    def _promote_missing(manifest: ModManifest) -> None:
        """Replace at once a provider that failed, so mods depending on what it provided
        and coming later in the load order still start (K2)."""
        for role in fallback_roles:
            if _provides(manifest, role):
                state.promote_fallback(role)

    def _failed_dep_cause(dep_name: str) -> str:
        direct = state.statuses.get(dep_name)
        if direct and direct.reason:
            return direct.reason
        causes: list[str] = []
        for mid, st_other in state.statuses.items():
            if st_other.manifest and dep_name in st_other.manifest.ordering.provides and st_other.reason:
                causes.append(f"'{mid}': {st_other.reason}")
        return "; ".join(causes)

    # A provider that failed at storage declaration left the load order: replace it before
    # the load loop, so its dependents still start (M6).
    for role in fallback_roles:
        if not any(_provides(plan.statuses[mid].manifest, role) for mid in plan.load_order):
            state.promote_fallback(role)

    for mod_id in plan.load_order:
        if mod_id in state.contexts:
            continue
        st = plan.statuses[mod_id]
        manifest = st.manifest
        # Dependencies that failed earlier in this bootstrap take their dependents down.
        failed_dep = next(
            (
                d for d, dep in manifest.dependencies.items()
                if not dep.optional and not _dependency_loaded(state, d, dep.version_spec)
            ),
            None,
        )
        if failed_dep is not None:
            cause_text = _failed_dep_cause(failed_dep)
            st.state = STATE_FAILED
            st.reason = f"Required dependency '{failed_dep}' failed to load" + (
                f": {cause_text}" if cause_text else "."
            )
            logger.error("Mod '%s' not loaded: %s", mod_id, st.reason)
            continue
        try:
            _m, ctx, module = load_mod(st.path, registry, config, force_enabled=True)
        except Exception as err:
            st.state, st.reason = STATE_FAILED, str(err)
            logger.error("Failed to load mod '%s': %s", mod_id, err, exc_info=True)
            _promote_missing(manifest)
            continue
        if ctx is None:
            st.state, st.reason = STATE_FAILED, "Not loaded (disabled or missing Python package)."
            _promote_missing(manifest)
            continue
        st.state, st.reason = STATE_ACTIVE, ""
        state.contexts[mod_id] = ctx
        state.modules[mod_id] = module
        state.load_order.append(mod_id)

    # Last check: a role may be empty because its provider lost a dependency on the way.
    for role in fallback_roles:
        state.promote_fallback(role)

    # Finalize registry & patch ordering against the complete final load_order so
    # a fallback promoted mid-loop never leaves later mods unranked.
    if state.load_order:
        final_effective_order = _compute_effective_order(state.load_order, user_order)
        registry.set_mod_order(state.load_order)
        if hasattr(registry, "set_exclusive_order"):
            registry.set_exclusive_order(final_effective_order)
        from axiom.kernel.patcher import set_patch_mod_order
        set_patch_mod_order(final_effective_order)

    return registry


def _dependency_loaded(
    state: ModLoadState,
    dep_name: str,
    version_spec: str = "*",
    *,
    include_next_launch: bool = False,
) -> bool:
    from axiom.kernel.api import version_satisfies

    valid_states = (STATE_ACTIVE, STATE_NEXT_LAUNCH) if include_next_launch else (STATE_ACTIVE,)
    for mod_id in state.load_order:
        st = state.statuses[mod_id]
        if st.state not in valid_states or st.manifest is None:
            continue
        if mod_id == dep_name or dep_name in st.manifest.ordering.provides:
            if not version_spec or version_spec == "*" or version_satisfies(st.manifest.version, version_spec):
                return True
    return False


_PROCESS_REGISTRY: KernelRegistry | None = None
_PROCESS_LOCK = threading.Lock()


def get_kernel_registry(config: ModSettings | None = None) -> KernelRegistry:
    """Process-wide registry: bootstrapped on first call only (D-4, one modpack per
    process). Sessions and UIs should use this instead of calling bootstrap_all_mods."""
    global _PROCESS_REGISTRY
    with _PROCESS_LOCK:
        if _PROCESS_REGISTRY is None:
            _PROCESS_REGISTRY = bootstrap_all_mods(config=config)
        else:
            from axiom.kernel.registry import set_active_registry
            set_active_registry(_PROCESS_REGISTRY)
        return _PROCESS_REGISTRY


def has_kernel_registry() -> bool:
    return _PROCESS_REGISTRY is not None


def reset_kernel_registry() -> None:
    """Forget the process-wide registry (tests only; loaded mods are not unloaded)."""
    global _PROCESS_REGISTRY
    with _PROCESS_LOCK:
        _PROCESS_REGISTRY = None


def get_load_state(registry: KernelRegistry | None = None) -> ModLoadState | None:
    """Load state of a registry (default: the process-wide one, else the active one)."""
    if registry is None:
        from axiom.kernel.registry import get_active_registry
        registry = _PROCESS_REGISTRY or get_active_registry()
    return getattr(registry, "load_state", None) if registry is not None else None


def get_mod_status(mod_id: str, registry: KernelRegistry | None = None) -> ModStatus | None:
    state = get_load_state(registry)
    return state.get_status(mod_id) if state else None


def is_mod_active(mod_id: str, registry: KernelRegistry | None = None) -> bool:
    """True if the mod is really loaded and running in this process."""
    state = get_load_state(registry)
    return bool(state and state.is_active(mod_id))


def is_mod_usable(
    mod_id: str,
    config: ModSettings | None = None,
    registry: KernelRegistry | None = None,
) -> bool:
    """True if ``mod_id`` should be exposed as usable in UI views.

    Combines user preference (``is_mod_enabled``) with the real runtime state of
    the current process:
    - In ``--safe-mode``, only mods active in the load state (or safe-mode
      eligible if no load state exists yet) are usable.
    - If disabled in ``config``, returns False immediately (supporting live
      config edits and UI settings tests).
    - If the load state recorded the mod as failed, faulted, rejected,
      safe-mode-excluded, or missing Python dependencies, returns False even
      when enabled in config.
    - When ``config`` is None and a load state exists, requires the mod to be
      loaded in this process.
    """
    state = get_load_state(registry)
    if is_safe_mode():
        if state is not None:
            return state.is_active(mod_id)
        return is_mod_enabled(mod_id, config)

    if state is not None:
        st = state.get_status(mod_id)
        if st is None:
            return False
        if not st.is_loaded:
            return False
        if config is not None and _is_explicitly_disabled(mod_id, config):
            return False
        return True

    return is_mod_enabled(mod_id, config)


def disable_mod_hot(
    mod_id: str,
    registry: KernelRegistry | None = None,
    reason: str = "Disabled by the user.",
) -> str:
    """Disable one loaded mod without reloading the others (D-5).

    Returns "now" (hooks/slots/services/jobs removed via its ModContext),
    "next_launch" (the mod has patches or declared raw code) or "not_loaded".
    Dependents are disabled with it. The caller persists the choice in the config.
    """
    state = get_load_state(registry)
    if state is None:
        return "not_loaded"
    return state.disable(mod_id, reason)


def stopped_with(mod_id: str, active_before: set[str], registry: KernelRegistry | None = None) -> list[str]:
    """The mods of ``active_before`` that disabling ``mod_id`` really turned off."""
    state = get_load_state(registry)
    if state is None:
        return []
    return sorted(m for m in active_before if m != mod_id and not state.is_active(m))


def active_mods(registry: KernelRegistry | None = None) -> set[str]:
    """Ids of the mods running now."""
    state = get_load_state(registry)
    return {m for m in state.statuses if state.is_active(m)} if state is not None else set()


def enable_mod_hot(
    mod_id: str,
    config: ModSettings | None = None,
    registry: KernelRegistry | None = None,
) -> str:
    """Start a mod the user has just enabled in `config` (see `ModLoadState.enable`)."""
    state = get_load_state(registry)
    if state is None:
        return "not_loaded"
    return state.enable(mod_id, config)


def cancel_disable_next_launch(
    mod_id: str,
    config: ModSettings | None = None,
    registry: KernelRegistry | None = None,
) -> bool:
    """Restore a mod from STATE_NEXT_LAUNCH back to STATE_ACTIVE when re-enabled."""
    state = get_load_state(registry)
    if state is None:
        return False
    return state.cancel_next_launch(mod_id, config=config)


def mod_content_hash(path: Path | str) -> str:
    """SHA-256 of a mod's content: the archive bytes, or every file of the folder
    (relative path + bytes, sorted; caches excluded). Same content = same hash."""
    p = Path(path)
    h = hashlib.sha256()
    if p.is_file():
        h.update(p.read_bytes())
        return h.hexdigest()
    files = sorted(
        f for f in p.rglob("*")
        if f.is_file() and "__pycache__" not in f.relative_to(p).parts and f.suffix != ".pyc"
    )
    for f in files:
        h.update(f.relative_to(p).as_posix().encode("utf-8"))
        h.update(b"\0")
        h.update(f.read_bytes())
        h.update(b"\0")
    return h.hexdigest()


def _status_hash(st: ModStatus) -> str:
    if not st.content_hash and st.path is not None:
        st.content_hash = mod_content_hash(st.path)
    return st.content_hash


def get_active_modpack(registry: KernelRegistry | None = None) -> list[dict[str, str]]:
    """The loaded modpack, in load order: [{id, version, name, hash}] (DOC §10.3:
    ids + versions + hash). Empty when no modpack is loaded in this process."""
    state = get_load_state(registry)
    if state is None:
        return []
    out = []
    for mod_id in state.load_order:
        st = state.statuses.get(mod_id)
        if st is None or not st.is_loaded or st.manifest is None:
            continue
        out.append({
            "id": mod_id,
            "version": st.manifest.version,
            "name": st.manifest.name,
            "hash": _status_hash(st),
        })
    return out


def describe_missing_mods(wanted: dict[str, str], registry: KernelRegistry | None = None) -> str:
    """One line per mod of ``wanted`` ({id: version spec}) that is not active as asked ("" if none)."""
    from axiom.kernel.api import version_satisfies

    state = get_load_state(registry)
    lines = []
    for mod_id, spec in wanted.items():
        if state is not None and mod_id not in state.statuses and any(
            st.is_loaded and _provides(st.manifest, mod_id) for st in state.statuses.values()
        ):
            continue  # a role that a running mod holds
        st = get_mod_status(mod_id, registry)
        label = mod_id if spec in ("", "*") else f"{mod_id} ({spec})"
        if st is None:
            lines.append(f"- {label}: not installed")
        elif st.manifest is not None and not version_satisfies(st.manifest.version, spec or "*"):
            lines.append(f"- {label}: version {st.manifest.version} installed")
        elif not st.is_loaded:
            off = st.state in (STATE_DISABLED, STATE_ENABLED) or not st.reason
            lines.append(f"- {label}: turned off" if off else f"- {label}: not running ({st.reason})")
    return "\n".join(lines)


def interface_unavailable_message(mod_id: str, registry: KernelRegistry | None = None) -> str | None:
    """Why the interface mod ``mod_id`` cannot run, with how to fix it (None = it is active).

    Launchers check the real status (dependencies, conflicts, failures...), not only
    the user's checkbox: an interface whose turn pipeline is gone must not start.
    """
    st = get_mod_status(mod_id, registry)
    if st is not None and st.state == STATE_ACTIVE:
        return None
    if st is None:
        reason = "it is not installed."
    elif st.state == STATE_DISABLED:
        reason = "it is disabled in your configuration."
    else:
        reason = f"it could not be loaded: {st.reason}"
    lines = [f"The interface mod '{mod_id}' is not available: {reason}"]
    if st is not None and st.state == STATE_DISABLED:
        lines.append(f"To re-enable it, run:\n    axiom mods enable {mod_id}")
    if not is_safe_mode():
        lines.append(
            "To repair your mods, start in safe mode (interface + minimal chat only):\n"
            "    python main.py --safe-mode    (or python main_web.py --safe-mode)\n"
            "then check them with:\n    axiom mods list"
        )
    return "\n\n".join(lines)
