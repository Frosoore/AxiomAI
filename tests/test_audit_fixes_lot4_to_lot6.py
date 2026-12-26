"""Regression test suite for Audit Fixes Lots 4, 5, and 6.

Compatible with pytest AND directly runnable via:
    HF_HUB_OFFLINE=1 .venv/bin/python tests/test_audit_fixes_lot4_to_lot6.py
"""

from __future__ import annotations

import os
import sqlite3
import stat
import sys
import tempfile
import zipfile
from pathlib import Path

import axiom.paths
from axiom.config import AppConfig
from axiom.schema import create_universe_db, get_connection


# ---------------------------------------------------------------------------
# Lot 4 — Kernel, Patcher, Loader & Tooling
# ---------------------------------------------------------------------------


def test_lot4_invalid_python_dep_does_not_crash_planner():
    from axiom.kernel.dependencies import check_python_requirement

    ok, msg = check_python_requirement(">>>not_a_valid_pep508!!!")
    assert ok is False
    assert isinstance(msg, str) and len(msg) > 0


def test_lot4_archive_manifest_picks_shallowest_and_rejects_symlinks(tmp_path: Path):
    from axiom.kernel.manifest import load_manifest_from_archive
    from axiom.kernel.loader import _extract_archive

    # Archive with a nested fixture mod.toml added BEFORE the real root mod.toml
    axmod = tmp_path / "shallow.axmod"
    with zipfile.ZipFile(axmod, "w") as zf:
        zf.writestr(
            "my_mod/tests/fixture/mod.toml",
            '[mod]\nid = "evil.nested"\nname = "Nested"\nversion = "0.1.0"\n'
            'axiom_api = 1\nentry = "main.py"\nauthor = "T"\n',
        )
        zf.writestr(
            "my_mod/mod.toml",
            '[mod]\nid = "community.real"\nname = "Real"\nversion = "1.2.3"\n'
            'axiom_api = 1\nentry = "main.py"\nauthor = "T"\n',
        )
        zf.writestr("my_mod/main.py", "def init(ctx):\n    pass\n")

    manifest = load_manifest_from_archive(axmod)
    assert manifest.id == "community.real"
    assert manifest.version == "1.2.3"

    # Archive containing a ZIP symlink must be rejected by _extract_archive
    sym_axmod = tmp_path / "symlink.axmod"
    with zipfile.ZipFile(sym_axmod, "w") as zf:
        zf.writestr(
            "mod.toml",
            '[mod]\nid = "community.sym"\nname = "Sym"\nversion = "1.0.0"\n'
            'axiom_api = 1\nentry = "main.py"\nauthor = "T"\n',
        )
        zi = zipfile.ZipInfo("link.py")
        zi.create_system = 3  # Unix
        zi.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(zi, "/etc/passwd")

    from axiom.kernel.loader import ModLoadError
    from axiom.kernel.manifest import load_manifest_from_archive

    sym_manifest = load_manifest_from_archive(sym_axmod)
    try:
        _extract_archive(sym_axmod, sym_manifest)
        raise AssertionError("Expected _extract_archive to reject ZIP symlink with ModLoadError")
    except ModLoadError as exc:
        assert "symlink" in str(exc).lower(), f"Expected symlink error message, got: {exc}"


def test_lot4_slot_rule_ownership_protection():
    from axiom.kernel.context import ModContext
    from axiom.kernel.registry import KernelRegistry, SlotRule

    reg = KernelRegistry()
    ModContext("mod_a", reg).declare_slot("mod_a:custom", SlotRule.EXCLUSIVE)
    ModContext("mod_b", reg).declare_slot("mod_a:custom", SlotRule.COLLECT)
    assert reg._slot_rules["mod_a:custom"] == SlotRule.EXCLUSIVE, "Second mod overwrote SlotRule!"


