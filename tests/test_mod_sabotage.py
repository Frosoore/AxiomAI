"""A broken mod is turned off and named: it never stops the application nor the other mods."""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from axiom.config import AppConfig
from axiom.kernel.context import ModContext
from axiom.kernel.kv_store import ModStore
from axiom.kernel.loader import bootstrap_all_mods, take_stopped_mods
from axiom.kernel.manifest import parse_manifest_file
from axiom.kernel.registry import KernelRegistry, set_active_registry
from axiom.turn_batch import TurnWriteBatch


def _exit(*_args, **_kw):
    sys.exit()


@pytest.fixture
def registry():
    reg = KernelRegistry()
    set_active_registry(reg)
    yield reg
    set_active_registry(None)


def _turn(tmp_path):
    return SimpleNamespace(db_path=str(tmp_path / "s.db"), save_id="s", step_id=1, turn_id=1,
                           write_batch=TurnWriteBatch())


def _mod(root, mod_id, code, bom=""):
    folder = root / mod_id
    folder.mkdir(parents=True)
    (folder / "mod.toml").write_text(
        f'{bom}[mod]\nid = "{mod_id}"\nversion = "1.0.0"\naxiom_api = 1\nname = "N {mod_id}"\n'
        "enabled_by_default = true\n", encoding="utf-8")
    (folder / "main.py").write_text(code, encoding="utf-8")
    return folder


def test_sys_exit_in_a_hook_a_slot_or_a_cleanup_turns_off_its_mod_only(registry):
    for mod_id in ("t.hook", "t.slot"):
        ctx = ModContext(mod_id, registry)
        ctx.on_cleanup(_exit)
    registry.add_hook("h", "t.hook", _exit)
    registry.add_hook("h", "t.good", lambda: "ok")
    registry.add_to_slot("s", "t.slot", _exit)
    assert registry.invoke_hook("h") == ["ok"]
    assert registry.apply_slot_chain("s", "text") == "text"
    assert set(registry.get_faulted_mods()) == {"t.hook", "t.slot"}


def test_a_stopped_mod_is_told_once(registry):
    registry.add_hook("h", "t.bad", _exit)
    registry.invoke_hook("h")
    assert take_stopped_mods() == ["t.bad"]
    assert take_stopped_mods() == []


def test_what_a_failing_hook_staged_is_undone_when_the_batch_can(registry):
    class Batch(list):
        def savepoint(self):
            return list(self)

        def rollback_to(self, saved):
            self[:] = saved

    def half(ctx):
        ctx.write_batch.append("half")
        raise ValueError

    ctx = SimpleNamespace(write_batch=Batch(["before"]))
    registry.add_hook("h", "t.bad", half)
    registry.invoke_hook("h", ctx)
    assert ctx.write_batch == ["before"]


@pytest.mark.parametrize("key, value", [(None, 1), ("", 1), (3, 1), ("k", "\ud83d")])
def test_the_store_refuses_at_once_what_the_file_would_refuse(tmp_path, key, value):
    turn = _turn(tmp_path)
    with pytest.raises((TypeError, ValueError)):
        ModStore("t.m").set(turn, key, value)
    assert turn.write_batch.kv_writes == []


def test_a_mod_turned_off_no_longer_writes(registry, tmp_path):
    ctx = ModContext("t.job", registry)
    ctx.cleanup()
    with pytest.raises(RuntimeError, match="turned off"):
        ctx.store.set(_turn(tmp_path), "k", 1)
    with pytest.raises(RuntimeError, match="turned off"):
        ctx.journal.emit(_turn(tmp_path), "note", {})


def test_loading_survives_a_cancelled_init_and_close_names(tmp_path, monkeypatch):
    monkeypatch.setenv("AXIOM_OFFICIAL_MODS_DIR", str(tmp_path))
    _mod(tmp_path, "t.cancel", "import asyncio\ndef init(ctx):\n    raise asyncio.CancelledError()\n")
    for mod_id in ("t.a-b", "t.a_b"):
        folder = _mod(tmp_path, mod_id, "from . import who\ndef init(ctx):\n    ctx.register_service(ctx.mod_id, who.NAME)\n")
        (folder / "who.py").write_text(f"NAME = {mod_id!r}\n")
    registry = KernelRegistry()
    state = bootstrap_all_mods(registry, AppConfig()).load_state
    assert not state.is_active("t.cancel")
    assert [registry.get_service(m) for m in ("t.a-b", "t.a_b")] == ["t.a-b", "t.a_b"]


