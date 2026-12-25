"""axiom/cli/mods_cmd.py

CLI subcommands for mod packaging and management.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
from typing import Any
import zipfile

from axiom.kernel.archive import pack_mod
from axiom.kernel.manifest import ManifestError, ModManifest


def discover_installed_mods(extra_dirs: list[Path] | None = None) -> list[tuple[ModManifest, Path]]:
    """Installed mods (.axmod archives or unpacked dirs) from the official mods folder and the
    user mods folder — absolute paths, independent of the current directory, `dist/` excluded."""
    from axiom.kernel.loader import discover_mods
    return discover_mods(extra_dirs)


def add_mod_arguments(parser: argparse.ArgumentParser) -> None:
    """Configure subparser for `axiom mod ...` or `axiom mods ...`."""
    sub = parser.add_subparsers(dest="mod_action", required=True)

    # list
    list_p = sub.add_parser("list", help="List installed mods, status, and API compatibility.")
    list_p.set_defaults(func=run_mod_list)

    # enable
    enable_p = sub.add_parser("enable", help="Enable a mod in configuration.")
    enable_p.add_argument("mod_id", help="ID of the mod to enable (e.g. 'core.stat_dynamics').")
    enable_p.set_defaults(func=run_mod_enable)

    # disable
    disable_p = sub.add_parser("disable", help="Disable a mod in configuration.")
    disable_p.add_argument("mod_id", help="ID of the mod to disable.")
    disable_p.add_argument("--yes", "-y", action="store_true", help="Do not ask when other mods stop with it.")
    disable_p.set_defaults(func=run_mod_disable)

    # uninstall
    remove_p = sub.add_parser("uninstall", help="Remove a mod you installed (a copy is kept aside).")
    remove_p.add_argument("mod_id", help="ID of the mod to remove.")
    remove_p.set_defaults(func=run_mod_uninstall)

    # preset (§4.4)
    preset_p = sub.add_parser("preset", help="Start again from a set of mods: all, or the minimum.")
    preset_p.add_argument(
        "choice", choices=["all", "minimal"],
        help="'all' = every mod shipped with Axiom; 'minimal' = a chat and an AI, nothing else.",
    )
    preset_p.set_defaults(func=run_mods_preset)

    # patches (D13)
    patches_p = sub.add_parser("patches", help="List active Python function patches (and declared ones).")
    patches_p.add_argument(
        "--load",
        action="store_true",
        default=False,
        help="Load the modpack in this process first, to list the patches really installed.",
    )
    patches_p.set_defaults(func=run_mods_patches)

    # conflicts (§8, D13)
    conflicts_p = sub.add_parser("conflicts", help="Show mod conflicts and exclusive slot winners.")
    conflicts_p.set_defaults(func=run_mods_conflicts)

    # order (§8)
    order_p = sub.add_parser("order", help="Show or set the user load order of mods.")
    order_p.add_argument(
        "mod_ids",
        nargs="*",
        help="New preferred order (highest priority first). Without ids, print the effective order.",
    )
    order_p.set_defaults(func=run_mods_order)

    # validate
    validate_p = sub.add_parser("validate", help="Statically validate a mod directory or .axmod archive.")
    validate_p.add_argument("mod_path", help="Path to mod directory or .axmod archive.")
    validate_p.set_defaults(func=run_mod_validate)

    # pack
    pack_p = sub.add_parser("pack", help="Pack a mod directory into a .axmod archive.")
    pack_p.add_argument(
        "mod_dir",
        help="Path to the mod directory containing mod.toml.",
    )
    pack_p.add_argument(
        "-o",
        "--output",
        default=None,
        help="Destination path or directory for the resulting .axmod archive.",
    )
    pack_p.set_defaults(func=run_mod_pack)

    # new (Scaffold)
    new_p = sub.add_parser("new", help="Scaffold a new mod with standard structure and templates.")
    new_p.add_argument("mod_id", help="Namespaced mod identifier (e.g. 'author.my_mod').")
    new_p.add_argument(
        "--type",
        choices=["hook", "slot", "data", "content"],
        default="hook",
        help="Template archetype for the mod (default: 'hook'; 'content' = no code: lore, stats, rules, prompts).",
    )
    new_p.add_argument(
        "--dir",
        default=None,
        help="Custom destination directory (default: <user mods folder>/<mod_id>).",
    )
    new_p.add_argument("--author", default="Axiom Community", help="Author metadata.")
    new_p.add_argument("--description", default="", help="Short description.")
    new_p.set_defaults(func=run_mod_new)

    # test (Unified Mod Test Runner)
    test_p = sub.add_parser("test", help="Test and validate a mod or .axmod archive.")
    test_p.add_argument("mod_path", help="Path to mod directory or .axmod archive.")
    test_p.add_argument("--no-game", action="store_true", help="Skip the short scripted game.")
    test_p.set_defaults(func=run_mod_test)

    # dev (Hot-reload dev watcher)
    dev_p = sub.add_parser("dev", help="Watch mod directory and hot-reload upon file changes.")
    dev_p.add_argument("mod_dir", help="Path to the mod directory containing mod.toml.")
    dev_p.add_argument(
        "--interval",
        type=float,
        default=1.0,
        help="Polling interval in seconds (default: 1.0).",
    )
    dev_p.set_defaults(func=run_mod_dev)

    # generate (LLM Mod Creator)
    gen_p = sub.add_parser("generate", help="Generate or modify a mod using AI from a natural language prompt.")
    gen_p.add_argument("prompt", help="Natural language description of the desired mod functionality.")
    gen_p.add_argument(
        "--yes",
        "-y",
        action="store_true",
        default=False,
        help="Automatically apply and activate the generated mod without interactive confirmation.",
    )
    gen_p.add_argument("--change", metavar="MOD_ID", help="Change this installed mod as the prompt says, instead of a new one.")
    gen_p.set_defaults(func=run_mod_generate)

    # search (Store Catalog Query)
    search_p = sub.add_parser("search", help="Search mods in the store repository.")
    search_p.add_argument("query", nargs="?", default="", help="Keyword to search in mod catalogue.")
    search_p.add_argument("--repo", default=None, help="Custom repository index URL or path.")
    search_p.set_defaults(func=run_mods_search)

    # install (Store Package Installer)
    install_p = sub.add_parser("install", help="Install a mod from a file (.axmod), a folder, or a catalogue (--repo).")
    install_p.add_argument("mod_id", metavar="FILE_OR_ID", help="A .axmod file, a mod folder, or the ID of a mod of the catalogue.")
    install_p.add_argument("--version", default=None, help="Specific version to install.")
    install_p.add_argument("--dest", default=None, help="Destination folder (default: the user mods folder).")
    install_p.add_argument("--repo", default=None, help="Custom repository index URL or path.")
    install_p.set_defaults(func=run_mods_install)

    # store (the stores the user added, and making one)
    store_p = sub.add_parser("store", help="Mod stores: list, add, remove, or build one from a folder.")
    store_sub = store_p.add_subparsers(dest="store_action", required=True)
    store_sub.add_parser("list", help="The stores you added.")
    for action, text in (("add", "Add a store: the address of its site."), ("remove", "Forget a store. Its mods stay.")):
        store_sub.add_parser(action, help=text).add_argument("address", help="Address of the store (or its name, to remove it).")
    build_p = store_sub.add_parser("build", help="Write the list of the mods of a folder, ready to be put on a site.")
    build_p.add_argument("folder", help="Folder that holds the mods (.axmod files or mod folders).")
    build_p.add_argument("--name", default="", help="Name of the store.")
    build_p.add_argument("--description", default="", help="A sentence about it.")
    store_p.set_defaults(func=run_mods_store)

    # update (Store Mod Updater)
    update_p = sub.add_parser("update", help="Check for mod updates in the store.")
    update_p.add_argument("mod_id", nargs="?", default=None, help="Specific mod to update (checks all if omitted).")
    update_p.add_argument("--repo", default=None, help="Custom repository index URL or path.")
    update_p.set_defaults(func=run_mods_update)




def run_mods_patches(args: argparse.Namespace) -> int:
    """Handler for `axiom mods patches` command (Rule D13).

    Lists only patches really installed in this process (never an inactive one). In a
    fresh CLI process no mod is loaded: `--load` loads the modpack first; otherwise the
    patches declared in the manifests are shown in a separate, explicitly labelled list.
    """
    from axiom.kernel.patcher import get_active_patches

    if getattr(args, "load", False):
        from axiom.kernel.loader import get_kernel_registry
        get_kernel_registry()

    active_records = get_active_patches()
    if active_records:
        print(f"{'Target Function':<35} {'Type':<10} {'Mod ID':<20} {'Priority'}")
        print("-" * 75)
        for r in sorted(active_records, key=lambda x: (x.target_name, x.priority)):
            print(f"{r.target_name:<35} {r.patch_type.value:<10} {r.mod_id:<20} {r.priority}")
        return 0

    declared: list[tuple[str, str]] = []
    for manifest, _ in discover_installed_mods():
        for patch_target in manifest.contributes.patches:
            declared.append((patch_target, manifest.id))

    print("No active function patch in this process.")
    if declared:
        print("\nDeclared in manifests (NOT active here; run with --load to load the modpack):")
        for target, mod_id in declared:
            print(f"  {target:<35} {mod_id}")
    return 0


def run_mods_conflicts(args: argparse.Namespace) -> int:
    """Handler for `axiom mods conflicts` (§8, D13): declared conflicts, cycles and
    exclusive slots claimed by several mods (first in mod order wins)."""
    from axiom.config import load_config
    from axiom.kernel.loader import get_load_state, plan_modpack

    plan = plan_modpack(discover_installed_mods(), load_config())
    report = plan.report
    found = False
    for loser, winner, explanation in report.conflicts:
        found = True
        print(f"CONFLICT  {explanation}: '{winner}' wins, '{loser}' is not loaded.")
    for cycle in report.cycles:
        found = True
        print(f"CYCLE     {' -> '.join(cycle)}: these mods are not loaded.")
    exclusive = dict(plan.exclusive_conflicts)
    state = get_load_state()
    if state is not None:
        exclusive.update(state.registry.get_slot_conflicts())
    for slot, mods in sorted(exclusive.items()):
        found = True
        others = ", ".join(mods[1:])
        print(f"EXCLUSIVE '{slot}': {', '.join(mods)} provide it; '{mods[0]}' wins (ignored: {others}).")
    if not found:
        print("No conflict between the enabled mods.")
    return 0


def run_mods_order(args: argparse.Namespace) -> int:
    """Handler for `axiom mods order [ids...]` (§8)."""
    from axiom.config import load_config, save_config
    from axiom.kernel.loader import get_user_mod_order, plan_modpack, set_user_mod_order

    cfg = load_config()
    if args.mod_ids:
        if not all([_is_installed(m.strip()) for m in args.mod_ids if m.strip()]):
            return 1
        set_user_mod_order(cfg, [m.strip() for m in args.mod_ids if m.strip()])
        save_config(cfg)
        print("Mod order saved.")
    plan = plan_modpack(discover_installed_mods(), cfg)
    print(f"User order: {', '.join(get_user_mod_order(cfg)) or '(none: alphabetical under constraints)'}")
    print("Effective load order (dependencies and before/after constraints applied):")
    for i, mod_id in enumerate(plan.load_order, 1):
        print(f"  {i:>2}. {mod_id}")
    return 0


def run_mod_validate(args: argparse.Namespace) -> int:
    """Handler for `axiom mod validate <path>` command."""
    import tempfile

    from axiom.kernel.patcher import _underlying_function, resolve_target
    from axiom.kernel.store import StoreError, safe_extract_zip
    from axiom.kernel.tester import validate_mod_static

    target_path = Path(args.mod_path).resolve()
    if not target_path.exists():
        print(f"Error: Path does not exist: {target_path}", file=sys.stderr)
        return 1

    tmp_ctx = None
    try:
        if target_path.is_file():
            tmp_ctx = tempfile.TemporaryDirectory(prefix="axiom_validate_")
            try:
                inspect_dir = safe_extract_zip(target_path, tmp_ctx.name)
            except (StoreError, zipfile.BadZipFile) as err:
                print(f"Manifest validation failed for {target_path}: {err}", file=sys.stderr)
                return 1
        else:
            inspect_dir = target_path

        static = validate_mod_static(inspect_dir)
        if static.manifest is None:
            print(f"Manifest validation failed for {target_path}: {'; '.join(static.errors)}", file=sys.stderr)
            return 1

        manifest = static.manifest
        from axiom.mod_data import check_mod
        errors = static.errors + check_mod(inspect_dir)

        # Verify that all declared patch targets exist AND are patchable Python functions (H5).
        for patch_target in manifest.contributes.patches:
            try:
                owner, attr, func = resolve_target(patch_target)
                if not getattr(func, "_is_patchable", False):
                    _underlying_function(owner, attr, func)
            except Exception as err:
                errors.append(f"Declared patch target '{patch_target}' cannot be patched: {err}")

        if errors:
            print(f"Validation FAILED for mod '{manifest.id}' (v{manifest.version}):", file=sys.stderr)
            for e in errors:
                print(f"  - {e}", file=sys.stderr)
            return 1

        print(f"Mod '{manifest.id}' (v{manifest.version}) is valid. {len(manifest.contributes.patches)} patch target(s) verified.")
        return 0
    finally:
        if tmp_ctx is not None:
            tmp_ctx.cleanup()


def run_mod_list(args: argparse.Namespace) -> int:
    """Handler for `axiom mods list` command.

    Shows the real status of each mod (B5): the plan computed from the manifests
    (user choice, safe mode, Python packages, API, dependencies with cascade, conflicts,
    cycles) merged with what happened in this process if mods were loaded (init errors,
    runtime faults).
    """
    from axiom.config import load_config
    from axiom.kernel.api import KERNEL_API
    from axiom.kernel.loader import get_load_state, get_mod_search_dirs, plan_modpack

    cfg = load_config()
    mods = discover_installed_mods()

    if not mods:
        dirs = ", ".join(str(d) for d in get_mod_search_dirs())
        print(f"No mods found in the mod folders ({dirs}).")
        return 0

    plan = plan_modpack(mods, cfg)
    statuses = dict(plan.statuses)
    state = get_load_state()
    if state is not None:
        statuses.update({k: v for k, v in state.statuses.items() if k in statuses})

    from axiom.kernel.loader import get_official_mods_dir
    from axiom.kernel.tester import validate_mod_static
    from axiom.mod_data import check_mod
    official = get_official_mods_dir().resolve()
    broken: dict[str, str] = {}
    for manifest, path in mods:  # a mod of the player: read without running it
        if Path(path).is_dir() and Path(path).resolve().parent != official:
            problems = validate_mod_static(path).errors + check_mod(path)
            if problems:
                broken[manifest.id] = problems[0]

    print(f"{'MOD ID':<28} {'VERSION':<10} {'STATUS':<12} {'ORDER':<6} {'API':<8} {'NAME'}")
    print("-" * 90)
    for manifest, _path in mods:
        st = statuses[manifest.id]
        status = "enabled" if st.state in ("enabled", "active") else "disabled"
        if status == "enabled" and manifest.id in broken:
            status = "BROKEN"
        order = str(st.order + 1) if st.order is not None and status == "enabled" else "-"
        api_compat = f"v{manifest.axiom_api} (OK)" if manifest.axiom_api == KERNEL_API else f"v{manifest.axiom_api} (!)"
        print(f"{manifest.id:<28} {manifest.version:<10} {status:<12} {order:<6} {api_compat:<8} {manifest.localized_name()}")
        if st.reason:
            print(f"    -> {st.state}: {st.reason}")
        elif manifest.id in broken:
            print(f"    -> cannot work: {broken[manifest.id]}")
    if plan.exclusive_conflicts or plan.report.conflicts or plan.report.cycles:
        print("\nConflicts found: run 'axiom mods conflicts' for details.")
    return 0


def _is_installed(mod_id: str) -> bool:
    """True if the mod is installed; otherwise says so."""
    if any(m.id == mod_id for m, _ in discover_installed_mods()):
        return True
    print(f"No installed mod is called '{mod_id}' (see 'axiom mods list').", file=sys.stderr)
    return False


def run_mod_enable(args: argparse.Namespace) -> int:
    """Handler for `axiom mods enable <mod_id>` command."""
    from axiom.config import load_config, save_config
    from axiom.kernel.loader import plan_modpack, set_mod_enabled

    mod_id = args.mod_id.strip()
    if not _is_installed(mod_id):
        return 1
    cfg = load_config()
    set_mod_enabled(cfg, mod_id, True)
    save_config(cfg)
    planned = plan_modpack(discover_installed_mods(), cfg).statuses.get(mod_id)
    if planned is not None and planned.state not in ("enabled", "active"):
        print(f"Mod '{mod_id}' is turned on, but cannot run: {planned.reason or planned.state}")
        return 1
    print(f"Mod '{mod_id}' enabled successfully.")
    return 0


def run_mods_preset(args: argparse.Namespace) -> int:
    """Handler for `axiom mods preset all|minimal` command."""
    from axiom.config import load_config, save_config
    from axiom.kernel.loader import choose_mods

    cfg = load_config()
    turned_off = choose_mods(cfg, args.choice)
    save_config(cfg)
    if args.choice == "all":
        print("All the mods shipped with Axiom are enabled.")
    else:
        print(f"Minimal set: {len(turned_off)} mod(s) turned off. Enable one with 'axiom mods enable <id>'.")
    return 0


def run_mod_disable(args: argparse.Namespace) -> int:
    """Handler for `axiom mods disable <mod_id>` command."""
    from axiom.config import load_config, save_config
    from axiom.kernel.loader import plan_modpack, set_mod_enabled

    mod_id = args.mod_id.strip()
    if not _is_installed(mod_id):
        return 1
    cfg = load_config()
    mods = discover_installed_mods()

    def running() -> set[str]:
        return {m for m, st in plan_modpack(mods, cfg).statuses.items() if st.state in ("enabled", "active")}

    before = running()
    set_mod_enabled(cfg, mod_id, False)
    also = sorted(before - running() - {mod_id})
    if also:
        print(f"These mods need '{mod_id}' and stop with it: {', '.join(also)}.")
        if not args.yes and sys.stdin.isatty() and not _yes("Turn it off anyway?"):
            print("Nothing was changed.")
            return 1
    save_config(cfg)
    print(f"Mod '{mod_id}' disabled successfully. Enable it again with: axiom mods enable {mod_id}")
    return 0


def run_mod_uninstall(args: argparse.Namespace) -> int:
    """Handler for `axiom mods uninstall <mod_id>`."""
    from axiom.kernel.store import StoreError, uninstall_mod
    try:
        aside = uninstall_mod(args.mod_id.strip())
    except StoreError as err:
        print(err, file=sys.stderr)
        return 1
    print(f"Mod '{args.mod_id}' removed. A copy is kept in: {aside}")
    return 0


_NO_CATALOGUE = (
    "There is no public catalogue of mods yet. Install a mod you received with: axiom mods install FILE.axmod "
    "(or name a catalogue with --repo)."
)


def _stores() -> list[dict[str, str]]:
    from axiom.kernel.stores import added_stores
    return added_stores()


def _has_catalogue(args: argparse.Namespace) -> bool:
    if args.repo:
        return True
    from axiom.kernel.store import fetch_store_index
    try:
        if fetch_store_index():
            return True
    except Exception:
        pass
    print(_NO_CATALOGUE, file=sys.stderr)
    return False


def run_mod_pack(args: argparse.Namespace) -> int:
    """Handler for `axiom mod pack` command."""
    try:
        dest = pack_mod(args.mod_dir, args.output)
        print(f"Mod successfully packaged: {dest}")
        return 0
    except (ManifestError, FileNotFoundError) as err:
        print(f"Error packing mod: {err}", file=sys.stderr)
        return 1
    except Exception as err:
        print(f"Unexpected error: {err}", file=sys.stderr)
        return 2


def run_mod_new(args: argparse.Namespace) -> int:
    """Handler for `axiom mod new` command."""
    from axiom.kernel.scaffold import scaffold_mod

    try:
        created_dir = scaffold_mod(
            mod_id=args.mod_id,
            mod_type=args.type,
            target_dir=args.dir,
            author=args.author,
            description=args.description,
        )
        print(f"Successfully scaffolded new '{args.type}' mod '{args.mod_id}' at:")
        print(f"  {created_dir}")
        print("\nNext steps:")
        print(f"  1. Edit {created_dir}/{'data/' if args.type == 'content' else 'main.py'}")
        print(f"  2. Run tests: axiom mod test {created_dir}")
        print(f"  3. Enable mod: axiom mods enable {args.mod_id}")
        return 0
    except (ValueError, FileExistsError) as err:
        print(f"Error creating mod: {err}", file=sys.stderr)
        return 1
    except Exception as err:
        print(f"Unexpected error: {err}", file=sys.stderr)
        return 2


def run_mod_test(args: argparse.Namespace) -> int:
    """Handler for `axiom mod test` command."""
    from axiom.kernel.tester import test_mod

    result = test_mod(args.mod_path)
    played = False
    if result.passed and not getattr(args, "no_game", False):
        from axiom.testing.mod_game import check_mod_in_game
        print("Playing a short scripted game with the mod...")
        game = check_mod_in_game(args.mod_path)
        played = not game.skipped
        result.errors += game.problems
        result.passed = not result.errors
    if result.passed:
        name_str = f"'{result.manifest.id}' (v{result.manifest.version})" if result.manifest else f"'{args.mod_path}'"
        if played:
            print(f"SUCCESS: Mod {name_str} passed all structural and functional tests.")
        else:
            why = f": {game.skipped}" if not getattr(args, "no_game", False) else ""
            print(f"Mod {name_str} is well formed, but was NOT tried in a game{why}.")
        if result.pytest_output:
            print("\nTest suite output:")
            print(result.pytest_output.strip())
        return 0
    else:
        print(f"FAILED: Mod testing failed for '{args.mod_path}':", file=sys.stderr)
        for err in result.errors:
            print(f"  - {err}", file=sys.stderr)
        if result.pytest_output:
            print("\nTest runner output:", file=sys.stderr)
            print(result.pytest_output.strip(), file=sys.stderr)
        return 1


def run_mod_dev(args: argparse.Namespace) -> int:
    """Handler for `axiom mod dev` command."""
    from axiom.kernel.dev import watch_mod

    try:
        watch_mod(args.mod_dir, interval=args.interval)
        return 0
    except KeyboardInterrupt:
        print("\n[ModDev] Stopped watching.")
        return 0
    except Exception as err:
        print(f"[ModDev] Fatal error: {err}", file=sys.stderr)
        return 1


def _print_colored_diff(diff_text: str) -> None:
    """Print diff with ANSI color formatting if terminal supports it."""
    is_tty = sys.stdout.isatty()
    green = "\033[32m" if is_tty else ""
    red = "\033[31m" if is_tty else ""
    cyan = "\033[36m" if is_tty else ""
    bold = "\033[1m" if is_tty else ""
    reset = "\033[0m" if is_tty else ""

    for line in diff_text.splitlines():
        if line.startswith("+++") or line.startswith("---"):
            print(f"{bold}{line}{reset}")
        elif line.startswith("+"):
            print(f"{green}{line}{reset}")
        elif line.startswith("-"):
            print(f"{red}{line}{reset}")
        elif line.startswith("@@"):
            print(f"{cyan}{line}{reset}")
        else:
            print(line)


_MAX_FIXES = 3


def _yes(question: str) -> bool | None:
    """The user's answer, None when they leave."""
    try:
        return input(f"\n{question} [y/N]: ").strip().lower() in ("y", "yes", "oui", "o")
    except (KeyboardInterrupt, EOFError):
        return None


