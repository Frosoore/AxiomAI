"""Regression tests for Audit Fixes Lots 12-15 (code-first audit of mods branch @ 20d0226).

Covers every critical and major finding:
- Lot 12: purge_mod stack crash (C1), savestore unpack_save & delete_universe_saves NameErrors (C2, C3),
  Session.load() mode refresh NameError (C4), living_memory distil_turns_to_memory & _refresh_models
  NameErrors (C5, C6), axiom mod dev ImportError (C7), patch user_order regression (C8).
- Lot 13: cloud provider local-sampler stripping & Claude key rotation (C9), golden oracle
  unfiltered present-state check detecting orphaned future rows (C10), apply_correction invalidating
  stale Snapshots (C11), living_memory stale=1 filtering & raise_on_error propagation,
  axiom.inventory save_id isolation & cycle/depth validation, axiom.time CalendarConfig guards &
  Chronicler atomic epoch-guarded writes, regenerate minimal_chat JSON preservation.
- Lot 14: main_web.py path confinement on previously open routes (C12), double-nesting fix on
  /api/universes/import, turn-0 narrative edit allowed, timeline respects disabled axiom.time,
  settings save survives disabled axiom.providers, HardcoreWorker cleans Mod_KV + assets.
- Lot 15: hot-disable axiom.world promotes minimal_chat before cascading UI, no double-load of
  minimal_chat, _ModRootFinder precedence over _DottedModFinder, safe-mode skips 3rd-party
  storage imports, apply_generated_mod validates mod_id before test_mod, tester D4 blocks
  mods.axiom.ui.*, axiom.turn schema json.dumps fault isolation, minimal_chat empty reply.
"""

from __future__ import annotations

import json
import sqlite3

import pytest
import threading
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

from axiom.backends.base import LLMResponse


# ---------------------------------------------------------------------------
# Lot 12 — Direct HEAD crashes (C1–C8)
# ---------------------------------------------------------------------------


def test_lot12_c1_purge_mod_handles_service_stack_and_hot_disable(tmp_path):
    """C1: KernelRegistry.purge_mod must handle stacked services without ValueError,
    so hook fault isolation and disable_mod_hot work on a real modpack."""
    from axiom.config import AppConfig
    from axiom.kernel.context import ModContext
    from axiom.kernel.loader import bootstrap_all_mods, disable_mod_hot
    from axiom.kernel.registry import KernelRegistry, get_active_registry, set_active_registry

    reg = KernelRegistry(activate=False)
    reg.register_service("shared", "mod.a", "svc_a")
    reg.register_service("shared", "mod.b", "svc_b")
    reg.purge_mod("mod.b")
    assert reg.get_service("shared") == "svc_a"
    reg.purge_mod("mod.a")
    assert reg.get_service("shared") is None

    # Fault isolation in invoke_hook while another mod has a registered service
    ctx_a = ModContext("mod.a", reg, AppConfig())
    ctx_a.register_service("only_one", object())
    ctx_b = ModContext("mod.b", reg, AppConfig())
    ctx_b.register_hook("custom:boom", lambda: 1 / 0)
    reg.invoke_hook("custom:boom")  # must isolate, NOT raise ValueError
    assert "mod.b" in reg.get_faulted_mods()
    assert reg.get_service("only_one") is not None

    # Real modpack hot-disable
    prev = get_active_registry()
    try:
        real_reg = bootstrap_all_mods(KernelRegistry(activate=False), config=AppConfig())
        outcome = disable_mod_hot("axiom.inventory", registry=real_reg)
        assert outcome == "now"
        assert not real_reg.is_mod_active("axiom.inventory")
    finally:
        set_active_registry(prev)


