"""tests/test_audit_fixes_lot8_to_lot10.py

Permanent regression suite for Audit Lots 8, 9, and 10.
Covers every critical bug (C1-C7), kernel/persistence fix, official mod fix,
and Web/Qt UI guard introduced during the deep code-first audit.

Runnable both under pytest and directly:
    PYTHONPATH=. .venv/bin/python tests/test_audit_fixes_lot8_to_lot10.py
"""

from __future__ import annotations

import importlib
import inspect
import json
import os
import sqlite3
import sys
import tempfile
import tomllib
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


# ── Lot 8: Critical bugs C1–C7 ──────────────────────────────────────────────


def test_lot8_c1_nested_conn_commit_and_turn_batch_post_commit(tmp_path: Path) -> None:
    """C1: _ClosingConnection.__exit__ commits inner `with conn:` and TurnWriteBatch
    commits BEFORE running post_commit_callbacks."""
    from axiom.schema import create_universe_db, get_connection
    from axiom.turn_batch import TurnWriteBatch

    db_path = str(tmp_path / "c1.db")
    create_universe_db(db_path)

    # 1. Nested `with conn:` inside `with get_connection(...) as conn:` commits cleanly
    with get_connection(db_path) as conn:
        with conn:
            conn.execute(
                "INSERT INTO Entities (entity_id, entity_type, name, description, is_active) "
                "VALUES ('hero', 'player', 'Hero', 'Test', 1);"
            )
            conn.execute(
                "INSERT INTO Saves (save_id, player_name, difficulty, last_updated) "
                "VALUES ('s1', 'Hero', 'Normal', '2026-01-01T00:00:00Z');"
            )
    with get_connection(db_path) as conn2:
        row = conn2.execute("SELECT name FROM Entities WHERE entity_id = 'hero';").fetchone()
        assert row is not None and row["name"] == "Hero"

    # 2. TurnWriteBatch.commit_all commits BEFORE post_commit_callbacks execute
    seen_in_callback: list[int] = []

    def _cb() -> None:
        with get_connection(db_path) as c:
            cnt = c.execute(
                "SELECT COUNT(*) FROM Event_Log WHERE save_id = 's1' AND event_type = 'custom_evt';"
            ).fetchone()[0]
            seen_in_callback.append(int(cnt))

    batch = TurnWriteBatch()
    batch.stage_event("custom_evt", {"k": "v"}, target_entity="hero")
    batch.post_commit_callbacks.append(_cb)
    with get_connection(db_path) as conn:
        batch.commit_all(conn, save_id="s1", turn_id=1)

    assert seen_in_callback == [1], f"Expected committed event visible in callback, got {seen_in_callback}"


def test_lot8_c2_c3_stat_dynamics_modifier_no_double_count_and_fk(tmp_path: Path) -> None:
    """C2 & C3: core.stat_dynamics subtracts modifier deltas before apply_entity_tick
    (except on same-turn stat_set) and skips unknown entity_ids safely."""
    from axiom.schema import create_universe_db, get_connection
    from axiom.turn_batch import TurnWriteBatch
    from mods.core.stat_dynamics.main import on_after_step
    from mods.core.stat_dynamics.modifiers import ModifierProcessor

    db_path = str(tmp_path / "c2c3.db")
    create_universe_db(db_path)
    with get_connection(db_path) as conn:
        conn.execute(
            "INSERT INTO Entities (entity_id, entity_type, name, description, is_active) "
            "VALUES ('hero', 'player', 'Hero', 'Test', 1);"
        )
        conn.execute(
            "INSERT INTO Saves (save_id, player_name, difficulty, last_updated) "
            "VALUES ('s1', 'Hero', 'Normal', '2026-01-01T00:00:00Z');"
        )
        conn.execute(
            "INSERT INTO Stat_Definitions (stat_id, name, value_type, parameters) "
            "VALUES ('fatigue', 'Fatigue', 'numeric', ?);",
            (json.dumps({"min": 0, "max": 100, "temporary": True, "dynamics": {"kind": "buildup", "rate": 0.1}}),),
        )
        conn.execute(
            "INSERT INTO Entity_Stats (entity_id, stat_key, stat_value) VALUES ('hero', 'fatigue', '0');"
        )
        conn.commit()

    batch = TurnWriteBatch()

    class _DummyCtx:
        def __init__(self, state_cache, mod_deltas, mutations):
            self.db_path = db_path
            self.save_id = "s1"
            self.turn_id = 1
            self.elapsed_minutes = 10
            self.state_cache = state_cache
            self._modifier_deltas = mod_deltas
            self.mutations = mutations
            self.write_batch = batch

    # Turn 1: modifier adds +20 to fatigue, and state_cache already reflects 20 -> must NOT double-count to 40
    # Also include a ghost_entity not in Entities -> FK guard must skip it cleanly without IntegrityError.
    ctx = _DummyCtx(
        state_cache={
            "hero": {"fatigue": 20},
            "ghost_entity": {"fatigue": 15},
        },
        mod_deltas={("hero", "fatigue"): 20.0},
        mutations=[],
    )
    on_after_step(ctx)
    with get_connection(db_path) as conn:
        batch.commit_all(conn, save_id="s1", turn_id=1)

    from mods.core.stat_dynamics.modifiers import modifiers_at

    with get_connection(db_path) as conn:
        mods = modifiers_at(conn, "s1", 1)
    hero_mods = mods.get("hero", []) if isinstance(mods, dict) else mods
    total_delta = sum(float(m.get("delta", 0.0)) for m in hero_mods if m.get("stat_key") == "fatigue")
    assert total_delta <= 20.0 + 1e-6, f"Double-counted modifier delta: {total_delta}"