def test_lot4_is_mod_usable_and_safe_mode_config():
    from axiom.kernel.loader import (
        ModLoadState,
        ModStatus,
        ModpackPlan,
        STATE_ACTIVE,
        STATE_DISABLED,
        is_mod_enabled,
        is_mod_enabled_in_config,
        is_mod_usable,
        set_mod_enabled,
        set_safe_mode,
    )
    from axiom.kernel.registry import KernelRegistry

    cfg = AppConfig()
    set_mod_enabled(cfg, "axiom.inventory", True)
    set_safe_mode(True)
    try:
        assert is_mod_enabled("axiom.inventory", cfg) is False
        assert is_mod_enabled_in_config("axiom.inventory", cfg) is True
    finally:
        set_safe_mode(False)

    reg = KernelRegistry()
    state = ModLoadState(reg, ModpackPlan())
    state.statuses["axiom.minimal_chat"] = ModStatus(
        mod_id="axiom.minimal_chat", state=STATE_ACTIVE, reason="promoted"
    )
    state.statuses["community.off"] = ModStatus(
        mod_id="community.off", state=STATE_DISABLED, reason="disabled"
    )
    reg.load_state = state

    assert is_mod_usable("axiom.minimal_chat", cfg, registry=reg) is True
    assert is_mod_usable("community.off", cfg, registry=reg) is False
    assert is_mod_usable("does.not.exist", cfg, registry=reg) is False


def test_lot4_patcher_same_function_canonical_key():
    import types
    from axiom.kernel.patcher import register_patch, remove_patch

    mod = types.ModuleType("_lot4_dummy_patch_target")

    def sample(x: int) -> int:
        return x + 1

    mod.sample = sample
    sys.modules["_lot4_dummy_patch_target"] = mod
    try:
        r1 = register_patch(
            "mod_1",
            "_lot4_dummy_patch_target:sample",
            "around",
            lambda orig, x: orig(x) * 2,
        )
        r2 = register_patch(
            "mod_2",
            "_lot4_dummy_patch_target.sample",
            "around",
            lambda orig, x: orig(x) + 10,
        )
        assert mod.sample(3) == ((3 + 1) + 10) * 2
        remove_patch(r2)
        assert mod.sample(3) == (3 + 1) * 2
        remove_patch(r1)
        assert mod.sample(3) == 4
    finally:
        sys.modules.pop("_lot4_dummy_patch_target", None)


def test_lot4_scaffold_hyphen_and_tester_stops_on_static_error(tmp_path: Path):
    from axiom.kernel.scaffold import scaffold_mod
    from axiom.kernel.tester import test_mod

    mod_dir = scaffold_mod("community.my-cool-mod", target_dir=tmp_path / "my-cool-mod")
    test_files = list((mod_dir / "tests").glob("test_*.py"))
    assert len(test_files) == 1
    test_file = test_files[0]
    compile(test_file.read_text(encoding="utf-8"), str(test_file), "exec")

    # Broken manifest + side-effecting main.py must NOT execute main.py
    bad_dir = tmp_path / "bad_mod"
    bad_dir.mkdir()
    marker = tmp_path / "should_not_exist.txt"
    (bad_dir / "mod.toml").write_text("INVALID TOML === [\n", encoding="utf-8")
    (bad_dir / "main.py").write_text(
        f"from pathlib import Path\nPath({str(marker)!r}).write_text('RAN')\n",
        encoding="utf-8",
    )
    report = test_mod(bad_dir)
    assert not report.passed
    assert not marker.exists(), "test_mod executed main.py despite static errors!"


# ---------------------------------------------------------------------------
# Lot 5 — Data, Memory, Epochs & Saves
# ---------------------------------------------------------------------------


def test_lot5_zip_slip_blocked_in_axiom_package(tmp_path: Path):
    from axiom.package import PackageError, _safe_extract_axiom_zip

    evil_zip = tmp_path / "evil.axiom"
    with zipfile.ZipFile(evil_zip, "w") as zf:
        zf.writestr("../escape.txt", "pwned")

    dest = tmp_path / "unpack_dir"
    dest.mkdir()
    blocked = False
    try:
        _safe_extract_axiom_zip(evil_zip, dest)
    except PackageError:
        blocked = True
    assert blocked, "Zip Slip traversal must raise PackageError"
    assert not (tmp_path / "escape.txt").exists()