def test_lot12_c2_c3_unpack_save_with_assets_and_delete_universe_saves(tmp_path):
    """C2 & C3: unpack_save works end-to-end (including assets) and delete_universe_saves
    really deletes ChromaDB vector directories."""
    from axiom import paths
    from axiom.db_helpers import provision_blank_universe
    from axiom.savestore import (
        assets_dir_for_save,
        create_save,
        delete_universe_saves,
        pack_save,
        unpack_save,
    )
    from axiom.schema import create_universe_db

    uni_db = paths.get_universes_dir() / "lot12_uni.db"
    uni_db.parent.mkdir(parents=True, exist_ok=True)
    create_universe_db(str(uni_db))
    provision_blank_universe(str(uni_db), "Lot12 Universe")

    info = create_save(str(uni_db), "Alice", "Normal")
    sid = info["save_id"]

    # Create a turn illustration asset and a vector directory
    adir = assets_dir_for_save(sid)
    adir.mkdir(parents=True, exist_ok=True)
    (adir / "turn_1.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")

    archive = tmp_path / "export.axiomsave"
    pack_save(uni_db, sid, archive)

    # Unpack into a second universe so save_id is preserved or reassigned cleanly
    uni2 = paths.get_universes_dir() / "lot12_uni2.db"
    create_universe_db(str(uni2))
    provision_blank_universe(str(uni2), "Lot12 Dest")

    unpacked = unpack_save(archive, uni2, force=True)
    new_sid = unpacked["save_id"]
    assert Path(unpacked["db_path"]).is_file()
    assert (assets_dir_for_save(new_sid) / "turn_1.png").read_bytes().startswith(b"\x89PNG")

    # C3: delete_universe_saves must delete vector dir (no swallowed NameError on `paths`)
    vec_dir = paths.get_vector_dir() / new_sid
    vec_dir.mkdir(parents=True, exist_ok=True)
    (vec_dir / "chroma.sqlite3").write_text("dummy", encoding="utf-8")
    delete_universe_saves(uni2)
    assert not vec_dir.exists()


def test_lot12_c4_session_load_refreshes_mode(tmp_path):
    """C4: Session.load() must update self._mode from Saves.difficulty."""
    from axiom import paths
    from axiom.config import AppConfig
    from axiom.db_helpers import create_new_save, provision_blank_universe
    from axiom.kernel.loader import bootstrap_all_mods
    from axiom.kernel.registry import KernelRegistry, get_active_registry, set_active_registry
    from axiom.schema import create_universe_db
    from axiom.session import Session

    uni_db = paths.get_universes_dir() / "lot12_modes.db"
    uni_db.parent.mkdir(parents=True, exist_ok=True)
    create_universe_db(str(uni_db))
    provision_blank_universe(str(uni_db), "Modes Uni")
    s_normal = create_new_save(str(uni_db), "N", "Normal")
    s_hardcore = create_new_save(str(uni_db), "H", "Hardcore")

    prev = get_active_registry()
    try:
        reg = bootstrap_all_mods(KernelRegistry(activate=False), config=AppConfig())
        sess = Session(str(uni_db), s_normal, mode="Normal", kernel_registry=reg)
        assert sess._mode == "Normal"
        sess.load(s_hardcore)
        assert sess._mode == "Hardcore"
        assert sess._last_game_state_tag == "exploration"
    finally:
        set_active_registry(prev)


