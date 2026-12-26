"""Regression & integration tests for Qt ModsDialog priority/conflicts, Web Mod Manager,
and Web mode fixes (`main_web.py`, `web/`, `mods/axiom.ui.web`).

Pytest-compatible AND standalone runnable via `.venv/bin/python tests/test_web_and_mods_ui.py`
(with isolated HOME / AXIOM_CONFIG_DIR / AXIOM_DATA_DIR / QT_QPA_PLATFORM=offscreen).
"""

from __future__ import annotations

from collections import Counter
import json
import os
from pathlib import Path
import re
import socket
import sys
import tempfile
import threading
import time
import tomllib
import urllib.error
import urllib.request

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _free_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def _http_json(url: str, payload: dict | None = None) -> tuple[int, dict | list]:
    if payload is None:
        req = urllib.request.Request(url)
    else:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
    try:
        with urllib.request.urlopen(req) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        body = err.read().decode("utf-8", errors="replace")
        try:
            data = json.loads(body)
        except Exception:
            data = {"raw": body}
        return err.code, data


def test_all_10_locales_parse_and_cover_web_html_keys():
    """All 10 TOML locales parse cleanly and cover every data-tr key in web/index.html."""
    html = (REPO_ROOT / "mods" / "axiom.ui.web" / "static" / "index.html").read_text(encoding="utf-8")
    tr_keys = sorted(set(re.findall(r'data-tr(?:-placeholder)?="([^"]+)"', html)))
    required_new = [
        "mods_priority_label",
        "mods_priority_up",
        "mods_priority_down",
        "mods_priority_reset",
        "mods_conflicts_title",
        "mods_conflicts_winner",
        "mods_safe_mode_banner",
        "close",
        "setup_title",
        "start_adventure",
        "illustrate_scene",
    ]

    locales = sorted((REPO_ROOT / "core" / "locales").glob("*.toml"))
    assert len(locales) == 10, f"Expected 10 locale files, found {len(locales)}"
    for loc_file in locales:
        data = tomllib.loads(loc_file.read_text(encoding="utf-8"))
        for k in required_new:
            assert k in data, f"{loc_file.name} missing key {k!r}"
        if loc_file.name == "en.toml":
            help_mod = json.loads((REPO_ROOT / "mods/axiom.help_system/locales/en.json").read_text(encoding="utf-8"))
            missing_html = [k for k in tr_keys if k not in data and k not in help_mod]
            assert not missing_html, f"web/index.html data-tr keys missing from en.toml: {missing_html}"


def test_web_static_html_js_css_integrity():
    """Verify zero duplicate HTML IDs, zero missing static DOM IDs, zero known P0 JS/CSS bugs."""
    html = (REPO_ROOT / "mods" / "axiom.ui.web" / "static" / "index.html").read_text(encoding="utf-8")
    js = (REPO_ROOT / "mods" / "axiom.ui.web" / "static" / "app.js").read_text(encoding="utf-8")
    css = (REPO_ROOT / "mods" / "axiom.ui.web" / "static" / "style.css").read_text(encoding="utf-8")

    # No duplicate HTML IDs
    html_ids = re.findall(r'\bid="([^"]+)"', html)
    dups = {k: v for k, v in Counter(html_ids).items() if v > 1}
    assert not dups, f"Duplicate HTML IDs: {dups}"

    # No missing static DOM IDs in JS
    js_created = set(re.findall(r'\bid=["\']([^"\'$]+)["\']', js)) | set(
        re.findall(r'\.id\s*=\s*["\']([^"\'$]+)["\']', js)
    )
    js_refs = sorted(set(re.findall(r"getElementById\(['\"]([^'\"]+)['\"]\)", js)))
    missing = [i for i in js_refs if i not in set(html_ids) and i not in js_created]
    assert not missing, f"Missing DOM IDs referenced in web/app.js: {missing}"

    # No data-tr on void <input ...> tags (excluding data-tr-placeholder)
    bad_inputs = re.findall(r'<input\b[^>]*\bdata-tr="', html)
    assert not bad_inputs, f"Found data-tr on void <input>: {bad_inputs}"

    # Fixed P0 JS/CSS bugs must not regress
    assert "chat-send-btn').onclick = submitTurn;" not in js
    assert "closeModal('modal-tour')" not in js
    assert ".screen-view:not(.hidden)" not in js
    assert "var(--subtext0)" not in css
    assert 'id="modal-mods"' in html
    assert 'id="btn-menu-mods"' in html
    assert 'id="btn-illustrate-scene"' in html