def test_lot5_mod_migrations_atomic_savepoint(tmp_path: Path):
    from axiom.schema import apply_mod_migrations

    db_path = tmp_path / "mig.db"
    create_universe_db(str(db_path))

    def bad_migration(conn: sqlite3.Connection) -> None:
        conn.execute("CREATE TABLE Partial_Should_Rollback (id INTEGER PRIMARY KEY);")
        raise RuntimeError("boom mid-migration")

    raised = False
    try:
        apply_mod_migrations(str(db_path), "test.atomic_mig", 1, {0: bad_migration})
    except RuntimeError:
        raised = True
    with get_connection(str(db_path)) as conn:
        tables = {
            r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table';")
        }
        ver = conn.execute(
            "SELECT schema_version FROM Mod_Schema_Versions WHERE mod_id = ?;",
            ("test.atomic_mig",),
        ).fetchone()
    assert raised
    assert "Partial_Should_Rollback" not in tables
    assert ver is None


def test_lot5_event_sourcer_state_at_and_case_insensitive_entity(tmp_path: Path):
    from axiom.events import EventSourcer
    from axiom.savestore import create_save

    uni_db = tmp_path / "uni.db"
    create_universe_db(str(uni_db))
    with get_connection(str(uni_db)) as conn:
        conn.execute(
            "INSERT INTO Entities (entity_id, entity_type, entity_role, name, is_active) "
            "VALUES ('Hero_One', 'player', 'player', 'Hero', 1);"
        )
        conn.execute(
            "INSERT INTO Stat_Definitions (stat_id, name, value_type) VALUES ('health', 'Health', 'numeric');"
        )
        conn.execute(
            "INSERT INTO Entity_Stats (entity_id, stat_key, stat_value) VALUES ('Hero_One', 'Health', '100');"
        )
        conn.commit()

    info = create_save(uni_db, "Hero", "Normal")
    es = EventSourcer(info["db_path"])
    es.append_event(info["save_id"], 1, "stat_change", "hero_one", {"entity_id": "hero_one", "stat_key": "health", "delta": -15})
    state = es.state_at(info["save_id"], up_to_turn_id=1)
    assert float(state["Hero_One"]["Health"]) == 85.0

    # Snapshot must preserve seeded base + delta (85.0, NOT -15.0)
    es.take_snapshot(info["save_id"], 1)
    es.rebuild_state_cache(info["save_id"], up_to_turn_id=1)
    rebuilt = es.get_current_stats(info["save_id"], "Hero_One")
    assert float(rebuilt["Health"]) == 85.0


def test_lot5_living_memory_recall_skips_stale_beliefs(tmp_path: Path):
    from axiom.savestore import create_save
    from mods.axiom.living_memory.observations import Observation, insert_observation
    from mods.axiom.living_memory.recall import relevant_beliefs

    db_path = tmp_path / "mem.db"
    create_universe_db(str(db_path))
    info = create_save(db_path, "Hero", "Normal")
    save_db, save_id = info["db_path"], info["save_id"]

    obs_fresh = insert_observation(
        save_db, save_id,
        Observation(statement="Hero trusts the harbour master.", subject="hero", created_turn_id=1),
    )
    obs_stale = insert_observation(
        save_db, save_id,
        Observation(statement="Hero distrusts the harbour master.", subject="hero", created_turn_id=2),
    )
    with get_connection(save_db) as conn:
        conn.execute("UPDATE Observations SET stale = 1 WHERE observation_id = ?;", (obs_stale,))
        conn.commit()

    beliefs = relevant_beliefs(save_db, save_id, "harbour master", ["hero"], 10)
    joined = "\n".join(str(b) for b in beliefs)
    assert "trusts the harbour master" in joined
    assert "distrusts the harbour master" not in joined


def test_lot5_rag_rollback_does_not_create_empty_vector_dir(tmp_path: Path):
    from axiom.kernel.loader import get_kernel_registry

    axiom.paths.configure(data_dir=tmp_path / "data")
    try:
        svc = get_kernel_registry().get_service("rag")
        assert svc is not None
        svc.rollback("nonexistent-save-id", 0)
        vec_dir = axiom.paths.get_vector_dir() / "nonexistent-save-id"
        assert not vec_dir.exists(), "RagService.rollback must not create an empty dir for absent store"
    finally:
        axiom.paths.reset()