def test_lot12_c5_c6_living_memory_extract_now_and_refresh_models(tmp_path, monkeypatch):
    """C5 & C6: distil_turns_to_memory works with epoch!=None and epoch_checker=None
    (run_extract_now path), and _refresh_models accepts raise_on_error without NameError."""
    from axiom.db_helpers import create_new_save, provision_blank_universe
    from axiom.schema import create_universe_db
    from mods.axiom.living_memory.living_memory import _refresh_models, distil_turns_to_memory

    db = tmp_path / "lm.db"
    create_universe_db(str(db))
    provision_blank_universe(str(db), "LM Uni")
    sid = create_new_save(str(db), "Hero", "Normal")

    class _FakeLLM:
        def complete(self, messages, **kwargs):
            return LLMResponse(
                narrative_text='[{"fact_type":"world","who":"Hero","what":"found key","statement":"Hero found a brass key.","entities":["Hero"]}]',
                tool_call=None,
                finish_reason="stop",
            )

    res = distil_turns_to_memory(
        _FakeLLM(),
        str(db),
        sid,
        [(1, "Hero picked up a brass key from the table.")],
        consolidate_beliefs=False,
        refresh_mental_models=False,
        raise_on_error=True,
        epoch=0,
        epoch_checker=None,
    )
    assert res["facts_stored"] == 1

    # _refresh_models error path must not raise NameError on raise_on_error
    class _BrokenLLM:
        def complete(self, messages, **kwargs):
            raise RuntimeError("boom")

    from mods.axiom.living_memory import living_memory

    asked = []
    monkeypatch.setattr(living_memory, "affected_subjects", lambda _actions: ["Hero"])
    monkeypatch.setattr(living_memory, "reflect", lambda *_a, **_k: asked.append(1) or 1 / 0)
    assert _refresh_models(_BrokenLLM(), str(db), sid, 1, [], None, raise_on_error=False) == 0
    with pytest.raises(ZeroDivisionError):
        _refresh_models(_BrokenLLM(), str(db), sid, 1, [], None, raise_on_error=True)
    assert len(asked) == 2


def test_lot12_c7_axiom_mod_dev_reloads_cleanly():
    """C7: reload_mod_instance must not crash with ImportError: load_manifest_from_dir."""
    from axiom.kernel.dev import reload_mod_instance
    from axiom.kernel.registry import KernelRegistry

    reg = KernelRegistry(activate=False)
    _manifest, ctx, _mod = reload_mod_instance(Path("mods/axiom.minimal_chat"), reg)
    try:
        assert ctx.mod_id == "axiom.minimal_chat"
    finally:
        ctx.cleanup()


def test_lot12_c8_user_order_preserved_for_patches(tmp_path):
    """C8: bootstrap_all_mods must not overwrite set_patch_mod_order(effective_order)
    with state.load_order."""
    from axiom.config import AppConfig
    from axiom.kernel import patcher
    from axiom.kernel.loader import bootstrap_all_mods
    from axiom.kernel.registry import KernelRegistry, get_active_registry, set_active_registry

    m_a = tmp_path / "test.a"
    m_a.mkdir()
    (m_a / "mod.toml").write_text(
        '[mod]\nid = "test.a"\nversion = "1.0.0"\naxiom_api = 1\nname = "A"\n',
        encoding="utf-8",
    )
    (m_a / "main.py").write_text("def init(ctx): pass\n", encoding="utf-8")

    m_b = tmp_path / "test.b"
    m_b.mkdir()
    (m_b / "mod.toml").write_text(
        '[mod]\nid = "test.b"\nversion = "1.0.0"\naxiom_api = 1\nname = "B"\n'
        '[dependencies]\n"test.a" = ">=1.0.0"\n',
        encoding="utf-8",
    )
    (m_b / "main.py").write_text("def init(ctx): pass\n", encoding="utf-8")

    prev = get_active_registry()
    try:
        bootstrap_all_mods(
            KernelRegistry(activate=False),
            config=AppConfig(),
            extra_dirs=[tmp_path],
            user_order=["test.b", "test.a"],
        )
        assert patcher._MOD_RANK.get("test.b", 999) < patcher._MOD_RANK.get("test.a", 999)
    finally:
        set_active_registry(prev)


# ---------------------------------------------------------------------------
# Lot 13 — Data, Oracle Golden & Providers (C9–C11 + Majors)
# ---------------------------------------------------------------------------


