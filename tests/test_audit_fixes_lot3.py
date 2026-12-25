"""Regression tests for Lot 3 audit fixes (Security, Runtime UI, Web 422, CI, Docs).

Can be run with pytest OR standalone via `.venv/bin/python tests/test_audit_fixes_lot3.py`
(always use isolated AXIOM_CONFIG_DIR / AXIOM_DATA_DIR / HOME and QT_QPA_PLATFORM=offscreen).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
import zipfile

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _make_zip(zip_path: Path, files: dict[str, str]) -> Path:
    with zipfile.ZipFile(zip_path, "w") as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return zip_path


def _minimal_manifest(mod_id: str = "demo.safe", version: str = "1.0.0") -> str:
    return (
        "[mod]\n"
        f'id = "{mod_id}"\n'
        f'version = "{version}"\n'
        "axiom_api = 1\n"
        f'name = "{mod_id}"\n'
    )


def test_store_rejects_zip_slip_and_preserves_existing_dir():
    """Zip Slip archive is refused before touching an already-installed mod folder."""
    from axiom.kernel.store import StoreError, calculate_sha256, install_mod_from_store

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        evil_zip = _make_zip(
            tmp_path / "evil.axmod",
            {
                "mod.toml": _minimal_manifest("demo.victim", "1.0.0"),
                "../../escaped.txt": "pwned",
            },
        )
        index_file = tmp_path / "index.json"
        index_file.write_text(
            json.dumps({
                "mods": [
                    {
                        "id": "demo.victim",
                        "version": "1.0.0",
                        "axiom_api": 1,
                        "name": "Victim",
                        "description": "",
                        "author": "test",
                        "download_url": str(evil_zip),
                        "sha256": calculate_sha256(evil_zip),
                    }
                ]
            }),
            encoding="utf-8",
        )
        dest_root = tmp_path / "mods_dest"
        existing = dest_root / "demo.victim"
        existing.mkdir(parents=True)
        marker = existing / "original.txt"
        marker.write_text("keep-me", encoding="utf-8")

        raised = False
        try:
            install_mod_from_store(
                "demo.victim",
                dest_dir=dest_root,
                repo_url=str(index_file),
                enable=False,
            )
        except StoreError as err:
            raised = "traversal" in str(err).lower() or "unsafe" in str(err).lower() or "escapes" in str(err).lower()

        assert raised, "Expected StoreError on Zip Slip archive"
        assert marker.read_text(encoding="utf-8") == "keep-me", "Existing mod dir must not be deleted on failed install"
        assert not (tmp_path / "escaped.txt").exists(), "Traversal file must not be created"


def test_store_picks_highest_semver_and_supports_wrapped_archive():
    """Store picks highest SemVer (1.10.0 > 1.2.0) even if 1.2.0 is listed first, and unpacks wrapped dirs."""
    from axiom.kernel.store import calculate_sha256, install_mod_from_store

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        zip_old = _make_zip(
            tmp_path / "demo-1.2.0.axmod",
            {
                "mod.toml": _minimal_manifest("demo.ver", "1.2.0"),
                "main.py": "VERSION = '1.2.0'\n",
            },
        )
        zip_new = _make_zip(
            tmp_path / "demo-1.10.0.axmod",
            {
                "demo_wrapped/mod.toml": _minimal_manifest("demo.ver", "1.10.0"),
                "demo_wrapped/main.py": "VERSION = '1.10.0'\n",
            },
        )
        index_file = tmp_path / "index.json"
        index_file.write_text(
            json.dumps({
                "mods": [
                    {
                        "id": "demo.ver",
                        "version": "1.2.0",
                        "axiom_api": 1,
                        "name": "Demo",
                        "description": "",
                        "author": "test",
                        "download_url": str(zip_old),
                        "sha256": calculate_sha256(zip_old),
                    },
                    {
                        "id": "demo.ver",
                        "version": "1.10.0",
                        "axiom_api": 1,
                        "name": "Demo",
                        "description": "",
                        "author": "test",
                        "download_url": str(zip_new),
                        "sha256": calculate_sha256(zip_new),
                    },
                ]
            }),
            encoding="utf-8",
        )
        dest_root = tmp_path / "mods_dest"
        installed = install_mod_from_store(
            "demo.ver",
            dest_dir=dest_root,
            repo_url=str(index_file),
            enable=False,
        )
        assert (installed / "mod.toml").is_file(), "Wrapped archive should install mod.toml at target root"
        assert "1.10.0" in (installed / "main.py").read_text(encoding="utf-8")


def test_tester_rejects_zip_slip_and_restores_active_registry():
    """test_mod refuses Zip Slip archives and restores _ACTIVE_REGISTRY after running init()."""
    from axiom.kernel.registry import KernelRegistry, get_active_registry, set_active_registry
    from axiom.kernel.tester import test_mod

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        evil_zip = _make_zip(
            tmp_path / "evil_test.axmod",
            {
                "mod.toml": _minimal_manifest("demo.evil", "1.0.0"),
                "../escape.py": "print('bad')\n",
            },
        )
        res_evil = test_mod(evil_zip)
        assert not res_evil.passed, "Zip Slip archive must fail test_mod"
        assert any("traversal" in e.lower() or "unsafe" in e.lower() for e in res_evil.errors)

        # Mod that clobbers the active registry during init()
        clobber_dir = tmp_path / "demo.clobber"
        clobber_dir.mkdir()
        (clobber_dir / "mod.toml").write_text(_minimal_manifest("demo.clobber", "1.0.0"), encoding="utf-8")
        (clobber_dir / "main.py").write_text(
            "from axiom.kernel.registry import KernelRegistry, set_active_registry\n"
            "def init(ctx):\n"
            "    set_active_registry(KernelRegistry())\n",
            encoding="utf-8",
        )

        sentinel_reg = KernelRegistry()
        prev = get_active_registry()
        set_active_registry(sentinel_reg)
        try:
            res_ok = test_mod(clobber_dir)
            assert res_ok.passed, f"Expected clean pass, got: {res_ok.errors}"
            assert get_active_registry() is sentinel_reg, "_ACTIVE_REGISTRY must be restored after test_mod"
        finally:
            set_active_registry(prev)


def test_is_mod_usable_runtime_and_safe_mode():
    """is_mod_usable honors --safe-mode, FAILED/FAULTED/REJECTED runtime states, and live config overrides."""
    from axiom.config import AppConfig
    from axiom.kernel.loader import (
        ModLoadState,
        ModStatus,
        ModpackPlan,
        STATE_ACTIVE,
        STATE_FAILED,
        STATE_FAULTED,
        STATE_REJECTED,
        is_mod_usable,
        set_safe_mode,
    )
    from axiom.kernel.registry import KernelRegistry

    reg = KernelRegistry()
    state = ModLoadState(reg, ModpackPlan())
    state.statuses["mod.ok"] = ModStatus("mod.ok", STATE_ACTIVE)
    state.statuses["mod.failed"] = ModStatus("mod.failed", STATE_FAILED, reason="boom")
    state.statuses["mod.faulted"] = ModStatus("mod.faulted", STATE_FAULTED, reason="crash")
    state.statuses["mod.rejected"] = ModStatus("mod.rejected", STATE_REJECTED, reason="conflict")
    reg.load_state = state

    cfg = AppConfig()
    assert is_mod_usable("mod.ok", cfg, registry=reg) is True
    assert is_mod_usable("mod.failed", cfg, registry=reg) is False
    assert is_mod_usable("mod.faulted", cfg, registry=reg) is False
    assert is_mod_usable("mod.rejected", cfg, registry=reg) is False

    # Live config override disables an otherwise active mod (SettingsDialog compatibility)
    cfg.mod_settings["mod.ok"] = {"enabled": False}
    assert is_mod_usable("mod.ok", cfg, registry=reg) is False
    cfg.mod_settings["mod.ok"] = {"enabled": True}
    assert is_mod_usable("mod.ok", cfg, registry=reg) is True

    # Safe mode only exposes mods actually active in load state
    set_safe_mode(True)
    try:
        assert is_mod_usable("mod.ok", cfg, registry=reg) is True
        assert is_mod_usable("mod.other", cfg, registry=reg) is False
    finally:
        set_safe_mode(False)


def test_mods_dialog_promoted_mod_consistency():
    """ModsDialog shows promoted axiom.minimal_chat consistently as enabled (✔ / Disable button)."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from axiom.config import AppConfig
    from axiom.kernel.loader import (
        ModLoadState,
        ModStatus,
        ModpackPlan,
        STATE_ACTIVE,
        STATE_NEXT_LAUNCH,
        reset_kernel_registry,
    )
    from axiom.kernel.registry import KernelRegistry, get_active_registry, set_active_registry
    from axiom.kernel.manifest import parse_manifest_file

    app = QApplication.instance() or QApplication([])
    assert app is not None

    from mods.axiom.ui.qt.ui.mods_dialog import ModsDialog

    minimal_manifest = parse_manifest_file(REPO_ROOT / "mods" / "axiom.minimal_chat" / "mod.toml")
    reg = KernelRegistry()
    state = ModLoadState(reg, ModpackPlan())
    # Promoted at runtime even though enabled_by_default = false
    state.statuses["axiom.minimal_chat"] = ModStatus(
        "axiom.minimal_chat", STATE_ACTIVE, manifest=minimal_manifest
    )
    state.statuses["axiom.world"] = ModStatus("axiom.world", STATE_NEXT_LAUNCH, reason="restart")
    reg.load_state = state

    prev_reg = get_active_registry()
    reset_kernel_registry()
    set_active_registry(reg)
    try:
        dlg = ModsDialog()
        dlg._cfg = AppConfig()
        dlg._render_mod_details(minimal_manifest, REPO_ROOT / "mods" / "axiom.minimal_chat")
        # Badge is active AND toggle button must offer Disable (not Enable!)
        assert "●" in dlg._badge_status.text()
        assert dlg._toggle_btn.text() != ""
        from core.localization import tr
        assert dlg._toggle_btn.text() == tr("mods_btn_disable"), (
            f"Expected Disable button for promoted mod, got {dlg._toggle_btn.text()!r}"
        )
        # Status for STATE_NEXT_LAUNCH must be next_launch_off
        st, _ = dlg._status_for("axiom.world", enabled=False, active=False)
        assert st == "next_launch_off"
        dlg.close()
    finally:
        set_active_registry(prev_reg)