def test_a_modifier_is_not_written_into_the_value_it_changes(tmp_path: Path) -> None:
    """The tick starts from the value without its modifiers: 100 shown, of which 60 of
    modifier, heals from 40, not from 100."""
    from types import SimpleNamespace

    from axiom.schema import create_universe_db, get_connection
    from axiom.turn_batch import TurnWriteBatch
    from mods.core.stat_dynamics.main import on_arbitrate_stats

    db_path = str(tmp_path / "tick.db")
    create_universe_db(db_path)
    with get_connection(db_path) as conn:
        conn.execute(
            "INSERT INTO Stat_Definitions (stat_id, name, value_type, parameters) VALUES ('wound', 'Wound', 'numeric', ?);",
            (json.dumps({"min": 0, "max": 100, "temporary": True,
                         "dynamics": {"kind": "heal", "resting": 0, "heal_minutes": 100}}),),
        )
        conn.commit()

    def tick(deltas):
        ctx = SimpleNamespace(
            db_path=db_path, save_id="s1", turn_id=1, elapsed_minutes=50, new_time=50, stat_events=[],
            all_stats={"hero": {"Wound": "100"}}, _modifier_deltas=deltas, write_batch=TurnWriteBatch(), applied_changes=[],
        )
        on_arbitrate_stats(ctx)
        return [float(e[4]["value"]) for e in ctx.write_batch.events if e[2] == "stat_set"]

    whole, base = tick({}), tick({"hero": {"Wound": 60.0}})
    assert whole and base and base[0] < 40 < whole[0]


def test_lot8_c4_web_path_confinement(tmp_path: Path) -> None:
    """C4: main_web.py rejects paths outside universes / saves directories with HTTP 403."""
    import axiom.paths
    from mods.axiom.ui.web import server as main_web

    axiom.paths.configure(config_dir=tmp_path / "cfg", data_dir=tmp_path / "data")
    try:
        outside_file = tmp_path / "secret.txt"
        outside_file.write_text("top-secret", encoding="utf-8")

        sent: list[tuple[int, object]] = []
        h = main_web.AxiomWebHandler.__new__(main_web.AxiomWebHandler)
        h.send_json = lambda data, code=200: sent.append((code, data))
        h.send_error_json = lambda code, msg: sent.append((code, msg))

        # 1. GET /api/creator/file outside universes dir -> 403
        sent.clear()
        h.handle_api_get("/api/creator/file", f"universe={tmp_path}&rel_path=secret.txt")
        assert sent and sent[0][0] == 403, f"Expected 403 for creator/file GET, got {sent}"

        # 2. POST /api/universes/delete outside universes dir -> 403
        sent.clear()
        h.handle_api_post("/api/universes/delete", {"path": str(outside_file)})
        assert sent and sent[0][0] == 403, f"Expected 403 for universes/delete, got {sent}"

        # 3. POST /api/universes/export outside universes dir -> 403
        sent.clear()
        h.handle_api_post("/api/universes/export", {"universe_path": str(outside_file)})
        assert sent and sent[0][0] == 403, f"Expected 403 for universes/export, got {sent}"

        # 4. GET /api/saves/state with db outside saves/universes -> 403
        sent.clear()
        h.handle_api_get("/api/saves/state", f"save_id=s1&db={outside_file}")
        assert sent and sent[0][0] == 403, f"Expected 403 for saves/state db escape, got {sent}"
    finally:
        axiom.paths.reset()