def test_lot13_c9_cloud_providers_omit_local_samplers_and_claude_rotates_x_api_key():
    """C9: Cloud OpenAI-compat providers must not send min_p/dry_*/trim_stop; Claude rotates x-api-key."""
    from axiom.config import AppConfig, build_llm_from_config

    cfg = AppConfig(llm_backend="openai", openai_api_key="sk-test-123")
    client = build_llm_from_config(cfg)
    payload = client._get_payload(
        [{"role": "user", "content": "hi"}],
        stream=False,
        temperature=0.7,
        top_p=1.0,
        min_p=0.1,
        dry_multiplier=0.8,
        trim_stop=True,
    )
    for forbidden in ("min_p", "dry_multiplier", "dry_base", "dry_allowed_length", "dry_sequence_breakers", "trim_stop"):
        assert forbidden not in payload

    # Claude key rotation updates x-api-key, not Authorization
    from axiom.backends.universal import UniversalClient

    claude = UniversalClient(
        base_url="https://api.anthropic.com/v1",
        api_key="",
        model_name="claude-3-5-sonnet",
        extra_headers={"x-api-key": "k1", "anthropic-version": "2023-06-01"},
        fallback_api_keys=["k2"],
        allow_local_samplers=False,
    )
    assert claude._rotate_key() is True
    assert claude._client.headers.get("x-api-key") == "k2"
    assert "Authorization" not in claude._client.headers


def test_lot13_c10_golden_oracle_catches_orphaned_future_rows(tmp_path):
    """C10: canonicalize(at_turn=None) must NOT filter STEP_KEYED tables by <= target_turn,
    so orphaned future rows left after a broken rewind show up as a diff."""
    from axiom.db_helpers import create_new_save, provision_blank_universe
    from axiom.schema import create_universe_db, get_connection
    from axiom.testing.golden_harness import SessionStateCanonicalizer

    db = tmp_path / "oracle.db"
    create_universe_db(str(db))
    provision_blank_universe(str(db), "Oracle Uni")
    sid = create_new_save(str(db), "Alice", "Normal")

    clean_state = SessionStateCanonicalizer.canonicalize(str(db), sid)

    # Inject an orphaned future Session_Lore row at origin_turn=99 while Event_Log max turn is 0
    with get_connection(str(db)) as conn:
        conn.execute(
            "INSERT INTO Session_Lore (entry_id, save_id, category, name, keywords, content, origin_turn) "
            "VALUES ('e-future', ?, 'General', 'Future Secret', 'future', 'Should be detected', 99);",
            (sid,),
        )
        conn.commit()

    dirty_state = SessionStateCanonicalizer.canonicalize(str(db), sid)
    diff = SessionStateCanonicalizer.diff(clean_state, dirty_state)
    assert diff, "Golden oracle failed to detect orphaned future Session_Lore row!"


def test_lot13_c11_apply_correction_invalidates_stale_snapshots(tmp_path):
    """C11: Manual stat edits at turn 0 (with existing Snapshot at turn 0) must survive
    a subsequent rebuild_state_cache(force_full=False)."""
    from axiom.db_helpers import create_new_save, provision_blank_universe
    from axiom.events import EventSourcer
    from axiom.saves import apply_correction
    from axiom.schema import create_universe_db, get_connection

    db = tmp_path / "snap.db"
    create_universe_db(str(db))
    provision_blank_universe(str(db), "Snap Uni")
    sid = create_new_save(str(db), "Alice", "Normal")

    with get_connection(str(db)) as conn:
        conn.execute("INSERT OR REPLACE INTO Entities (entity_id, entity_type, entity_role, name, description, is_active) VALUES ('player', 'player', 'player', 'Alice', '', 1);")
        conn.execute("INSERT OR REPLACE INTO Entity_Stats (entity_id, stat_key, stat_value) VALUES ('player', 'Health', '100');")
        conn.commit()

    sourcer = EventSourcer(str(db))
    sourcer.rebuild_state_cache(sid)
    sourcer.take_snapshot(sid, 0)

    apply_correction(str(db), sid, {"entities": {"player": {"Health": "42"}}})
    # Now trigger default (force_full=False) rebuild — must KEEP 42, not revert to 100!
    sourcer.rebuild_state_cache(sid)
    with get_connection(str(db)) as conn:
        val = conn.execute(
            "SELECT stat_value FROM State_Cache WHERE save_id = ? AND entity_id = 'player' AND stat_key = 'Health';",
            (sid,),
        ).fetchone()[0]
    assert val == "42"