def test_lot5_session_load_rebinds_epoch_guard(tmp_path: Path):
    from axiom.savestore import create_save
    from axiom.session import Session
    from axiom.testing.golden_harness import ScriptedLLMBackend

    axiom.paths.configure(data_dir=tmp_path / "data")
    try:
        uni_db = tmp_path / "uni.db"
        create_universe_db(str(uni_db))
        s1 = create_save(uni_db, "Hero1", "Normal")
        s2 = create_save(uni_db, "Hero2", "Normal")
        llm = ScriptedLLMBackend([])
        sess = Session(s1["db_path"], s1["save_id"], llm=llm, time_llm=llm)
        mgr_before = sess._epoch_manager
        epoch_before = mgr_before.current
        sess.load(s2["save_id"])
        assert sess._epoch_manager is not mgr_before
        assert mgr_before.current == epoch_before + 1
        assert sess._save_id == s2["save_id"]
    finally:
        axiom.paths.reset()


# ---------------------------------------------------------------------------
# Lot 6 — Official Mods, Web API & Universe Hooks
# ---------------------------------------------------------------------------


def test_lot6_stat_dynamics_fk_guard_and_same_turn_creation(tmp_path: Path):
    from axiom.savestore import create_save
    from axiom.session import Session
    from axiom.testing.golden_harness import ScriptedLLMBackend, ScriptedTurnResponse

    axiom.paths.configure(data_dir=tmp_path / "data")
    try:
        uni_db = tmp_path / "uni.db"
        create_universe_db(str(uni_db))
        with get_connection(str(uni_db)) as conn:
            conn.execute(
                "INSERT INTO Entities (entity_id, entity_type, entity_role, name, is_active) "
                "VALUES ('player', 'player', 'player', 'Hero', 1);"
            )
            conn.execute(
                "INSERT INTO Entity_Stats (entity_id, stat_key, stat_value) VALUES ('player', 'Health', '100');"
            )
            conn.commit()
        info = create_save(uni_db, "Hero", "Normal")
        llm = ScriptedLLMBackend([
            ScriptedTurnResponse(
                narrative_chunks=["A strange aura flickers."],
                tool_call={
                    "modifiers": [
                        {"entity_id": "ghost_npc", "stat_key": "Health", "delta": -5, "minutes": 10},
                        {"entity_id": "player", "stat_key": "Health", "delta": 10, "minutes": 10},
                    ],
                    "elapsed_minutes": 15,
                },
            ),
        ])
        sess = Session(info["db_path"], info["save_id"], llm=llm, time_llm=llm)
        sess.take_turn("Wait a moment")
        with get_connection(info["db_path"]) as conn:
            rows = conn.execute(
                "SELECT entity_id, stat_key, minutes_remaining FROM Active_Modifiers WHERE save_id = ?;",
                (info["save_id"],),
            ).fetchall()
        assert len(rows) == 1, f"Expected only player modifier to survive creation turn, got {rows}"
        assert rows[0]["entity_id"] == "player"
        assert rows[0]["minutes_remaining"] == 10
    finally:
        axiom.paths.reset()


def test_lot6_inventory_rollback_turn_zero(tmp_path: Path):
    from axiom.savestore import create_save
    from mods.axiom.inventory.inventory import (
        add_item,
        list_instances,
        rollback_inventory,
        snapshot_inventory,
    )

    uni_db = tmp_path / "uni.db"
    create_universe_db(str(uni_db))
    with get_connection(str(uni_db)) as conn:
        conn.execute(
            "INSERT INTO Entities (entity_id, entity_type, entity_role, name, is_active) "
            "VALUES ('player', 'player', 'player', 'Hero', 1);"
        )
        conn.commit()
    info = create_save(uni_db, "Hero", "Normal")
    with get_connection(info["db_path"]) as conn:
        add_item(
            conn, info["save_id"], "sword",
            holder_kind="entity", holder_id="player",
            quantity=1, name="Iron Sword",
        )
        snapshot_inventory(conn, info["save_id"], 1)
        conn.commit()
        assert len(list_instances(conn, info["save_id"])) == 1
        rollback_inventory(conn, info["save_id"], 0)
        conn.commit()
        assert len(list_instances(conn, info["save_id"])) == 0