def test_lot8_c5_unpack_save_path_traversal_and_tmp_cleanup(tmp_path: Path) -> None:
    """C5: unpack_save rejects malicious save_id traversal and leaves no save_tmp_*.db behind."""
    import axiom.paths
    from axiom.savestore import SaveStoreError, unpack_save
    from axiom.schema import create_universe_db

    axiom.paths.configure(config_dir=tmp_path / "cfg", data_dir=tmp_path / "data")
    try:
        uni_db = tmp_path / "data" / "universes" / "World.db"
        uni_db.parent.mkdir(parents=True, exist_ok=True)
        create_universe_db(str(uni_db))

        bad_archive = tmp_path / "evil.axiomsave"
        inner_db = tmp_path / "inner.db"
        create_universe_db(str(inner_db))
        with zipfile.ZipFile(bad_archive, "w") as zf:
            zf.writestr("manifest.toml", 'save_id = "../../pwned"\nuniverse_key = ""\n')
            zf.write(inner_db, "save.db")

        failed = False
        try:
            unpack_save(bad_archive, uni_db)
        except SaveStoreError as exc:
            failed = "unsafe save_id" in str(exc).lower()
        assert failed, "Expected SaveStoreError rejecting path-traversal save_id"

        leftovers = list((tmp_path / "data").rglob("save_tmp_*.db"))
        assert leftovers == [], f"Found leaked temp DB files: {leftovers}"
    finally:
        axiom.paths.reset()


def test_lot8_c6_db_tasks_preserves_stat_type_links_and_lore_keywords(tmp_path: Path) -> None:
    """C6: LoadFullUniverseTask loads Lore_Book.keywords and SaveFullUniverseTask preserves
    Stat_Type_Links and Lore_Book.keywords across save."""
    from axiom.schema import create_universe_db, get_connection
    from workers.db_tasks import LoadFullUniverseTask, SaveFullUniverseTask

    db_path = str(tmp_path / "c6.db")
    create_universe_db(db_path)
    with get_connection(db_path) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO Entity_Types (type_id, name, role) "
            "VALUES ('hero_type', 'Hero Type', 'player');"
        )
        conn.execute(
            "INSERT INTO Stat_Definitions (stat_id, name, value_type) VALUES ('hp', 'HP', 'numeric');"
        )
        conn.execute(
            "INSERT INTO Stat_Type_Links (stat_id, type_id) VALUES ('hp', 'hero_type');"
        )
        conn.execute(
            "INSERT INTO Lore_Book (entry_id, category, name, keywords, content) "
            "VALUES ('l1', 'location', 'Old Ruins', 'ruins,ancient', 'Ancient stones.');"
        )
        conn.commit()

    entities, rules, lore_list, meta, stat_defs, scheduled, story_setup, _hist, _max_tid, locations, connections, _diff = (
        LoadFullUniverseTask(db_path).execute()
    )
    assert any(l.get("entry_id") == "l1" and l.get("keywords") == "ruins,ancient" for l in lore_list), lore_list

    SaveFullUniverseTask(
        db_path,
        entities,
        rules,
        meta,
        lore_list,
        stat_definitions=stat_defs,
        scheduled_events=scheduled,
        story_setup=story_setup,
        locations=locations,
        connections=connections,
    ).execute()

    with get_connection(db_path) as conn:
        link = conn.execute(
            "SELECT * FROM Stat_Type_Links WHERE stat_id = 'hp' AND type_id = 'hero_type';"
        ).fetchone()
        assert link is not None, "Stat_Type_Links row was wiped by SaveFullUniverseTask!"
        kw = conn.execute("SELECT keywords FROM Lore_Book WHERE entry_id = 'l1';").fetchone()
        assert kw is not None and kw["keywords"] == "ruins,ancient", "Lore_Book.keywords was wiped!"


def test_lot8_c7_axiom_turn_output_fields_instruction_and_description() -> None:
    """C7: axiom.turn supports both `instruction` and `description` in output_fields."""
    from axiom.kernel.context import ModContext
    from axiom.kernel.registry import KernelRegistry
    from mods.axiom.turn.main import build_dynamic_tool_call_schema

    reg = KernelRegistry(activate=False)
    ctx = ModContext("test.mod", reg)
    ctx.contribute_slot(
        "axiom.turn:output_fields",
        {"name": "thirst", "schema": 0, "instruction": "Thirst meter (0-100)."},
    )
    ctx.contribute_slot(
        "axiom.turn:output_fields",
        {"name": "hunger", "schema": 0, "description": "Hunger meter (0-100)."},
    )
    prompt = build_dynamic_tool_call_schema(ctx)
    assert "Thirst meter (0-100)." in prompt
    assert "Hunger meter (0-100)." in prompt