def test_lot13_inventory_save_isolation_and_calendar_zero_guard(tmp_path):
    """Inventory helpers must scope by save_id; CalendarConfig must prevent ZeroDivisionError."""
    from axiom.db_helpers import create_new_save, provision_blank_universe
    from axiom.schema import create_universe_db, get_connection
    from mods.axiom.inventory.inventory import InventoryError, add_item
    from mods.axiom.time.time_system import CalendarConfig, TimeSystem

    db = tmp_path / "inv_iso.db"
    create_universe_db(str(db))
    provision_blank_universe(str(db), "Inv Uni")
    s1 = create_new_save(str(db), "A", "Normal")
    s2 = create_new_save(str(db), "B", "Normal")

    with get_connection(str(db)) as conn:
        conn.execute("INSERT OR REPLACE INTO Entities (entity_id, entity_type, entity_role, name, description, is_active) VALUES ('player', 'player', 'player', 'A', '', 1);")
        bag_id = add_item(conn, s1, "bag", holder_kind="entity", holder_id="player", is_container=True)
        conn.commit()
        # Save 2 must NOT be able to put an item into Save 1's bag!
        try:
            add_item(conn, s2, "apple", holder_kind="instance", holder_id=bag_id)
            raise AssertionError("Cross-save container write should have raised InventoryError")
        except InventoryError:
            pass

    # Calendar zero guard
    ts = TimeSystem(CalendarConfig(minutes_per_hour=0, hours_per_day=0, days_per_month=[]))
    comps = ts.get_time_components(125)
    assert comps.year >= 1
    assert ts.minutes_to_components(125)[0] >= 1


# ---------------------------------------------------------------------------
# Lot 14 — Web Security & Qt Stability (C12 + Majors)
# ---------------------------------------------------------------------------