def run_mod_generate(args: argparse.Namespace) -> int:
    """Handler for `axiom mod generate` command (Rule §12 & D14).

    Nothing generated is executed before the user's confirmation: the diff and a static
    validation are shown first; the mod's tests run only after "yes", before install.
    When they fail the AI may correct its mod, which is then shown and confirmed again.
    """
    from axiom.kernel.loader import get_kernel_registry

    creator = get_kernel_registry().get_service("mod_creator")
    if creator is None:
        print("The mod creator is not available: enable the mod 'axiom.mod_creator'.", file=sys.stderr)
        return 1

    print(f"Generating mod from prompt: \"{args.prompt}\"...")
    try:
        changed = getattr(args, "change", None)
        result = creator.change_mod(changed, args.prompt) if changed else creator.generate_mod(args.prompt)
    except Exception as err:
        print(f"Error generating mod: {err}", file=sys.stderr)
        return 1

    fixes = 0
    while True:
        _show_generated_mod(result)
        if not args.yes:
            choice = _yes("Install and enable this mod?")
            if choice is None:
                print("\nAborted.")
                return 1
            if not choice:
                print(f"\nNot installed. The files are kept in the preparation folder:\n  {result.staged_dir}")
                return 0
        try:
            dest_dir, axmod_path = creator.apply_generated_mod(result.staged_dir, expected_mod_id=result.mod_id)
            break
        except creator.ModTestsFailedError as err:
            print(f"\nThe tests of the mod failed, nothing was installed:\n{err}", file=sys.stderr)
            if fixes == _MAX_FIXES or not (args.yes or _yes("Ask the AI to correct its mod?")):
                return 1
            fixes += 1
            print("\nCorrecting...")
            try:
                result = creator.fix_mod(result.staged_dir, str(err))
            except Exception as fix_err:
                print(f"\nIt could not be corrected: {fix_err}", file=sys.stderr)
                return 1
        except Exception as err:
            print(f"\nIt could not be installed: {err}", file=sys.stderr)
            return 1
    print(f"\nMod '{result.mod_id}' installed in: {dest_dir}")
    if axmod_path:
        print(f"Archive: {axmod_path}")
    print("The mod is enabled.")
    return 0