def test_web_apply_returns_422_on_mod_tests_failed(tmp_path):
    """mods.axiom.ui.web.server.py /api/mods/apply returns real HTTP 422 over ThreadingHTTPServer when mod tests fail."""
    import json
    import socket
    import threading
    import time
    import urllib.error
    import urllib.request
    import axiom.paths
    from mods.axiom.ui.web import server as main_web
    from mods.axiom.mod_creator.creator import get_default_staged_mods_dir

    axiom.paths.configure(config_dir=tmp_path / "cfg", data_dir=tmp_path / "data")
    try:
        staged = get_default_staged_mods_dir() / "community.fail422"
        staged.mkdir(parents=True, exist_ok=True)
        (staged / "mod.toml").write_text(
            '[mod]\nid = "community.fail422"\nname = "Fail422"\nversion = "1.0.0"\n'
            'axiom_api = 1\nentry = "main.py"\nauthor = "Test"\n',
            encoding="utf-8",
        )
        # Broken init() causes run_mod_tests -> ModTestsFailedError -> HTTP 422
        (staged / "main.py").write_text(
            "def init(ctx):\n    raise RuntimeError('intentional failure for 422 test')\n",
            encoding="utf-8",
        )

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]

        server = main_web.ThreadingHTTPServer(("127.0.0.1", port), main_web.AxiomWebHandler)
        th = threading.Thread(target=server.serve_forever, daemon=True)
        th.start()
        time.sleep(0.05)
        try:
            url = f"http://127.0.0.1:{port}/api/mods/apply"
            body = json.dumps({"staged_dir": str(staged)}).encode("utf-8")
            req = urllib.request.Request(
                url,
                data=body,
                method="POST",
                headers={
                    "Content-Type": "application/json",
                    "Origin": f"http://127.0.0.1:{port}",
                },
            )
            status = None
            resp_body = ""
            try:
                with urllib.request.urlopen(req, timeout=15) as resp:
                    status = resp.status
                    resp_body = resp.read().decode("utf-8")
            except urllib.error.HTTPError as err:
                status = err.code
                resp_body = err.read().decode("utf-8", errors="replace")
            assert status == 422, f"Expected real HTTP 422, got {status}: {resp_body}"
        finally:
            server.shutdown()
            server.server_close()
            th.join(timeout=3)
    finally:
        axiom.paths.reset()