# ── Lot 9: Kernel, Patcher, Resolver, Manifest, Persistence ──────────────────


def test_lot9_patcher_suspended_records_honored() -> None:
    """Patcher skips BEFORE, AFTER, and AROUND records when they are in _SUSPENDED_RECORDS."""
    from axiom.kernel import patcher

    target_key = f"{__name__}:_lot9_sample_fn"

    @patcher.patchable(target_key)
    def _lot9_sample_fn(x: int) -> int:
        return x * 2

    mod = sys.modules[__name__]
    setattr(mod, "_lot9_sample_fn", _lot9_sample_fn)

    calls: list[str] = []

    def before_cb(*_a, **_kw):
        calls.append("before")

    def after_cb(res, *_a, **_kw):
        calls.append("after")
        return res + 1

    def around_cb(orig, x):
        calls.append("around")
        return orig(x) + 10

    rec_b = patcher.register_patch("test.p", target_key, "before", before_cb)
    rec_a = patcher.register_patch("test.p", target_key, "after", after_cb)
    rec_r = patcher.register_patch("test.p", target_key, "around", around_cb)
    try:
        # Active: around (+10) -> after (+1) on 3*2=6 => 17
        assert mod._lot9_sample_fn(3) == 17
        assert set(calls) == {"before", "after", "around"}

        # Suspend all three records: original function must run cleanly (3*2=6) with zero callbacks
        calls.clear()
        patcher._SUSPENDED_RECORDS.update({rec_b, rec_a, rec_r})
        try:
            assert mod._lot9_sample_fn(3) == 6
            assert calls == [], f"Suspended patch callbacks fired: {calls}"
        finally:
            patcher._SUSPENDED_RECORDS.difference_update({rec_b, rec_a, rec_r})
    finally:
        patcher.remove_patches_by_mod("test.p")
        if hasattr(mod, "_lot9_sample_fn"):
            delattr(mod, "_lot9_sample_fn")


def test_lot9_manifest_resolver_dependencies_and_mods_alias(tmp_path: Path) -> None:
    """Manifest strictness, resolver virtual provides & dedup, PEP 508 markers, MOD.TOML case, mods alias."""
    from axiom.kernel.dependencies import check_mod_python_dependencies
    from axiom.kernel.loader import _extract_archive
    from axiom.kernel.manifest import ManifestError, load_manifest_from_archive, parse_manifest_string
    from axiom.kernel.resolver import compute_exclusive_conflicts, resolve_load_order

    # 1. Manifest rejects bool/float axiom_api
    for bad_api in ("true", "1.5"):
        rejected = False
        try:
            parse_manifest_string(
                f'[mod]\nid = "comm.bad"\nname = "Bad"\nversion = "1.0.0"\n'
                f'axiom_api = {bad_api}\nentry = "main.py"\nauthor = "T"\n'
            )
        except ManifestError:
            rejected = True
        assert rejected, f"Expected ManifestError for axiom_api = {bad_api}"

    # 2. Manifest rejects SQL injection in custom.table
    rejected_tbl = False
    try:
        parse_manifest_string(
            '[mod]\nid = "comm.sql"\nname = "Sql"\nversion = "1.0.0"\n'
            'axiom_api = 1\nentry = "main.py"\nauthor = "T"\n'
            '[storage]\nstrategy = "custom"\ntable = "Users; DROP TABLE Entities"\n'
        )
    except ManifestError:
        rejected_tbl = True
    assert rejected_tbl, "Expected ManifestError for invalid SQL table identifier"

    # 3. Resolver filters virtual provides by version_spec (no false dependency edge)
    m_old = parse_manifest_string(
        '[mod]\nid = "comm.old"\nname = "Old"\nversion = "1.0.0"\naxiom_api = 1\n'
        'entry = "main.py"\nauthor = "T"\n[ordering]\nprovides = ["virt.api"]\n'
    )
    m_new = parse_manifest_string(
        '[mod]\nid = "comm.new"\nname = "New"\nversion = "2.0.0"\naxiom_api = 1\n'
        'entry = "main.py"\nauthor = "T"\n[ordering]\nprovides = ["virt.api"]\n'
    )
    m_consumer = parse_manifest_string(
        '[mod]\nid = "comm.use"\nname = "Use"\nversion = "1.0.0"\naxiom_api = 1\n'
        'entry = "main.py"\nauthor = "T"\n[dependencies]\n"virt.api" = ">=2.0.0"\n'
    )
    report = resolve_load_order({"comm.old": m_old, "comm.new": m_new, "comm.use": m_consumer})
    ids = list(report.load_order)
    assert ids.index("comm.new") < ids.index("comm.use")

    # 4. compute_exclusive_conflicts deduplicates mod_id
    m_dup = parse_manifest_string(
        '[mod]\nid = "comm.dup"\nname = "Dup"\nversion = "1.0.0"\naxiom_api = 1\n'
        'entry = "main.py"\nauthor = "T"\n'
        '[provides_slots]\n"comm.dup:only" = "exclusive"\n'
        '[contributes]\nslots = ["comm.dup:only", "comm.dup:only"]\n'
    )
    conflicts = compute_exclusive_conflicts({"comm.dup": m_dup}, ["comm.dup"])
    assert conflicts == [], f"Duplicate self slot should not report conflict: {conflicts}"

    # 5. PEP 508 environment marker skipped when false
    missing = check_mod_python_dependencies(['nonexistent_pkg_xyz>=9.9; python_version < "2.0"'])
    assert missing == [], f"Expected false PEP 508 marker to be skipped, got {missing}"

    # 6. Case-insensitive MOD.TOML normalized on archive extraction
    ax = tmp_path / "upper.axmod"
    with zipfile.ZipFile(ax, "w") as zf:
        zf.writestr(
            "MOD.TOML",
            '[mod]\nid = "comm.upper"\nname = "Upper"\nversion = "1.0.0"\n'
            'axiom_api = 1\nentry = "main.py"\nauthor = "T"\n',
        )
        zf.writestr("main.py", "def init(ctx):\n    pass\n")
    man = load_manifest_from_archive(ax)
    extracted = _extract_archive(ax, man)
    assert (extracted / "mod.toml").is_file()

    # 7. Underscored mod alias resolution (`mods.axiom.living_memory`)
    lm_pkg = importlib.import_module("mods.axiom.living_memory")
    assert lm_pkg is not None