def _show_generated_mod(result: Any) -> None:
    print("\n" + "=" * 65)
    print(f"GENERATED MOD: {result.mod_id} (v{result.manifest.version})")
    print(f"Preparation folder: {result.staged_dir}")
    print("=" * 65)

    for rel_path, diff in result.file_diffs.items():
        print(f"\nDiff for {rel_path}:")
        print("-" * 50)
        _print_colored_diff(diff)

    print("\n" + "-" * 65)
    if result.validation_passed:
        print("Static validation (no code executed): PASSED")
    else:
        print("Static validation (no code executed): PROBLEMS FOUND")
        if result.error_report:
            print(result.error_report)
    print("The mod's tests will run only after your confirmation.")


def run_mods_search(args: argparse.Namespace) -> int:
    """Handler for `axiom mods search [query]` command."""
    from axiom.kernel.store import search_store

    if not args.repo and _stores():
        for store in _stores():
            print(f"== {store['name']}  {store['address']}")
            run_mods_search(argparse.Namespace(query=args.query, repo=store["address"]))
        return 0
    if not _has_catalogue(args):
        return 1

    try:
        results = search_store(args.query, repo_url=args.repo)
    except Exception as err:
        print(f"Error querying store: {err}", file=sys.stderr)
        return 1

    if not results:
        print(f"No mods found matching '{args.query}'.")
        return 0

    print(f"{'MOD ID':<25} {'VERSION':<10} {'NAME':<28} {'AUTHOR'}")
    print("-" * 80)
    for entry in results:
        print(f"{entry.id:<25} {entry.version:<10} {entry.name:<28} {entry.author or 'Community'}")
    return 0