def test_ci_isolates_ui_mods_and_cli():
    """Both GitHub Actions workflow and test.sh isolate tests/test_ui_mods_and_cli.py (TICKET-067)."""
    yml = (REPO_ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
    sh = (REPO_ROOT / "test.sh").read_text(encoding="utf-8")
    assert "tests/test_ui_mods_and_cli.py" in yml
    assert "tests/test_ui_mods_and_cli.py" in sh


def test_docs_clean_and_accurate():
    """Maintenance docs have no leaked personal paths; README has accurate CLI & mod references."""
    etat = (REPO_ROOT / "maintenance" / "Mods" / "ETAT_REEL.md").read_text(encoding="utf-8")
    todo = (REPO_ROOT / "maintenance" / "Mods" / "TODO.md").read_text(encoding="utf-8")
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    guide = (REPO_ROOT / "docs" / "guides" / "mods.md").read_text(encoding="utf-8")
    arch = (REPO_ROOT / "ARCHITECTURE.md").read_text(encoding="utf-8")

    assert "/home/frosoore/Projets" not in etat
    assert "/home/frosoore/Projets" not in todo
    assert "StarterWorld.axiom" not in readme
    assert "hero_name=" not in readme
    assert "axiom --safe-mode play" in readme
    assert "universes/Myria/" in readme
    assert "axiom.minimal_chat" in guide
    assert "axiom.help_system" in guide
    assert "axiom.sillytavern" in guide
    assert "mods/axiom.ui.qt/ui/" in arch
    assert "storage_registry.py" in arch
    assert "kernel/" in arch


def test_settings_dialog_respects_is_mod_usable_and_config_toggle():
    """SettingsDialog dynamically mounts/unmounts tabs on config toggle AND hides failed mods."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from axiom.config import AppConfig
    from axiom.kernel.loader import (
        ModLoadState,
        ModStatus,
        ModpackPlan,
        STATE_ACTIVE,
        STATE_FAILED,
        reset_kernel_registry,
    )
    from axiom.kernel.registry import KernelRegistry, get_active_registry, set_active_registry

    app = QApplication.instance() or QApplication([])
    assert app is not None

    from mods.axiom.ui.qt.ui.settings_dialog import SettingsDialog

    reg = KernelRegistry()
    state = ModLoadState(reg, ModpackPlan())
    state.statuses["axiom.illustrations"] = ModStatus("axiom.illustrations", STATE_ACTIVE)
    state.statuses["axiom.living_memory"] = ModStatus("axiom.living_memory", STATE_FAILED, reason="broken")
    from mods.axiom.illustrations.ui.image_settings_tab import ImageSettingsTab
    from mods.axiom.living_memory.ui.memory_settings_tab import MemorySettingsTab
    reg.add_to_slot("axiom.ui.qt:settings_tab", "axiom.illustrations", ImageSettingsTab)
    reg.add_to_slot("axiom.ui.qt:settings_tab", "axiom.living_memory", MemorySettingsTab)
    reg.load_state = state

    prev_reg = get_active_registry()
    reset_kernel_registry()
    set_active_registry(reg)
    try:
        cfg = AppConfig()
        dlg = SettingsDialog(cfg)
        # Active mod tab is mounted, failed mod tab is NOT mounted
        assert dlg.mod_tab("illustrations") is not None
        assert dlg.mod_tab("living_memory") is None
        # Live config toggle unmounts and re-mounts the active mod tab
        cfg.mod_settings["axiom.illustrations"] = {"enabled": False}
        dlg.update_mod_tabs(cfg)
        assert dlg.mod_tab("illustrations") is None
        cfg.mod_settings["axiom.illustrations"] = {"enabled": True}
        dlg.update_mod_tabs(cfg)
        assert dlg.mod_tab("illustrations") is not None
        dlg.close()
    finally:
        set_active_registry(prev_reg)


if __name__ == "__main__":
    tests = [
        test_store_rejects_zip_slip_and_preserves_existing_dir,
        test_store_picks_highest_semver_and_supports_wrapped_archive,
        test_tester_rejects_zip_slip_and_restores_active_registry,
        test_is_mod_usable_runtime_and_safe_mode,
        test_mods_dialog_promoted_mod_consistency,
        test_settings_dialog_respects_is_mod_usable_and_config_toggle,
        test_web_apply_returns_422_on_mod_tests_failed,
        test_ci_isolates_ui_mods_and_cli,
        test_docs_clean_and_accurate,
    ]
    import inspect

    passed = 0
    for fn in tests:
        try:
            sig = inspect.signature(fn)
            if "tmp_path" in sig.parameters:
                with tempfile.TemporaryDirectory() as td:
                    fn(Path(td))
            else:
                fn()
            print(f"PASS: {fn.__name__}")
            passed += 1
        except Exception as exc:
            print(f"FAIL: {fn.__name__}: {exc}")
            import traceback
            traceback.print_exc()
    print(f"\nSummary: {passed}/{len(tests)} passed")
    sys.exit(0 if passed == len(tests) else 1)