def test_lot9_registry_kv_scaffold_and_store_hardening(tmp_path: Path) -> None:
    """Non-activating registry, reversible service stack, kv_store read-only safety, scaffold escaping, store file:// guard."""
    from axiom.kernel.context import ModContext
    from axiom.kernel.kv_store import ModStore
    from axiom.kernel.registry import KernelRegistry, get_active_registry
    from axiom.kernel.scaffold import scaffold_mod
    from axiom.kernel.store import StoreError, _download_file, safe_extract_zip

    # 1. KernelRegistry(activate=False) does not clobber global active registry
    before_reg = get_active_registry()
    isolated = KernelRegistry(activate=False)
    assert get_active_registry() is before_reg

    # 2. Reversible service stack on cleanup
    c1 = ModContext("m1", isolated)
    c2 = ModContext("m2", isolated)
    c1.register_service("svc", "v1")
    c2.register_service("svc", "v2")
    assert isolated.get_service("svc") == "v2"
    c2.cleanup()
    assert isolated.get_service("svc") == "v1"

    # 3. ModStore.get_at on DB without Mod_KV does NOT create Mod_KV table
    empty_db = str(tmp_path / "no_kv.db")
    sqlite3.connect(empty_db).close()

    store = ModStore("m1")
    assert store.get_at(empty_db, "s1", "k", default="fallback") == "fallback"
    conn = sqlite3.connect(empty_db)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table';").fetchall()}
    conn.close()
    assert "Mod_KV" not in tables, "ModStore.get unexpectedly created Mod_KV DDL on read!"

    # 4. scaffold_mod produces valid TOML even with quotes/backslashes in author/description
    scaff_dir = scaffold_mod(
        "comm.quote_test",
        mod_type="hook",
        target_dir=tmp_path,
        author='O"Author',
        description='Mod "Quoted" \\ Desc',
    )
    parsed = tomllib.loads((scaff_dir / "mod.toml").read_text(encoding="utf-8"))
    assert parsed["mod"]["author"] == 'O"Author'
    assert parsed["mod"]["description"] == 'Mod "Quoted" \\ Desc'

    # 5. Store blocks file:// download URL when allow_local=False (remote index)
    blocked = False
    try:
        _download_file("file:///etc/passwd", tmp_path / "dl.axmod", allow_local=False)
    except StoreError:
        blocked = True
    assert blocked, "Remote HTTPS index must not allow file:// download URLs"

    # 6. safe_extract_zip rejects Windows-style backslash traversal
    bad_zip = tmp_path / "bslash.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("..\\evil.txt", "pwn")
    blocked_zip = False
    try:
        safe_extract_zip(bad_zip, tmp_path / "out_dir")
    except StoreError:
        blocked_zip = True
    assert blocked_zip, "safe_extract_zip must reject backslash traversal"