def test_a_manifest_saved_by_the_windows_notepad_is_read(tmp_path):
    folder = _mod(tmp_path, "t.bom", "", bom="\ufeff")
    assert parse_manifest_file(folder / "mod.toml").id == "t.bom"


@pytest.mark.parametrize("bad", [
    {"id": "x", "fields": 5},
    {"id": "x", "fields": [{"key": "k", "default": object()}]},
    {"id": "x", "fields": [{"key": "k", "default": float("nan")}]},
])
def test_a_broken_settings_tab_or_panel_hides_only_itself(registry, bad):
    from axiom.kernel.loader import get_official_mods_dir, load_mod_from_dir

    load_mod_from_dir(get_official_mods_dir() / "axiom.ui.web", registry)
    web = registry.get_service("web_ui")
    registry.add_to_slot("axiom.ui.web:settings_tab", "t.bad", bad)
    registry.add_to_slot("axiom.ui.web:settings_tab", "t.good", {"id": "g", "fields": [{"key": "k", "default": 1}]})
    registry.add_to_slot("axiom.ui.web:side_panel", "t.exit", {"id": "e", "render": _exit})
    registry.add_to_slot("axiom.ui.web:side_panel", "t.good", {"id": "p", "text": "hello"})
    assert [t["id"] for t in web.get_settings_tabs()] == ["g"]
    assert [p["id"] for p in web.render_side_panels(None)] == ["p"]
    assert {"t.bad", "t.exit"} <= set(registry.get_faulted_mods())


def _post(handler_cls, path, payload):
    """The answer of the site to a POST, without a socket."""
    handler = handler_cls.__new__(handler_cls)
    answer = {}
    handler.send_json = lambda data, status=200: answer.update(data, code=status)
    handler.send_error_json = lambda code, message: answer.update(code=code, error=message)
    handler.handle_api_post(path, payload)
    return answer


def test_the_site_turns_off_a_mod_that_holds_the_turn(monkeypatch):
    from mods.axiom.ui.web import server

    monkeypatch.setattr(server, "TURN_BUSY", True)
    saved = []
    monkeypatch.setattr(server, "save_config", saved.append)
    off = _post(server.AxiomWebHandler, "/api/mods/toggle", {"mod_id": "axiom.time", "enabled": False})
    assert (off["code"], off["hot_result"]) == (200, "next_launch")
    assert saved[0].mod_settings["axiom.time"]["enabled"] is False
    assert _post(server.AxiomWebHandler, "/api/mods/toggle", {"mod_id": "axiom.time", "enabled": True})["code"] == 409


def test_the_site_names_the_stopped_mod_with_the_turn(registry, monkeypatch):
    import io

    from mods.axiom.ui.web import server

    registry.add_hook("h", "t.bad", _exit)
    monkeypatch.setattr(server, "execute_session_turn", lambda **_kw: (registry.invoke_hook("h") and None, 500, "no"))
    handler = server.AxiomWebHandler.__new__(server.AxiomWebHandler)
    handler.wfile = io.BytesIO()
    for name in ("send_response", "send_cors_headers", "send_header", "end_headers"):
        setattr(handler, name, lambda *_a: None)
    handler._stream_session_turn(player_input="x", intents=None)
    assert b'event: mods_stopped\ndata: {"names": ["t.bad"]}' in handler.wfile.getvalue()


def test_the_desktop_names_the_stopped_mod(registry, monkeypatch):
    from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

    from mods.axiom.ui.qt.ui.tabletop_view import TabletopView

    _app = QApplication.instance() or QApplication([])
    shown = []
    monkeypatch.setattr(QMessageBox, "open", lambda box: shown.append(box.text()))
    view = QWidget()
    registry.add_hook("h", "t.bad", _exit)
    registry.invoke_hook("h")
    TabletopView._tell_stopped_mods(view)
    TabletopView._tell_stopped_mods(view)
    assert len(shown) == 1 and "t.bad" in shown[0]