def run_mods_store(args: argparse.Namespace) -> int:
    """Handler for `axiom mods store list|add|remove|build`."""
    from axiom.kernel import stores

    try:
        if args.store_action == "add":
            store = stores.add_store(args.address)
            print(f"'{store.name}' added: {len(store.mods)} mods.\n  {store.address}")
            print("Axiom does not check what a store offers: install only what comes from someone you trust.")
        elif args.store_action == "remove":
            if not stores.remove_store(args.address):
                print(f"No such store: {args.address}", file=sys.stderr)
                return 1
            print("Store removed. The mods that came from it stay.")
        elif args.store_action == "build":
            index, ids = stores.build_store(args.folder, args.name, args.description)
            print(f"{index}: {len(ids)} mods ({', '.join(ids) or 'none'})")
            print("Put the whole folder on your site, then give its address.")
        else:
            for store in stores.added_stores():
                print(f"{store['name']}\n  {store['address']}")
            if not stores.added_stores():
                print("No store yet: axiom mods store add <address>")
        return 0
    except stores.StoreError as err:
        print(err, file=sys.stderr)
        return 1


def _find_in_stores(mod_id: str) -> str | None:
    """The store that offers this mod, among those the user added. None, with a message, unless exactly one does."""
    from axiom.kernel import stores

    found = []
    for store in stores.added_stores():
        try:
            if any(e.id == mod_id for e in stores.open_store(store["address"]).mods):
                found.append(store["address"])
        except stores.StoreError as err:
            print(err, file=sys.stderr)
    if len(found) == 1:
        return found[0]
    print(f"Several stores offer '{mod_id}', choose with --repo:\n  " + "\n  ".join(found) if found
          else f"No store you added offers '{mod_id}'.", file=sys.stderr)
    return None