def test_qt_mods_dialog_priority_order_and_exclusive_conflicts():
    """ModsDialog reorders mods via ▲/▼/Reset and displays exclusive slot conflicts dynamically."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from axiom.config import load_config
    from axiom.kernel.loader import get_user_mod_order, reset_kernel_registry
    from axiom.kernel.manifest import ModContributes, ModManifest, ModOrdering

    app = QApplication.instance() or QApplication([])
    assert app is not None

    from mods.axiom.ui.qt.ui.mods_dialog import ModsDialog

    reset_kernel_registry()
    dlg = ModsDialog()
    # Inject two synthetic mods competing on the same exclusive slot
    m_alpha = ModManifest(
        id="demo.alpha",
        name="Alpha Driver",
        version="1.0.0",
        axiom_api=1,
        provides_slots={"demo.alpha:driver": "exclusive"},
        contributes=ModContributes(slots=["demo.alpha:driver"]),
    )
    m_beta = ModManifest(
        id="demo.beta",
        name="Beta Driver",
        version="1.0.0",
        axiom_api=1,
        contributes=ModContributes(slots=["demo.alpha:driver"]),
        ordering=ModOrdering(),
    )
    dlg._installed_mods = [(m_alpha, REPO_ROOT / "mods"), (m_beta, REPO_ROOT / "mods")]
    dlg._apply_filter()

    # Conflict banner must be shown with demo.alpha winning initially (alphabetical)
    assert not dlg._conflicts_banner.isHidden(), "Expected conflicts banner to be visible"
    assert "demo.alpha" in dlg._conflicts_banner.text()
    assert "demo.beta" in dlg._conflicts_banner.text()

    # Select demo.beta (row 1) and move it UP -> demo.beta becomes priority #1 and wins the slot!
    dlg._mod_list.setCurrentRow(1)
    dlg._move_selected_mod(-1)

    saved_order = get_user_mod_order(load_config())
    assert saved_order == ["demo.beta", "demo.alpha"], f"Unexpected saved order: {saved_order}"
    assert dlg._exclusive_conflicts[0][1][0] == "demo.beta", "Moving demo.beta up must make it the winner"

    # Reset order clears mod_order
    dlg._reset_mod_order()
    assert get_user_mod_order(load_config()) == []
    assert dlg._exclusive_conflicts[0][1][0] == "demo.alpha"
    dlg.close()


def test_web_ui_mod_robustness():
    """mods/axiom.ui.web/main.py isolates malformed slot 'order' and handles blank numeric settings."""
    from axiom.config import AppConfig
    from axiom.kernel.context import ModContext
    from axiom.kernel.manifest import ModManifest
    from axiom.kernel.registry import KernelRegistry
    import importlib.util

    spec = importlib.util.spec_from_file_location("test_web_mod", REPO_ROOT / "mods" / "axiom.ui.web" / "main.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    reg = KernelRegistry()
    m_web = ModManifest(id="axiom.ui.web", name="Web UI", version="1.0.0", axiom_api=1)
    ctx_web = ModContext(m_web, reg)
    svc = mod.WebUIService(ctx_web)

    reg.add_to_slot("axiom.ui.web:side_panel", "bad.mod", {"id": "bad", "title": "Bad", "order": "not_an_int"})
    reg.add_to_slot("axiom.ui.web:side_panel", "good.mod", {"id": "good", "title": "Good", "order": 1, "text": "ok"})
    panels = svc.render_side_panels(None)
    assert len(panels) == 1 and panels[0]["id"] == "good", f"Bad order should not break good panel: {panels}"

    reg.add_to_slot("axiom.ui.web:settings_tab", "good.mod", {
        "id": "tab1",
        "title": "Tab 1",
        "fields": [{"key": "limit", "label": "Limit", "type": "number", "default": 5}],
    })
    cfg = AppConfig()
    svc.save_settings("tab1", {"limit": ""}, cfg)
    assert cfg.mod_settings["good.mod"]["limit"] is None
    svc.save_settings("tab1", {"limit": "42"}, cfg)
    assert cfg.mod_settings["good.mod"]["limit"] == 42


def test_web_server_end_to_end_mods_and_fixes():
    """Spin up main_web ThreadingHTTPServer and verify Mods API, Settings, Universes, Creator, Edit, Illustrate."""
    from mods.axiom.ui.web import server as main_web
    from axiom.db_helpers import provision_blank_universe
    from axiom.kernel.loader import get_kernel_registry, reset_kernel_registry
    from axiom.schema import create_universe_db, get_connection

    reset_kernel_registry()
    get_kernel_registry()

    port = _free_port()
    server = main_web.ThreadingHTTPServer(("127.0.0.1", port), main_web.AxiomWebHandler)
    th = threading.Thread(target=server.serve_forever, daemon=True)
    th.start()
    base = f"http://127.0.0.1:{port}"
    time.sleep(0.15)

    try:
        # 1. GET /api/mods returns enriched list
        code, mods_list = _http_json(f"{base}/api/mods")
        assert code == 200 and isinstance(mods_list, list) and len(mods_list) >= 10
        sample = mods_list[0]
        for key in ("id", "version", "enabled", "usable", "active", "status", "priority", "conflicts", "category"):
            assert key in sample, f"Missing key {key!r} in /api/mods item"

        # 2. GET /api/mods/overview & POST /api/mods/order
        code, ov = _http_json(f"{base}/api/mods/overview")
        assert code == 200 and "mods" in ov and "exclusive_conflicts" in ov and "safe_mode" in ov

        new_order = [m["id"] for m in reversed(ov["mods"][:3])]
        code, ov2 = _http_json(f"{base}/api/mods/order", {"order": new_order})
        assert code == 200 and ov2["user_order"] == new_order
        assert [m["id"] for m in ov2["mods"][:3]] == new_order

        # Reset order
        code, ov3 = _http_json(f"{base}/api/mods/order", {"order": []})
        assert code == 200 and ov3["user_order"] == []

        # 3. GET /api/mods/patches
        code, patches_resp = _http_json(f"{base}/api/mods/patches")
        assert code == 200 and isinstance(patches_resp.get("patches"), list)

        # 4. POST /api/mods/toggle returns dependents & hot_result
        code, tog = _http_json(f"{base}/api/mods/toggle", {"mod_id": "community.survival", "enabled": True})
        assert code == 200 and tog["enabled"] is True and "dependents" in tog
        code, tog2 = _http_json(f"{base}/api/mods/toggle", {"mod_id": "community.survival", "enabled": False})
        assert code == 200 and tog2["enabled"] is False

        # 5. POST /api/mods/apply blocks non-staged paths (403) and invalid staged mod (422)
        from mods.axiom.mod_creator.creator import get_default_staged_mods_dir

        code, _ = _http_json(f"{base}/api/mods/apply", {"staged_dir": str(REPO_ROOT)})
        assert code == 403, f"Expected 403 for non-staged dir, got {code}"
        with tempfile.TemporaryDirectory() as tmp_outside:
            (Path(tmp_outside) / "mod.toml").write_text("not valid toml [[[", encoding="utf-8")
            code, _ = _http_json(f"{base}/api/mods/apply", {"staged_dir": tmp_outside})
            assert code == 403, f"Expected 403 for /tmp staged_dir outside staged_mods, got {code}"
        staged_root = get_default_staged_mods_dir()
        staged_root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=str(staged_root)) as bad_stage:
            (Path(bad_stage) / "mod.toml").write_text("not valid toml [[[", encoding="utf-8")
            code, _ = _http_json(f"{base}/api/mods/apply", {"staged_dir": bad_stage})
            assert code == 422, f"Expected 422 for broken staged mod, got {code}"

        # 6. POST /api/settings ignores unknown extra keys instead of 500
        code, cur_cfg = _http_json(f"{base}/api/settings")
        assert code == 200
        cur_cfg["legacy_removed_key_xyz"] = "ignored"
        code, save_res = _http_json(f"{base}/api/settings", cur_cfg)
        assert code == 200 and save_res["status"] == "success"

        # 7. Flat universe + creator save preserves is_active + populate works without TypeError + turn_id on saves
        uni_dir = Path(os.environ["AXIOM_DATA_DIR"]) / "universes"
        uni_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=str(uni_dir)) as uni_tmp:
            db_path = Path(uni_tmp) / "test_world.db"
            create_universe_db(str(db_path))
            provision_blank_universe(str(db_path), "Test World")

            # Creator save with inactive entity
            code, cdata = _http_json(f"{base}/api/creator/data?universe={urllib.parse.quote(str(db_path))}")
            assert code == 200
            cdata["entities"].append({
                "entity_id": "ghost_npc",
                "entity_type": "npc",
                "name": "Ghost",
                "description": "Hidden",
                "is_active": False,
                "stats": {},
            })
            code, cres = _http_json(f"{base}/api/creator/save?universe={urllib.parse.quote(str(db_path))}", cdata)
            assert code == 200 and cres["status"] == "success"
            with get_connection(str(db_path)) as conn:
                row = conn.execute("SELECT is_active FROM Entities WHERE entity_id='ghost_npc';").fetchone()
                assert row is not None and row["is_active"] == 0, "Entities.is_active=0 must be preserved"

            # Populate preview + apply on flat .db (using a monkeypatched stub target)
            from axiom import populate as pop_mod
            orig_meta = pop_mod.POPULATE_TARGETS["meta"]
            called_args = {}

            def _stub_pop(target_db, mode="auto", custom_text=None, llm=None, **_kw):
                called_args["mode"] = mode
                called_args["custom_text"] = custom_text
                return True

            pop_mod.POPULATE_TARGETS["meta"] = _stub_pop
            try:
                code, pop_res = _http_json(
                    f"{base}/api/creator/populate?universe={urllib.parse.quote(str(db_path))}",
                    {"targets": ["meta"], "prompt": "Dark steampunk", "preview": True},
                )
                assert code == 200 and pop_res["status"] == "success", f"Populate failed: {code} {pop_res}"
                assert called_args == {"mode": "custom", "custom_text": "Dark steampunk"}

                code, app_res = _http_json(
                    f"{base}/api/creator/populate/apply?universe={urllib.parse.quote(str(db_path))}",
                    {},
                )
                assert code == 200 and app_res["status"] == "success", f"Populate apply failed: {code} {app_res}"
            finally:
                pop_mod.POPULATE_TARGETS["meta"] = orig_meta

            # Create save, start session, test hero_intent edit + /api/session/illustrate + /assets/
            code, s_create = _http_json(f"{base}/api/saves/create", {
                "universe_path": str(db_path),
                "player_name": "Tester",
                "difficulty": "Normal",
            })
            assert code == 200
            save_id = s_create["save_id"]

            code, sess_snap = _http_json(f"{base}/api/session/start", {
                "universe_path": str(db_path),
                "save_id": save_id,
                "difficulty": "Normal",
            })
            assert code == 200

            # Seed a turn 1 narrative & hero_intent event
            with get_connection(main_web.ACTIVE_SESSION._db_path) as conn:
                conn.execute(
                    "INSERT INTO Event_Log (save_id, turn_id, event_type, target_entity, payload) VALUES (?, 1, 'hero_intent', 'hero', ?);",
                    (save_id, json.dumps({"text": "Old hero action"})),
                )
                conn.execute(
                    "INSERT INTO Event_Log (save_id, turn_id, event_type, target_entity, payload) VALUES (?, 1, 'narrative_text', 'narrator', ?);",
                    (save_id, json.dumps({"active": 0, "variants": ["A glowing tavern in the mist."]})),
                )
                conn.commit()

            # Edit hero_intent should succeed (200, not 400)
            code, edit_res = _http_json(f"{base}/api/session/edit-message", {
                "event_type": "hero_intent",
                "turn_id": 1,
                "new_text": "Updated hero action",
            })
            assert code == 200, f"hero_intent edit failed: {code} {edit_res}"

            # Illustrate with mock backend -> 200 & asset servable via dynamic /assets/
            cur_cfg["image_backend"] = "mock"
            _http_json(f"{base}/api/settings", cur_cfg)
            code, ill_res = _http_json(f"{base}/api/session/illustrate", {})
            assert code == 200 and ill_res.get("url", "").startswith("/assets/"), f"Illustrate failed: {code} {ill_res}"
            with urllib.request.urlopen(f"{base}{ill_res['url']}") as img_resp:
                assert img_resp.status == 200
                assert len(img_resp.read()) > 0
    finally:
        main_web.ACTIVE_SESSION = None
        server.shutdown()
        server.server_close()
        th.join(timeout=3)


if __name__ == "__main__":
    tests = [
        test_all_10_locales_parse_and_cover_web_html_keys,
        test_web_static_html_js_css_integrity,
        test_qt_mods_dialog_priority_order_and_exclusive_conflicts,
        test_web_ui_mod_robustness,
        test_web_server_end_to_end_mods_and_fixes,
    ]
    passed = 0
    for fn in tests:
        try:
            fn()
            print(f"PASS: {fn.__name__}")
            passed += 1
        except Exception as exc:
            print(f"FAIL: {fn.__name__}: {exc}")
            import traceback
            traceback.print_exc()
    print(f"\nSummary: {passed}/{len(tests)} passed")
    sys.exit(0 if passed == len(tests) else 1)
