"""axiom/kernel/tester.py

Unified mod testing and structural verification engine (`axiom mod test`).
Validates manifest, hook/slot declarations, forbidden UI imports (Rule D4),
and executes pytest test suites in an isolated subprocess.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
import importlib.util
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from typing import Any
import zipfile

from axiom.kernel.context import ModContext
from axiom.kernel.manifest import ManifestError, ModManifest, load_manifest
from axiom.kernel.registry import KernelRegistry
from axiom.logger import logger


_HOOK_SLOT_NAME_REGEX = re.compile(r"^[a-zA-Z0-9_.-]+:[a-zA-Z0-9_.-]+$")

_FORBIDDEN_UI_MODULES = {
    "PySide6",
    "PySide2",
    "PyQt6",
    "PyQt5",
    "ui",
    "main_web",
}

# ctx methods whose first literal argument names a hook / a slot
_HOOK_CALLS = {"register_hook"}
_SLOT_CALLS = {"contribute_slot"}


@dataclass
class ModTestResult:
    """Outcome of testing and validating a mod."""

    passed: bool
    manifest: ModManifest | None
    errors: list[str] = field(default_factory=list)
    pytest_output: str = ""


def _is_forbidden_ui_import(module_name: str) -> bool:
    if not module_name:
        return False
    root_pkg = module_name.split(".")[0]
    if root_pkg in _FORBIDDEN_UI_MODULES:
        return True
    if module_name == "mods.axiom.ui" or module_name.startswith("mods.axiom.ui."):
        return True
    if module_name.startswith("mods.axiom_ui_"):
        return True
    return False


def _scan_for_forbidden_ui_imports(py_file: Path) -> list[str]:
    """Scan a Python file for direct imports of UI packages without declared dependency."""
    violations: list[str] = []
    try:
        source = py_file.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(py_file))
    except Exception as err:
        violations.append(f"Syntax error reading {py_file.name}: {err}")
        return violations

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if _is_forbidden_ui_import(alias.name):
                    violations.append(
                        f"Line {node.lineno}: forbidden UI import 'import {alias.name}'"
                    )
        elif isinstance(node, ast.ImportFrom):
            if node.module and _is_forbidden_ui_import(node.module):
                violations.append(
                    f"Line {node.lineno}: forbidden UI import 'from {node.module} import ...'"
                )
    return violations


def _scan_extension_point_calls(py_file: Path) -> list[tuple[str, str, int]]:
    """Return (kind, name, line) for ctx.register_hook("...") / ctx.contribute_slot("...") literals."""
    found: list[tuple[str, str, int]] = []
    try:
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    except Exception:
        return found
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        attr = node.func.attr
        kind = "hook" if attr in _HOOK_CALLS else "slot" if attr in _SLOT_CALLS else None
        if kind is None:
            continue
        target_node = node.args[0] if node.args else None
        if target_node is None:
            expected_kw = "hook_name" if kind == "hook" else "slot_name"
            for kw in node.keywords:
                if kw.arg in (expected_kw, "name"):
                    target_node = kw.value
                    break
        if isinstance(target_node, ast.Constant) and isinstance(target_node.value, str):
            found.append((kind, target_node.value, node.lineno))
    return found


def validate_mod_static(target_dir: Path | str) -> ModTestResult:
    """Validate an unpacked mod WITHOUT executing any of its code.

    Checks the manifest (namespaced id, SemVer, kernel API, dependency specs), the
    syntax of every .py file (AST), the hook/slot names declared in the manifest and
    used literally in the code against the public catalogue (`axiom.kernel.api`), and
    forbidden UI imports (Rule D4).
    """
    from axiom.kernel.api import KERNEL_API, check_extension_point

    target_dir = Path(target_dir).resolve()
    errors: list[str] = []
    try:
        manifest = load_manifest(target_dir)
    except ManifestError as err:
        return ModTestResult(passed=False, manifest=None, errors=[f"Manifest error: {err}"])
    except Exception as err:
        return ModTestResult(passed=False, manifest=None, errors=[f"Unexpected manifest failure: {err}"])

    if manifest.axiom_api != KERNEL_API:
        errors.append(f"Manifest requires axiom_api={manifest.axiom_api}; this kernel provides {KERNEL_API}.")

    own_slots = frozenset(manifest.provides_slots)
    from axiom.kernel.api import _RESERVED_NAMESPACES, PUBLIC_SLOTS
    for declared_slot in manifest.provides_slots:
        if (
            declared_slot.startswith(_RESERVED_NAMESPACES)
            and declared_slot not in PUBLIC_SLOTS
            and not manifest.id.startswith(_RESERVED_NAMESPACES)
        ):
            errors.append(
                f"mod.toml [provides_slots]: '{declared_slot}' uses reserved namespace 'axiom.*'."
            )
    for hook_name in manifest.contributes.hooks:
        msg = check_extension_point(hook_name, "hook", frozenset())
        if msg:
            errors.append(f"mod.toml [contributes].hooks: {msg}")
    for slot_name in manifest.contributes.slots:
        msg = check_extension_point(slot_name, "slot", own_slots)
        if msg:
            errors.append(f"mod.toml [contributes].slots: {msg}")

    for py_file in sorted(target_dir.rglob("*.py")):
        rel = py_file.relative_to(target_dir).as_posix()
        try:
            ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        except SyntaxError as err:
            errors.append(f"Syntax error in '{rel}' line {err.lineno}: {err.msg}")
            continue
        except Exception as err:
            errors.append(f"Cannot read '{rel}': {err}")
            continue
        rel_parts = py_file.relative_to(target_dir).parts
        if rel_parts and rel_parts[0] == "tests":
            continue
        for kind, name, line in _scan_extension_point_calls(py_file):
            msg = check_extension_point(name, kind, own_slots if kind == "slot" else frozenset())
            if msg:
                errors.append(f"'{rel}' line {line}: {msg}")

    errors.extend(_check_ui_imports(target_dir, manifest))
    return ModTestResult(passed=not errors, manifest=manifest, errors=errors)


def _check_ui_imports(target_dir: Path, manifest: ModManifest) -> list[str]:
    """Rule D4: no UI import unless an explicit UI mod dependency is declared.
    A mod that is itself an interface (`provides = ["user_interface"]`) needs none."""
    errors: list[str] = []
    if "user_interface" in manifest.ordering.provides:
        return errors
    has_ui_dep = any(dep_id.startswith("axiom.ui.") for dep_id in manifest.dependencies)
    if has_ui_dep:
        return errors
    for py_file in target_dir.rglob("*.py"):
        # Only exempt the top-level tests/ directory (not arbitrary sub/tests/).
        rel_parts = py_file.relative_to(target_dir).parts
        if rel_parts and rel_parts[0] == "tests":
            continue
        for v in _scan_for_forbidden_ui_imports(py_file):
            rel = py_file.relative_to(target_dir).as_posix()
            errors.append(
                f"Forbidden UI dependency violation in '{rel}': {v} "
                f"(Rule D4: Declare an explicit UI dependency in mod.toml if UI is required)."
            )
    return errors


def test_mod(mod_path: Path | str) -> ModTestResult:
    """Test and validate a mod directory or .axmod archive.

    Checks:
      1. Manifest parsing and SemVer validation.
      2. Hooks/slots declared or used are real public extension points (no unknown
         `axiom.*` name), every .py file parses.
      3. Absence of forbidden UI imports (Rule D4) unless UI dependencies are declared.
      4. Runtime initialization inside an isolated ModContext (EXECUTES the mod's code).
      5. Execution of pytest suite inside tests/ if present (EXECUTES the tests).

    For code that must not run yet (e.g. LLM-generated, before confirmation), use
    `validate_mod_static()` instead.

    Returns:
        ModTestResult with pass/fail status, errors, and test output.
    """
    path = Path(mod_path).resolve()
    if not path.exists():
        return ModTestResult(
            passed=False,
            manifest=None,
            errors=[f"Target path does not exist: {path}"],
        )

    errors: list[str] = []

    # If it's a file, check if it's an .axmod archive
    if path.is_file():
        if path.suffix.lower() not in (".axmod", ".zip"):
            return ModTestResult(
                passed=False,
                manifest=None,
                errors=[f"Unsupported mod file extension: {path.name} (expected .axmod)"],
            )
        # Unpack archive into temporary directory with Zip Slip protection
        from axiom.kernel.store import StoreError, safe_extract_zip

        temp_dir = tempfile.TemporaryDirectory()
        try:
            try:
                target_dir = safe_extract_zip(path, temp_dir.name)
            except (StoreError, zipfile.BadZipFile) as err:
                return ModTestResult(
                    passed=False,
                    manifest=None,
                    errors=[str(err)],
                )
            return _test_mod_directory(target_dir, is_archive=True, original_path=path)
        finally:
            temp_dir.cleanup()
    else:
        return _test_mod_directory(path, is_archive=False, original_path=path)


def _test_mod_directory(
    target_dir: Path,
    is_archive: bool = False,
    original_path: Path | None = None,
) -> ModTestResult:
    """Internal test runner for an unpacked mod directory."""
    errors: list[str] = []
    manifest: ModManifest | None = None

    # 1-3. Static validation (manifest, names of hooks/slots, AST, UI imports)
    static = validate_mod_static(target_dir)
    if static.manifest is None:
        return static
    manifest = static.manifest
    errors.extend(static.errors)
    # Never execute code or tests of a mod that already failed static validation (H3).
    if errors:
        return ModTestResult(passed=False, manifest=manifest, errors=errors)

    # 4. Runtime load & init check
    main_py = target_dir / "main.py"
    if main_py.is_file():
        from axiom.kernel.importer import _ROOTS, register_mod_root, unregister_mod_root
        from axiom.kernel.registry import SlotRule, get_active_registry, set_active_registry

        prev_root = _ROOTS.get(manifest.id)
        prev_registry = get_active_registry()
        # Do not clobber the global active registry while testing a candidate mod.
        registry = KernelRegistry(activate=False)
        ctx = ModContext(manifest, registry)
        module_name = f"test_load_mod_{manifest.id.replace('.', '_').replace('-', '_')}"
        mod_pkg_prefix = f"mods.{manifest.id}"
        mod_pkg_underscored = f"mods.{manifest.id.replace('.', '_')}"
        preexisting_mod_pkgs = {
            n for n in sys.modules
            if n == mod_pkg_prefix or n.startswith(mod_pkg_prefix + ".")
            or n == mod_pkg_underscored or n.startswith(mod_pkg_underscored + ".")
        }

        register_mod_root(manifest.id, target_dir)
        try:
            for slot_name, rule_str in getattr(manifest, "provides_slots", {}).items():
                try:
                    rule = SlotRule(rule_str.lower())
                except ValueError:
                    rule = SlotRule.COLLECT
                ctx.declare_slot(slot_name, rule)

            from axiom.kernel.loader import check_manifest_schema, register_manifest_schema
            register_manifest_schema(manifest, target_dir, ctx)
            spec = importlib.util.spec_from_file_location(
                module_name, main_py, submodule_search_locations=[str(target_dir)]
            )
            if spec is None or spec.loader is None:
                errors.append(f"Cannot load module spec for {main_py}")
            else:
                module = importlib.util.module_from_spec(spec)
                sys.modules[module_name] = module
                spec.loader.exec_module(module)

                if hasattr(module, "init") and callable(module.init):
                    module.init(ctx)
                check_manifest_schema(manifest)
        except Exception as err:
            errors.append(f"Runtime initialization init(ctx) error: {err}")
        finally:
            ctx.cleanup()
            for name in [n for n in sys.modules if n == module_name or n.startswith(module_name + ".")]:
                sys.modules.pop(name, None)
            for name in [
                n for n in sys.modules
                if (
                    n == mod_pkg_prefix or n.startswith(mod_pkg_prefix + ".")
                    or n == mod_pkg_underscored or n.startswith(mod_pkg_underscored + ".")
                ) and n not in preexisting_mod_pkgs
            ]:
                sys.modules.pop(name, None)
            if prev_root is not None:
                register_mod_root(manifest.id, prev_root)
            else:
                unregister_mod_root(manifest.id)
            set_active_registry(prev_registry)

    # 5. Execute test suite if tests/ directory exists
    tests_dir = target_dir / "tests"
    pytest_output = ""
    has_tests = tests_dir.is_dir() and any(
        f.is_file() and f.suffix == ".py" and (f.name.startswith("test_") or f.name.endswith("_test.py"))
        for f in tests_dir.rglob("*.py")
    )

    if has_tests:
        project_root = Path(__file__).resolve().parent.parent.parent
        env = dict(os.environ)
        # Ensure AxiomAI project root is on PYTHONPATH
        current_pythonpath = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = (
            f"{project_root}{os.pathsep}{current_pythonpath}"
            if current_pythonpath
            else str(project_root)
        )

        # Isolate user config/data if the caller did not already inject temp dirs.
        with tempfile.TemporaryDirectory(prefix="axiom_mod_test_") as iso_dir:
            env.setdefault("AXIOM_CONFIG_DIR", str(Path(iso_dir) / "config"))
            env.setdefault("AXIOM_DATA_DIR", str(Path(iso_dir) / "data"))

            cmd = [
                sys.executable,
                "-m",
                "pytest",
                str(tests_dir),
                "-q",
                "--no-header",
            ]
            try:
                if importlib.util.find_spec("pytest") is None:  # the engine alone: not a fault of the mod
                    raise ModuleNotFoundError("pytest")
                proc = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=60,
                    env=env,
                    cwd=str(project_root),
                )
                pytest_output = proc.stdout + ("\n" + proc.stderr if proc.stderr else "")
                if proc.returncode != 0:
                    errors.append(
                        f"Unit tests in '{tests_dir.name}' failed with return code {proc.returncode}."
                    )
            except ModuleNotFoundError:
                pytest_output = f"The tests of '{tests_dir.name}' were NOT run: pytest is not installed (pip install pytest)."
                logger.warning(pytest_output)
            except subprocess.TimeoutExpired:
                errors.append("Unit tests timed out after 60 seconds.")
            except Exception as err:
                errors.append(f"Failed to execute pytest on '{tests_dir}': {err}")

    passed = len(errors) == 0
    return ModTestResult(
        passed=passed,
        manifest=manifest,
        errors=errors,
        pytest_output=pytest_output,
    )


test_mod.__test__ = False  # Prevent pytest from treating this engine function as a test