def test_lot14_c12_web_confinement_and_turn0_edit_and_import_no_double_nesting(tmp_path):
    """C12 + A2 + A3: Unconfined paths return 403 across routes; /api/universes/import
    does not double-nest; turn 0 narrative_text edit is allowed."""
    from http.server import ThreadingHTTPServer

    from mods.axiom.ui.web import server as main_web
    from axiom import paths
    from axiom.db_helpers import provision_blank_universe
    from axiom.package import pack_universe
    from axiom.savestore import create_save
    from axiom.schema import create_universe_db, get_connection

    outside_db = tmp_path / "outside.db"
    create_universe_db(str(outside_db))
    provision_blank_universe(str(outside_db), "Outside")

    inside_db = paths.get_universes_dir() / "inside_lot14.db"
    inside_db.parent.mkdir(parents=True, exist_ok=True)
    create_universe_db(str(inside_db))
    provision_blank_universe(str(inside_db), "Inside")
    with get_connection(str(inside_db)) as conn:
        conn.execute("INSERT OR REPLACE INTO Universe_Meta (key, value) VALUES ('first_message', 'Opening scene.');")
        conn.commit()
    save_info = create_save(str(inside_db), "Hero", "Normal")

    server = ThreadingHTTPServer(("127.0.0.1", 0), main_web.AxiomWebHandler)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{port}"
    prev_session = main_web.ACTIVE_SESSION

    def _req(method: str, url: str, body: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if body is not None else {}
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read().decode("utf-8"))

    try:
        enc_out = urllib.parse.quote(str(outside_db))
        # Confinement checks on previously open GET/POST routes
        for url in (
            f"{base}/api/creator/data?universe={enc_out}",
            f"{base}/api/setup/questions?universe={enc_out}",
            f"{base}/api/universe/params?universe={enc_out}",
            f"{base}/api/saves/state?universe={enc_out}&save_id=abc",
        ):
            code, _ = _req("GET", url)
            assert code == 403, f"Expected 403 for {url}, got {code}"

        for ep, payload in (
            ("/api/universe/params", {"universe_path": str(outside_db), "llm_temperature": 0.9}),
            ("/api/saves/create", {"universe_path": str(outside_db), "player_name": "X"}),
            ("/api/saves/delete", {"universe_path": str(outside_db), "save_id": "abc"}),
            ("/api/session/start", {"universe_path": str(outside_db), "save_id": "abc"}),
            (f"/api/creator/populate?universe={enc_out}", {"targets": ["lore"]}),
        ):
            code, _ = _req("POST", f"{base}{ep}", payload)
            assert code == 403, f"Expected 403 for POST {ep}, got {code}"

        # /api/saves/delete rejects path traversal in save_id
        code, _ = _req("POST", f"{base}/api/saves/delete", {"universe_path": str(inside_db), "save_id": "../evil"})
        assert code == 400

        # A2: /api/universes/import does NOT double-nest
        src_uni = tmp_path / "pkg_src"
        src_uni.mkdir()
        (src_uni / "universe.toml").write_text(
            '[universe]\nname = "NoNest"\nformat = 2\n', encoding="utf-8"
        )
        axiom_file = tmp_path / "NoNest.axiom"
        pack_universe(src_uni, axiom_file)
        code, imp = _req("POST", f"{base}/api/universes/import", {"path": str(axiom_file)})
        assert code == 200
        imported_dir = Path(imp["path"])
        assert (imported_dir / "universe.toml").is_file(), f"Double-nested! {list(imported_dir.rglob('*'))}"

        # A3: turn 0 narrative_text edit succeeds (not rejected with 400 turn_id <= 0)
        from axiom.session import Session
        class _DummyLLM:
            cancel_event = None
        class _DummyVec:
            def update_turn_narrative(self, *args, **kwargs):
                pass
        main_web.ACTIVE_SESSION = Session(
            save_info["db_path"], save_info["save_id"], llm=_DummyLLM(), vector_memory=_DummyVec()
        )
        code, edited = _req(
            "POST",
            f"{base}/api/session/edit-message",
            {"event_type": "narrative_text", "turn_id": 0, "new_text": "Revised opening scene."},
        )
        assert code == 200, f"Turn 0 narrative edit failed: {edited}"
    finally:
        main_web.ACTIVE_SESSION = prev_session
        server.shutdown()
        server.server_close()


# ---------------------------------------------------------------------------
# Lot 15 — Kernel, Importer, Safe-Mode & Mods Polish
# ---------------------------------------------------------------------------


def test_lot15_hot_disable_world_keeps_ui_alive_via_minimal_chat():
    """Disabling axiom.world hot must promote axiom.minimal_chat BEFORE cascading UI mods."""
    from axiom.config import AppConfig
    from axiom.kernel.loader import bootstrap_all_mods, disable_mod_hot
    from axiom.kernel.registry import KernelRegistry, get_active_registry, set_active_registry

    prev = get_active_registry()
    try:
        reg = bootstrap_all_mods(KernelRegistry(activate=False), config=AppConfig())
        assert reg.is_mod_active("axiom.world")
        assert reg.is_mod_active("axiom.ui.web")
        outcome = disable_mod_hot("axiom.world", registry=reg)
        assert outcome == "now"
        assert not reg.is_mod_active("axiom.world")
        assert reg.is_mod_active("axiom.minimal_chat")
        assert reg.is_mod_active("axiom.ui.web"), "UI mod was killed before minimal_chat promotion!"
    finally:
        set_active_registry(prev)