def test_lot9_persistence_decompile_config_and_regenerate(tmp_path: Path) -> None:
    """apply_correction turn 0, rebuild_state_cache aliases, validate_integrity active filter,
    decompile runtime/container metadata, config deepcopy, regenerate JSON fence strip."""
    import axiom.paths
    from axiom.config import AppConfig, load_config, save_config
    from axiom.decompile import decompile_universe
    from axiom.events import EventSourcer
    from mods.axiom.turn.regenerate import strip_json_block
    from axiom.saves import apply_correction
    from axiom.schema import create_universe_db, get_connection

    axiom.paths.configure(config_dir=tmp_path / "cfg", data_dir=tmp_path / "data")
    try:
        # 1. Config cache returns defensive deep copy
        cfg = AppConfig()
        cfg.mod_settings["test.mod"] = {"flag": True}
        save_config(cfg)
        c1 = load_config()
        c1.mod_settings["test.mod"]["flag"] = False
        c2 = load_config()
        assert c2.mod_settings["test.mod"]["flag"] is True, "load_config leaked mutable cached dict!"

        # 2. Universe DB for events, validate_integrity, apply_correction & decompile
        db_path = str(tmp_path / "world.db")
        create_universe_db(db_path)
        with get_connection(db_path) as conn:
            conn.execute(
                "INSERT INTO Entities (entity_id, entity_type, name, description, is_active, origin) "
                "VALUES ('hero', 'player', 'Hero', 'Player', 1, 'definition');"
            )
            conn.execute(
                "INSERT INTO Entities (entity_id, entity_type, name, description, is_active, origin) "
                "VALUES ('inactive_npc', 'npc', 'Ghost', 'Inactive', 0, 'definition');"
            )
            conn.execute(
                "INSERT INTO Entities (entity_id, entity_type, name, description, is_active, origin) "
                "VALUES ('emergent_npc', 'npc', 'Emergent', 'Runtime', 1, 'runtime');"
            )
            conn.execute(
                "INSERT INTO Item_Definitions (item_id, name, description, is_container, capacity) "
                "VALUES ('pack', 'Backpack', 'Leather pack', 1, 12);"
            )
            conn.execute(
                "INSERT INTO Saves (save_id, player_name, difficulty, last_updated) "
                "VALUES ('s1', 'Hero', 'Normal', '2026-01-01T00:00:00Z');"
            )
            conn.commit()

        # apply_correction at turn 0 must succeed (force_full snapshot)
        apply_correction(db_path, "s1", {"entities": {"hero": {"hp": 100}}})

        # validate_integrity ignores inactive entity
        es = EventSourcer(db_path)
        es.rebuild_state_cache("s1")
        _ok, diffs = es.validate_integrity("s1")
        assert "inactive_npc" not in diffs, diffs

        # decompile excludes runtime entity and exports container metadata
        out_dir = tmp_path / "decompiled"
        decompile_universe(db_path, out_dir)
        assert not (out_dir / "entities" / "emergent_npc.toml").exists(), "Runtime entity leaked into decompile!"
        all_toml = "\n".join(p.read_text(encoding="utf-8") for p in out_dir.rglob("*.toml"))
        assert "is_container = true" in all_toml and "capacity = 12" in all_toml

        # 3. regenerate strip_json_block removes earliest fenced JSON cleanly
        raw = 'The door opens.\n```json\n{"state_changes": []}\n```\nTrailing note.'
        stripped = strip_json_block(raw)
        assert '{"state_changes": []}' not in stripped
        assert "The door opens." in stripped
    finally:
        axiom.paths.reset()


# ── Lot 10: Official Mods, Gemini, Web & Qt Guards ──────────────────────────