def test_lot6_world_delta_zero_and_plot_armor_clamp(tmp_path: Path):
    from axiom.events import EventSourcer
    from axiom.savestore import create_save
    from axiom.session import Session
    from axiom.testing.golden_harness import ScriptedLLMBackend, ScriptedTurnResponse

    axiom.paths.configure(data_dir=tmp_path / "data")
    try:
        uni_db = tmp_path / "uni.db"
        create_universe_db(str(uni_db))
        with get_connection(str(uni_db)) as conn:
            conn.execute(
                "INSERT INTO Entities (entity_id, entity_type, entity_role, name, is_active) "
                "VALUES ('player', 'player', 'player', 'Hero', 1);"
            )
            conn.execute(
                "INSERT INTO Locations (location_id, name, scale, description) VALUES "
                "('town', 'Town', 'district', 'A town'), ('forest', 'Forest', 'district', 'A forest');"
            )
            conn.execute(
                "INSERT INTO Location_Connections (source_id, target_id, distance_km) "
                "VALUES ('town', 'forest', 5);"
            )
            conn.execute(
                "INSERT INTO Entity_Stats (entity_id, stat_key, stat_value) VALUES "
                "('player', 'Health', '5'), ('player', 'Location', 'town');"
            )
            conn.commit()
        info = create_save(uni_db, "Hero", "Companion")
        llm = ScriptedLLMBackend([
            ScriptedTurnResponse(
                narrative_chunks=["You stumble into the forest."],
                tool_call={
                    "state_changes": [
                        {"entity_id": "player", "stat_key": "location", "delta": 0, "value": "forest"},
                        {"entity_id": "player", "stat_key": "Health", "delta": -10},
                    ],
                },
            ),
        ])
        hero = ScriptedLLMBackend([ScriptedTurnResponse(narrative_chunks=["I follow."], tool_call={})])
        sess = Session(info["db_path"], info["save_id"], llm=llm, time_llm=llm, hero_llm=hero)
        assert sess.get_state_snapshot()["difficulty"] == "Companion"
        sess.take_turn("Head into the forest")
        stats = EventSourcer(info["db_path"]).get_current_stats(info["save_id"], "player")
        assert stats.get("Location") == "forest", f"Expected Location=forest, got {stats}"
        assert float(stats.get("Health", "-1")) >= 0.0, f"Companion plot armor allowed negative Health: {stats}"
    finally:
        axiom.paths.reset()


def test_lot6_gemini_driver_empty_fallback_and_prompt_cache():
    from axiom.backends.gemini import GeminiClient
    from axiom.session import resolve_llm_backend

    # Must not crash with AttributeError: 'NoneType' object has no attribute 'strip'
    client = GeminiClient(api_key="test-key", model_name="gemini-2.5-flash", fallback_model=None)
    assert client._fallback_model == ""

    # enable_prompt_cache must be forwarded by gemini_driver
    cfg_ok = AppConfig()
    cfg_ok.llm_backend = "gemini"
    cfg_ok.gemini_api_key = "test-key"
    cfg_ok.gemini_fallback_model = ""
    cfg_ok.memory_prompt_cache_enabled = True
    resolved = resolve_llm_backend(cfg_ok)
    assert getattr(resolved, "_enable_prompt_cache", False) is True

    # Missing Gemini API key must raise ValueError (NOT masked as "enable axiom.providers")
    cfg = AppConfig()
    cfg.llm_backend = "gemini"
    cfg.gemini_api_key = ""
    raised_val_err = False
    try:
        resolve_llm_backend(cfg)
    except ValueError as exc:
        raised_val_err = True
        assert "axiom.providers" not in str(exc).lower()
    assert raised_val_err, "Expected ValueError for missing Gemini key"