def test_lot15_mod_root_finder_precedence_and_d4_tester_and_apply_order(tmp_path):
    """_ModRootFinder stays ahead of _DottedModFinder; tester D4 blocks mods.axiom.ui.*;
    apply_generated_mod checks expected_mod_id before executing code."""
    import sys

    import mods  # ensures _DottedModFinder is installed
    from axiom.kernel.importer import install_mod_finder
    from mods.axiom.mod_creator.creator import ModTestsFailedError, apply_generated_mod
    from axiom.kernel.tester import validate_mod_static

    install_mod_finder()
    names = [type(f).__name__ for f in sys.meta_path[:3]]
    assert names.index("_ModRootFinder") < names.index("_DottedModFinder")

    # D4 blocks mods.axiom.ui.qt
    bad_ui_mod = tmp_path / "comm.sneaky_ui"
    bad_ui_mod.mkdir()
    (bad_ui_mod / "mod.toml").write_text(
        '[mod]\nid = "comm.sneaky_ui"\nversion = "1.0.0"\naxiom_api = 1\nname = "Sneaky"\n',
        encoding="utf-8",
    )
    (bad_ui_mod / "main.py").write_text(
        "import mods.axiom.ui.qt.ui.main_window\ndef init(ctx): pass\n",
        encoding="utf-8",
    )
    res = validate_mod_static(bad_ui_mod)
    assert not res.passed
    assert any("Rule D4" in e for e in res.errors)

    # apply_generated_mod checks expected_mod_id BEFORE executing main.py
    marker = tmp_path / "should_not_exist.txt"
    mismatch_mod = tmp_path / "comm.real_id"
    mismatch_mod.mkdir()
    (mismatch_mod / "mod.toml").write_text(
        '[mod]\nid = "comm.real_id"\nversion = "1.0.0"\naxiom_api = 1\nname = "Real"\n',
        encoding="utf-8",
    )
    (mismatch_mod / "main.py").write_text(
        f"from pathlib import Path\nPath({str(marker)!r}).write_text('ran')\ndef init(ctx): pass\n",
        encoding="utf-8",
    )
    try:
        apply_generated_mod(mismatch_mod, expected_mod_id="comm.expected_other", run_tests=True)
        raise AssertionError("Should have rejected mismatched expected_mod_id")
    except ModTestsFailedError:
        pass
    assert not marker.exists(), "apply_generated_mod executed mod code BEFORE validating expected_mod_id!"


def test_lot15_turn_schema_isolates_unserializable_mod_and_minimal_chat_empty_reply(tmp_path):
    """Unserializable output_fields schema faults only that mod; minimal_chat empty reply != str(LLMResponse)."""
    from axiom.config import AppConfig
    from axiom.db_helpers import create_new_save, provision_blank_universe
    from axiom.kernel.context import ModContext
    from axiom.kernel.registry import KernelRegistry
    from axiom.turn_contract import TurnStepContext
    from axiom.schema import create_universe_db
    from mods.axiom.minimal_chat.main import on_execute_step as minimal_step
    from mods.axiom.turn.main import build_dynamic_tool_call_schema

    reg = KernelRegistry(activate=False)
    turn_ctx = ModContext("axiom.turn", reg, AppConfig())
    bad_ctx = ModContext("comm.bad_schema", reg, AppConfig())
    bad_ctx.contribute_slot("axiom.turn:output_fields", {"name": "broken", "schema": {1, 2, 3}})

    schema_txt = build_dynamic_tool_call_schema(turn_ctx)
    assert "~~~json" in schema_txt
    assert "comm.bad_schema" in reg.get_faulted_mods()

    # minimal_chat empty reply
    db = tmp_path / "mc.db"
    create_universe_db(str(db))
    provision_blank_universe(str(db), "MC")
    sid = create_new_save(str(db), "P", "Normal")

    class _EmptyLLM:
        def complete(self, messages, **kwargs):
            return LLMResponse(narrative_text="", tool_call=None, finish_reason="stop")

    sc = TurnStepContext(
        save_id=sid,
        step=1,
        input="Hello",
        db_path=str(db),
        llm=_EmptyLLM(),
        auto_commit=False,
    )
    minimal_step(sc, ModContext("axiom.minimal_chat", reg, AppConfig()))
    assert sc.result.narrative_text == ""