def test_lot10_mods_gemini_illustrations_inventory_world_time_and_loader(tmp_path: Path) -> None:
    """Gemini trailing system flush, ComfyUI negative prompt preserved, world rule cascade,
    time CalendarConfig zero-guard, living_memory rollback, cancel_next_launch."""
    from axiom.backends.gemini import GeminiClient
    from axiom.kernel.loader import (
        ModLoadState,
        ModStatus,
        ModpackPlan,
        STATE_ACTIVE,
        STATE_DISABLED,
        STATE_NEXT_LAUNCH,
        cancel_disable_next_launch,
    )
    from axiom.kernel.registry import KernelRegistry
    from axiom.config import AppConfig
    from mods.axiom.illustrations.image_generator import ImageGenerator
    from mods.axiom.living_memory.observations import rollback_observations
    from mods.axiom.time.time_system import CalendarConfig, TimeSystem
    from mods.axiom.world.main import RulesEngine

    # 1. GeminiClient._translate_messages flushes trailing system injections
    sys_inst, contents = GeminiClient._translate_messages(
        [
            {"role": "system", "content": "Base sys"},
            {"role": "user", "content": "Hello"},
            {"role": "system", "content": "Trailing directive"},
        ]
    )
    assert "Base sys" in sys_inst
    all_parts_text = " ".join(
        p.get("text", "") if isinstance(p, dict) else getattr(p, "text", "")
        for c in contents
        for p in (c.get("parts", []) if isinstance(c, dict) else getattr(c, "parts", []))
    )
    assert "Trailing directive" in all_parts_text, f"Trailing system message dropped: {all_parts_text}"

    # 2. ComfyUI workflow injection keeps negative prompt untouched when positive placeholder replaced
    wf_path = tmp_path / "wf.json"
    wf_path.write_text(
        json.dumps(
            {
                "1": {"class_type": "CLIPTextEncode", "inputs": {"text": "{prompt}"}},
                "2": {"class_type": "CLIPTextEncode", "inputs": {"text": "blurry, watermark"}},
            }
        ),
        encoding="utf-8",
    )
    img_cfg = AppConfig()
    img_cfg.image_comfyui_workflow = str(wf_path)
    gen = ImageGenerator(img_cfg)
    injected = gen._load_comfyui_workflow("A sunlit castle")
    assert injected["1"]["inputs"]["text"] == "A sunlit castle"
    assert injected["2"]["inputs"]["text"] == "blurry, watermark"

    # 3. CalendarConfig with minutes_per_year <= 0 does not divide by zero
    cal = CalendarConfig(minutes_per_hour=60, hours_per_day=24, days_per_month=[], month_names=[])
    formatted = TimeSystem(cal).get_time_string(120)
    assert isinstance(formatted, str) and len(formatted) > 0

    # 4. RulesEngine case-insensitive stat key resolution in evaluate + apply_actions
    rules = [
        {
            "rule_id": "r1",
            "target_entity": "hero",
            "priority": 10,
            "conditions": {"stat": "hp", "comparator": "<=", "value": 10},
            "actions": [{"type": "stat_change", "stat": "hp", "delta": 5}],
        }
    ]
    engine = RulesEngine(rules)
    assert engine.evaluate("hero", {"HP": "50"}) == [], "HP=50 must NOT fire hp <= 10!"
    actions = engine.evaluate("hero", {"HP": "10"})
    assert actions, "Expected RulesEngine to match case-insensitive stat key 'hp' vs 'HP'"
    updated = engine.apply_actions(actions, {"HP": "10"})
    assert float(updated["HP"]) == 15.0 and "hp" not in updated, f"Expected HP updated to 15.0 without splitting key, got {updated}"

    # 5. rollback_observations trims future history entries
    obs_db = str(tmp_path / "obs.db")
    from axiom.schema import create_universe_db, get_connection
    from mods.axiom.living_memory.tables import ensure_observations_table

    create_universe_db(obs_db)
    with get_connection(obs_db) as conn:
        ensure_observations_table(conn)
        conn.execute(
            "INSERT INTO Saves (save_id, player_name, difficulty, last_updated) "
            "VALUES ('s1', 'Hero', 'Normal', '2026-01-01T00:00:00Z');"
        )
        sources = json.dumps([{"fact_id": 1, "turn_id": 1}])
        hist = json.dumps(
            [
                {"turn": 1, "statement": "Early belief"},
                {"turn": 3, "statement": "Future belief"},
            ]
        )
        conn.execute(
            "INSERT INTO Observations (save_id, subject, statement, sources, created_turn_id, updated_turn_id, history) "
            "VALUES ('s1', 'npc1', 'Future belief', ?, 1, 3, ?);",
            (sources, hist),
        )
        conn.commit()
    with get_connection(obs_db) as conn:
        rollback_observations(conn, "s1", target_turn_id=1)
        conn.commit()
        row = conn.execute("SELECT history FROM Observations WHERE save_id = 's1';").fetchone()
        assert row is not None
        parsed_hist = json.loads(row["history"])
        assert len(parsed_hist) == 1 and parsed_hist[0]["turn"] == 1, f"Future history leaked: {parsed_hist}"

    # 6. ModLoadState.cancel_next_launch & cancel_disable_next_launch
    from axiom.kernel.context import ModContext

    reg_st = KernelRegistry(activate=False)
    st = ModLoadState(reg_st, ModpackPlan())
    st.statuses["m.not_loaded"] = ModStatus("m.not_loaded", STATE_NEXT_LAUNCH, reason="pending")
    assert st.cancel_next_launch("m.not_loaded") is False

    st.statuses["m.on"] = ModStatus("m.on", STATE_NEXT_LAUNCH, reason="pending disable")
    st.contexts["m.on"] = ModContext("m.on", reg_st)
    assert st.cancel_next_launch("m.on") is True
    assert st.statuses["m.on"].state == STATE_ACTIVE

    # Module helper cancel_disable_next_launch also restores STATE_ACTIVE
    st.statuses["m.on"].state = STATE_NEXT_LAUNCH
    reg_st.load_state = st
    assert cancel_disable_next_launch("m.on", registry=reg_st) is True
    assert st.statuses["m.on"].state == STATE_ACTIVE