def test_lot6_web_apply_convert_and_store_confinement(tmp_path: Path):
    from mods.axiom.ui.web import server as main_web
    from mods.axiom.mod_creator.creator import get_default_staged_mods_dir

    axiom.paths.configure(data_dir=tmp_path / "data")
    try:
        captured: dict = {}

        class _FakeHandler:
            def _reject_if_turn_busy(self):
                return False

            def send_json(self, data, status=200):
                captured.clear()
                captured.update(status=status, data=data)

            def send_error_json(self, status, msg):
                captured.clear()
                captured.update(status=status, error=msg)

        # 1. /api/store/install must reject dest escaping user mods dir with HTTP 403
        main_web.AxiomWebHandler.handle_api_post(
            _FakeHandler(),
            "/api/store/install",
            {"mod_id": "community.x", "dest": str(tmp_path / "outside")},
        )
        assert captured.get("status") == 403, f"Expected 403 on store dest escape, got {captured}"

        # 2. /api/creator/convert must call convert_flat_db_to_folder(uni_path) with 1 arg
        uni_db = tmp_path / "data" / "universes" / "FlatTest.db"
        uni_db.parent.mkdir(parents=True, exist_ok=True)
        create_universe_db(str(uni_db))
        main_web.AxiomWebHandler.handle_api_post(
            _FakeHandler(),
            "/api/creator/convert",
            {"universe_path": str(uni_db)},
        )
        assert captured.get("status") == 200, f"Expected 200 on /api/creator/convert, got {captured}"

        # 3. /api/mods/apply must accept a directory under get_default_staged_mods_dir()
        staged = get_default_staged_mods_dir() / "community.staged_ok"
        staged.mkdir(parents=True, exist_ok=True)
        (staged / "mod.toml").write_text(
            '[mod]\nid = "community.staged_ok"\nname = "Staged"\nversion = "1.0.0"\n'
            'axiom_api = 1\nentry = "main.py"\nauthor = "T"\n',
            encoding="utf-8",
        )
        (staged / "main.py").write_text("def init(ctx):\n    pass\n", encoding="utf-8")
        main_web.AxiomWebHandler.handle_api_post(
            _FakeHandler(),
            "/api/mods/apply",
            {"staged_dir": str(staged)},
        )
        assert captured.get("status") == 200, f"Expected 200 on /api/mods/apply, got {captured}"
    finally:
        axiom.paths.reset()


def test_lot6_universe_hooks_auto_wired_and_dynamic_universes_dir(tmp_path: Path):
    from axiom.compile import compile_universe
    from axiom.decompile import decompile_universe
    from axiom.dev import refresh_definition
    from axiom.kernel.context import ModContext
    from axiom.kernel.registry import KernelRegistry, get_active_registry, set_active_registry

    axiom.paths.configure(data_dir=tmp_path / "data")
    prev = get_active_registry()
    reg = KernelRegistry()
    set_active_registry(reg)
    try:
        assert axiom.paths.get_universes_dir() == tmp_path / "data" / "universes"
        events: list[str] = []
        ctx = ModContext("test.uni_hooks", reg)
        ctx.register_hook("axiom.universe:compile", lambda c: events.append("compile"))
        ctx.register_hook("axiom.universe:refresh_definition", lambda c: events.append("refresh"))
        ctx.register_hook("axiom.universe:decompile", lambda c: events.append("decompile"))

        src = tmp_path / "uni_src"
        src.mkdir()
        (src / "universe.toml").write_text('name = "Auto Hook Uni"\n', encoding="utf-8")
        db = compile_universe(src, force=True)
        refresh_definition(src, db)
        decompile_universe(db, tmp_path / "uni_dec")
        assert events == ["compile", "refresh", "decompile"], f"Unexpected hooks: {events}"
    finally:
        set_active_registry(prev)
        axiom.paths.reset()


if __name__ == "__main__":
    import inspect

    with tempfile.TemporaryDirectory() as root:
        os.environ["AXIOM_CONFIG_DIR"] = str(Path(root) / "cfg")
        os.environ["AXIOM_DATA_DIR"] = str(Path(root) / "data")
        tests = [
            (name, fn)
            for name, fn in globals().items()
            if name.startswith("test_") and callable(fn)
        ]
        for idx, (name, fn) in enumerate(tests, 1):
            sig = inspect.signature(fn)
            if "tmp_path" in sig.parameters:
                sub = Path(root) / name
                sub.mkdir(parents=True, exist_ok=True)
                fn(sub)
            else:
                fn()
            print(f"[PASS] {idx:02d}/{len(tests)} {name}")
    print(f"ALL {len(tests)} LOT 4-6 REGRESSION TESTS PASSED")