def run_mods_install(args: argparse.Namespace) -> int:
    """Handler for `axiom mods install <mod_id>` command."""
    from axiom.kernel.store import ModIntegrityError, StoreError, install_mod_from_file, install_mod_from_store
    from axiom.mod_data import check_mod

    if Path(args.mod_id).expanduser().exists() or args.mod_id.lower().endswith((".axmod", ".zip")):
        try:
            manifest = install_mod_from_file(args.mod_id, check=check_mod)
        except StoreError as err:
            print(err, file=sys.stderr)
            return 1
        print(f"Mod '{manifest.id}' ({manifest.localized_name()}) installed and enabled.")
        return 0
    if not args.repo and _stores():
        args.repo = _find_in_stores(args.mod_id)
        if args.repo is None:
            return 1
    if not _has_catalogue(args):
        return 1
    print(f"Resolving mod '{args.mod_id}' from store...")
    try:
        installed_path = install_mod_from_store(
            mod_id=args.mod_id,
            version=args.version,
            dest_dir=args.dest,
            repo_url=args.repo,
            enable=True,
        )
        print(f"SUCCESS: Mod '{args.mod_id}' verified and installed to:")
        print(f"  {installed_path}")
        print("Mod enabled in settings.json.")
        return 0
    except ModIntegrityError as err:
        print(f"SECURITY ALERT: Cryptographic verification failed:\n{err}", file=sys.stderr)
        return 1
    except StoreError as err:
        print(f"Store installation error: {err}", file=sys.stderr)
        return 1
    except Exception as err:
        print(f"Unexpected error installing mod: {err}", file=sys.stderr)
        return 2