def test_lot10_web_and_qt_guards(tmp_path: Path) -> None:
    """Web 404 on unknown mod toggle, 400 on turn_id <= 0 edit-message; Qt SettingsDialog cloud mode preserved."""
    import axiom.paths
    from mods.axiom.ui.web import server as main_web
    from axiom.config import AppConfig

    axiom.paths.configure(config_dir=tmp_path / "cfg", data_dir=tmp_path / "data")
    try:
        sent: list[tuple[int, object]] = []
        h = main_web.AxiomWebHandler.__new__(main_web.AxiomWebHandler)
        h.send_json = lambda data, code=200: sent.append((code, data))
        h.send_error_json = lambda code, msg: sent.append((code, msg))

        # 1. Unknown mod_id -> HTTP 404
        sent.clear()
        h.handle_api_post("/api/mods/toggle", {"mod_id": "nonexistent.mod.xyz", "enabled": True})
        assert sent and sent[0][0] == 404, f"Expected 404 for unknown mod_id, got {sent}"

        # 2. edit-message with turn_id <= 0 -> HTTP 400
        class _FakeSess:
            _db_path = str(tmp_path / "dummy.db")
            save_id = "s1"

        prev_sess = main_web.ACTIVE_SESSION
        main_web.ACTIVE_SESSION = _FakeSess()
        try:
            sent.clear()
            h.handle_api_post(
                "/api/session/edit-message",
                {"event_type": "user_input", "turn_id": 0, "new_text": "bad"},
            )
            assert sent and sent[0][0] == 400, f"Expected 400 for turn_id <= 0, got {sent}"
        finally:
            main_web.ACTIVE_SESSION = prev_sess

        # 3. Qt SettingsDialog preserves cloud provider selection cleanly
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance() or QApplication([])
        assert app is not None
        from mods.axiom.ui.qt.ui.settings_dialog import SettingsDialog

        cfg = AppConfig()
        cfg.llm_backend = "gemini"
        from axiom.kernel.loader import get_kernel_registry
        get_kernel_registry(AppConfig())
        dlg = SettingsDialog(cfg)
        try:
            assert dlg._tabs.currentWidget() is dlg.mod_tab("cloud_llm")
            dlg._tabs.setCurrentWidget(dlg._univ_params_widget)
            assert dlg.collect_config().llm_backend == "gemini"
            dlg._tabs.setCurrentWidget(dlg.mod_tab("universal_llm"))
            assert dlg.collect_config().llm_backend == "gemini"
            dlg.mod_tab("universal_llm")._in_use.click()
            assert dlg.collect_config().llm_backend == "universal"
        finally:
            dlg.close()
    finally:
        axiom.paths.reset()


if __name__ == "__main__":
    tests = [
        test_lot8_c1_nested_conn_commit_and_turn_batch_post_commit,
        test_lot8_c2_c3_stat_dynamics_modifier_no_double_count_and_fk,
        test_lot8_c4_web_path_confinement,
        test_lot8_c5_unpack_save_path_traversal_and_tmp_cleanup,
        test_lot8_c6_db_tasks_preserves_stat_type_links_and_lore_keywords,
        test_lot8_c7_axiom_turn_output_fields_instruction_and_description,
        test_lot9_patcher_suspended_records_honored,
        test_lot9_manifest_resolver_dependencies_and_mods_alias,
        test_lot9_registry_kv_scaffold_and_store_hardening,
        test_lot9_persistence_decompile_config_and_regenerate,
        test_lot10_mods_gemini_illustrations_inventory_world_time_and_loader,
        test_lot10_web_and_qt_guards,
    ]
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