def run_mods_update(args: argparse.Namespace) -> int:
    """Handler for `axiom mods update [<mod_id>]` command."""
    from axiom.config import load_config
    from axiom.kernel.loader import get_official_mods_dir, is_mod_enabled_in_config
    from axiom.kernel.store import _version_sort_key, fetch_store_index, install_mod_from_store

    if not _has_catalogue(args):
        return 1
    try:
        remote_entries = fetch_store_index(repo_url=args.repo, refresh=True)
    except Exception as err:
        print(f"Error fetching store index: {err}", file=sys.stderr)
        return 1

    from axiom.kernel.api import KERNEL_API

    store_map: dict[str, Any] = {}
    for entry in remote_entries:
        if entry.axiom_api != KERNEL_API:
            continue
        prev = store_map.get(entry.id)
        if prev is None or _version_sort_key(entry.version) > _version_sort_key(prev.version):
            store_map[entry.id] = entry
    installed = discover_installed_mods()
    official_root = get_official_mods_dir().resolve()
    cfg = load_config()

    mods_to_check = installed
    if args.mod_id:
        mods_to_check = [item for item in installed if item[0].id == args.mod_id]
        if not mods_to_check:
            print(f"Mod '{args.mod_id}' is not installed locally.")
            return 1

    updates_found = 0
    for manifest, mod_path in mods_to_check:
        if manifest.id not in store_map:
            continue
        remote = store_map[manifest.id]
        is_newer = _version_sort_key(remote.version) > _version_sort_key(manifest.version)

        if is_newer:
            # Official shipped mods take precedence over user_mods_dir in discover_mods;
            # installing a copy into user_mods_dir would be shadowed permanently.
            try:
                if Path(mod_path).resolve().is_relative_to(official_root):
                    print(
                        f"Skipping official shipped mod '{manifest.id}' (v{manifest.version} -> v{remote.version}): "
                        "update Axiom AI to upgrade bundled official mods."
                    )
                    continue
            except OSError:
                pass
            updates_found += 1
            was_enabled = is_mod_enabled_in_config(manifest.id, cfg, manifest)
            print(f"Update available for '{manifest.id}': v{manifest.version} -> v{remote.version}")
            try:
                install_mod_from_store(
                    manifest.id,
                    version=remote.version,
                    repo_url=args.repo,
                    enable=was_enabled,
                )
                print(f"  -> Upgraded '{manifest.id}' to v{remote.version}")
            except Exception as exc:
                print(f"  -> Failed to upgrade '{manifest.id}': {exc}", file=sys.stderr)

    if updates_found == 0:
        print("All inspected mods are up to date.")
    return 0


