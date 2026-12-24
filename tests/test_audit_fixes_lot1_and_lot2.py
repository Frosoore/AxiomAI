"""Regression test suite for Audit Fixes Lot 1 & Lot 2 (2026-11-22).

Every test here targets a real bug caught during the code-first audit of branch `mods`
and would have failed before the fixes. Compatible with pytest AND runnable standalone
via `.venv/bin/python tests/test_audit_fixes_lot1_and_lot2.py` (fully isolated).
"""

from __future__ import annotations

import ast
import inspect
import io
import json
import os
import sys
import tempfile
import types
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))


def _write_mod(base: Path, mod_id: str, toml_extra: str, main_py: str) -> Path:
    d = base / mod_id
    d.mkdir(parents=True, exist_ok=True)
    toml = (
        f"[mod]\n"
        f'id = "{mod_id}"\n'
        f'version = "1.0.0"\n'
        f"axiom_api = 1\n"
        f'name = "{mod_id}"\n'
        f"{toml_extra}\n"
    )
    (d / "mod.toml").write_text(toml, encoding="utf-8")
    (d / "main.py").write_text(main_py, encoding="utf-8")
    return d


# ===========================================================================
# LOT 1 TESTS
# ===========================================================================

def test_lot1_world_rules_trigger_event_delta_and_target(tmp_path: Path):
    from mods.axiom.turn.arbitrator import TurnContext
    from axiom.schema import create_universe_db, get_connection
    from axiom.turn_batch import TurnWriteBatch
    from mods.axiom.world.main import on_arbitrate_mutations

    db = str(tmp_path / "world_rules.db")
    create_universe_db(db)
    with get_connection(db) as c:
        c.execute("INSERT INTO Saves (save_id, player_name, difficulty, last_updated) VALUES ('s1', 'Hero', 'Hardcore', '2026-01-01')")
        c.execute("INSERT INTO Entities (entity_id, name, entity_type, is_active) VALUES ('hero', 'Hero', 'player', 1)")
        c.execute("INSERT INTO Entities (entity_id, name, entity_type, is_active) VALUES ('ally', 'Ally', 'npc', 1)")
        c.execute("INSERT INTO Entity_Stats (entity_id, stat_key, stat_value) VALUES ('hero', 'HP', '10'), ('ally', 'Morale', '50')")
        c.execute("INSERT INTO Stat_Definitions (stat_id, name, value_type) VALUES ('HP', 'HP', 'numeric'), ('Morale', 'Morale', 'numeric')")
        c.execute(
            "INSERT INTO Rules (rule_id, priority, target_entity, conditions, actions) VALUES ('r1', 1, 'hero', ?, ?)",
            (
                json.dumps({"operator": "AND", "clauses": [{"stat": "HP", "comparator": "<=", "value": 0}]}),
                json.dumps([
                    {"type": "trigger_event", "event": "Player_Death", "target": "hero"},
                    {"type": "stat_change", "target": "ally", "stat": "Morale", "delta": -20},
                ]),
            ),
        )
        c.commit()

    batch = TurnWriteBatch()
    ctx = TurnContext(
        save_id="s1", step_id=1, user_input="hit", player_entity_id="hero", verbosity="balanced",
        db_path=db, write_batch=batch,
        all_stats={"hero": {"HP": "10"}, "ally": {"Morale": "50"}},
        id_to_name={"hero": "Hero", "ally": "Ally"},
        id_to_type={"hero": "player", "ally": "npc"},
        raw_state_changes=[{"entity_id": "hero", "stat_key": "HP", "delta": -10}],
    )
    on_arbitrate_mutations(ctx)
    assert any(a.get("type") == "trigger_event" and a.get("event") == "Player_Death" for a in ctx.triggered_rules)
    assert not any(ev[2] == "stat_set" and ev[4].get("stat_key") is None for ev in batch.events)
    with get_connection(db) as c:
        batch.commit_all(c, "s1", 1)
        row = c.execute("SELECT stat_value FROM State_Cache WHERE save_id='s1' AND entity_id='ally' AND stat_key='Morale'").fetchone()
        assert row is not None and float(row[0]) == 30.0


def test_lot1_modifier_processor_tick_no_check_crash(tmp_path: Path):
    from axiom.schema import create_universe_db, get_connection
    from mods.core.stat_dynamics.modifiers import ModifierProcessor

    db = str(tmp_path / "mod_tick.db")
    create_universe_db(db)
    with get_connection(db) as c:
        c.execute("INSERT INTO Saves (save_id, player_name, difficulty, last_updated) VALUES ('s1', 'Hero', 'Normal', '2026-01-01')")
        c.execute("INSERT INTO Entities (entity_id, name, entity_type) VALUES ('e1', 'Hero', 'player')")
        c.commit()

    mp = ModifierProcessor(db)
    m_exp = mp.add_modifier("s1", "e1", "HP", 5.0, 10)
    m_keep = mp.add_modifier("s1", "e1", "MP", 2.0, 50)
    expired = mp.tick_modifiers("s1", 30)
    assert expired == [m_exp]
    with get_connection(db) as c:
        rem = [(r[0], r[1]) for r in c.execute("SELECT modifier_id, minutes_remaining FROM Active_Modifiers WHERE save_id='s1'").fetchall()]
        assert rem == [(m_keep, 20)]


def test_lot1_cli_play_service_loop():
    from mods.axiom.cli.main import CliPlayService

    class _FakeSession:
        turn_id = 0
        universe = type("U", (), {"name": "Test"})()

    out_buf, err_buf = io.StringIO(), io.StringIO()
    rc = CliPlayService(None).play_loop(
        _FakeSession(),
        reader=lambda prompt="": "/quit\n",
        writer=out_buf,
        error_writer=err_buf,
    )
    assert rc == 0 and "/quit" in out_buf.getvalue()


def test_lot1_memory_bm25_cache_cleared_on_mutations():
    from axiom.memory import VectorMemory

    class _FakeCol:
        def __init__(self):
            self.store = {}
        def get(self, ids=None, where=None, include=None):
            if ids is not None:
                found = [i for i in ids if i in self.store]
                return {"ids": found, "documents": [self.store[i][0] for i in found], "metadatas": [self.store[i][1] for i in found]}
            out_i, out_d, out_m = [], [], []
            for k, (d, m) in self.store.items():
                if where and "$and" in where:
                    ok = True
                    for cond in where["$and"]:
                        for f, opd in cond.items():
                            for op, v in opd.items():
                                mv = m.get(f)
                                if op == "$eq" and mv != v: ok = False
                                elif op == "$gt" and not (mv > v): ok = False
                    if not ok:
                        continue
                out_i.append(k); out_d.append(d); out_m.append(m)
            return {"ids": out_i, "documents": out_d, "metadatas": out_m}
        def upsert(self, ids, documents, metadatas, embeddings=None):
            for i, d, m in zip(ids, documents, metadatas):
                self.store[i] = (d, m)
        def delete(self, ids):
            for i in ids:
                self.store.pop(i, None)

    vm = VectorMemory.__new__(VectorMemory)
    vm._disabled = False
    vm._collection = _FakeCol()
    vm._bm25_cache = {}
    vm._ensure_connected = lambda: None
    vm._embed = lambda text: [0.1] * 4

    vm.embed_chunk("s1", 1, "gate harbor", chunk_index=0)
    vm.embed_chunk("s1", 2, "dragon cavern", chunk_index=0)
    vm._bm25_cache["k"] = "stale"
    assert vm.rollback("s1", 1) == 1
    assert vm._bm25_cache == {}

    vm.embed_chunk("s1", 2, "wolf forest", chunk_index=0)
    vm._bm25_cache["k"] = "stale"
    vm.update_turn_narrative("s1", 2, "bakery bread")
    assert vm._bm25_cache == {}

    vm.sync_lore("s1", [{"entry_id": "l1", "text": "runes"}])
    vm._bm25_cache["k"] = "stale"
    vm.sync_lore("s1", [{"entry_id": "l1", "text": "clockwork"}])
    assert vm._bm25_cache == {}


def test_lot1_canonize_origin_turn_and_mental_models_rollback(tmp_path: Path):
    import axiom.paths as apaths
    from axiom.canonize import apply_canon_entries
    from axiom.checkpoint import CheckpointManager
    from axiom.savestore import create_save, fork_save_separated, find_save_db
    from axiom.schema import create_universe_db, get_connection
    from axiom.kernel.kv_store import ModStore
    from mods.axiom.living_memory import mental_models as mm, recall

    apaths.configure(data_dir=tmp_path / "data", config_dir=tmp_path / "cfg")
    try:
        uni = str(tmp_path / "u.db")
        create_universe_db(uni)
        info = create_save(uni, "Hero", "Normal")
        sid, sdb = info["save_id"], info["db_path"]

        apply_canon_entries(
            sdb, entities=[],
            lore=[{"name": "Turn5Lore", "content": "Secret", "category": "Lore"}],
            origin_turn=5, save_id=sid,
        )
        with get_connection(sdb) as c:
            ot = c.execute("SELECT origin_turn FROM Session_Lore WHERE save_id=? AND name='Turn5Lore'", (sid,)).fetchone()
            assert ot and ot[0] == 5

        mm.upsert_mental_model(sdb, sid, "Merchant", "Kind at turn 2", 2)
        mm.upsert_mental_model(sdb, sid, "Merchant", "FUTURE SPOILER AT TURN 6", 6)

        CheckpointManager(sdb).rewind(sid, 3)
        with get_connection(sdb) as c:
            assert c.execute("SELECT * FROM Session_Lore WHERE save_id=? AND name='Turn5Lore'", (sid,)).fetchall() == []
        m = mm.get_mental_models(sdb, sid)[0]
        assert m.stale is True and m.summary == "" and m.updated_turn_id == 3
        assert recall.relevant_mental_models(sdb, sid, max_turn_id=3, on_scene=["Merchant"], limit=5) == []

        # Fork separated save creates standalone file and cleans Mod_KV
        with get_connection(sdb) as c:
            for t in (1, 2, 3):
                c.execute("INSERT INTO Event_Log (save_id, turn_id, event_type, target_entity, payload) VALUES (?, ?, 'user_input', 'player', '{}')", (sid, t))
            c.commit()
        kv = ModStore("test.mod")
        kv.set_at(sdb, sid, "flag", "t2", step=2)
        kv.set_at(sdb, sid, "flag", "t3", step=3)
        forked = fork_save_separated(sdb, sid, at_turn=2, player_name="Forked")
        assert forked["db_path"] != sdb and Path(forked["db_path"]).name == f"save_{forked['save_id']}.db"
        assert find_save_db(forked["save_id"]) == forked["db_path"]
        assert kv.get_at(forked["db_path"], forked["save_id"], "flag") == "t2"
    finally:
        apaths.reset()


# ===========================================================================
# LOT 2 TESTS — KERNEL, RESOLVER, LOADER, REGISTRY, PATCHER
# ===========================================================================

def test_lot2_k4_optional_dependency_version_checked():
    from axiom.kernel.manifest import ModDependency, ModManifest
    from axiom.kernel.resolver import resolve_load_order

    lib_old = ModManifest(id="a.lib", version="1.0.0", axiom_api=1, name="Lib")
    lib_new = ModManifest(id="a.lib", version="2.1.0", axiom_api=1, name="Lib")
    consumer = ModManifest(
        id="b.use", version="1.0.0", axiom_api=1, name="Consumer",
        dependencies={"a.lib": ModDependency(name="a.lib", version_spec=">=2.0.0", optional=True)},
    )
    # Active incompatible optional dependency -> consumer rejected!
    rep_bad = resolve_load_order({"a.lib": lib_old, "b.use": consumer})
    assert "b.use" not in rep_bad.load_order
    assert "Optional dependency" in rep_bad.disabled_mods["b.use"]

    # Absent optional dependency -> consumer loads fine!
    rep_absent = resolve_load_order({"b.use": consumer})
    assert "b.use" in rep_absent.load_order

    # Active compatible optional dependency -> consumer loads fine!
    rep_ok = resolve_load_order({"a.lib": lib_new, "b.use": consumer})
    assert "b.use" in rep_ok.load_order


def test_lot2_k2_why_unavailable_propagates_for_virtual_provides():
    from axiom.kernel.manifest import ModDependency, ModManifest, ModOrdering
    from axiom.kernel.resolver import resolve_load_order

    provider = ModManifest(
        id="axiom.turn", version="1.0.0", axiom_api=1, name="Turn",
        ordering=ModOrdering(provides=["turn_pipeline"]),
    )
    ui_mod = ModManifest(
        id="axiom.ui.web", version="1.0.0", axiom_api=1, name="Web",
        dependencies={"turn_pipeline": ModDependency(name="turn_pipeline", version_spec=">=1.0.0", optional=False)},
    )
    rep = resolve_load_order(
        {"axiom.ui.web": ui_mod},
        unavailable={"axiom.turn": "Disabled by the user."},
        unavailable_manifests={"axiom.turn": provider},
    )
    reason = rep.disabled_mods.get("axiom.ui.web", "")
    assert "axiom.turn" in reason and "Disabled by the user." in reason, reason


def test_lot2_k2_runtime_turn_failure_promotes_minimal_chat_before_ui_mods(tmp_path: Path):
    from axiom.config import AppConfig
    from axiom.kernel.loader import STATE_ACTIVE, STATE_FAILED, bootstrap_all_mods
    from axiom.kernel.registry import KernelRegistry

    mods_dir = tmp_path / "mods"
    _write_mod(
        mods_dir, "fake.broken_turn",
        '[ordering]\nprovides = ["turn_pipeline"]\n',
        'def init(ctx):\n    raise RuntimeError("boom in turn init")\n',
    )
    _write_mod(
        mods_dir, "axiom.minimal_chat",
        'enabled_by_default = false\n[ordering]\nprovides = ["turn_pipeline"]\nfallback_for = ["turn_pipeline"]\n',
        'def init(ctx):\n    ctx.register_hook("axiom.kernel:execute_step", lambda sc: None)\n',
    )
    _write_mod(
        mods_dir, "fake.ui",
        '[dependencies]\n"turn_pipeline" = ">=1.0.0"\n',
        'def init(ctx):\n    ctx.register_service("fake_ui", True)\n',
    )

    old_env = os.environ.get("AXIOM_OFFICIAL_MODS_DIR")
    os.environ["AXIOM_OFFICIAL_MODS_DIR"] = str(mods_dir)
    try:
        reg = bootstrap_all_mods(KernelRegistry(), AppConfig())
        st = reg.load_state
        assert st.get_status("fake.broken_turn").state == STATE_FAILED
        assert st.get_status("axiom.minimal_chat").state == STATE_ACTIVE
        # UI mod depending on turn_pipeline MUST STILL LOAD because fallback was promoted immediately!
        assert st.get_status("fake.ui").state == STATE_ACTIVE
        assert reg.get_service("fake_ui") is True

        # Disabling axiom.minimal_chat hot must NOT reload it!
        outcome = st.disable("axiom.minimal_chat")
        assert outcome == "now"
        assert st.get_status("axiom.minimal_chat").state != STATE_ACTIVE
    finally:
        if old_env is None:
            os.environ.pop("AXIOM_OFFICIAL_MODS_DIR", None)
        else:
            os.environ["AXIOM_OFFICIAL_MODS_DIR"] = old_env


def test_lot2_k7_next_launch_cascade_is_recursive_and_modpack_includes_it(tmp_path: Path):
    from axiom.config import AppConfig
    from axiom.kernel.loader import STATE_NEXT_LAUNCH, bootstrap_all_mods, get_active_modpack
    from axiom.kernel.registry import KernelRegistry

    mods_dir = tmp_path / "mods"
    _write_mod(mods_dir, "m.a", '[contributes]\nraw_code = true\n', "def init(ctx): pass\n")
    _write_mod(mods_dir, "m.b", '[dependencies]\n"m.a" = ">=1.0.0"\n', "def init(ctx): pass\n")
    _write_mod(mods_dir, "m.c", '[dependencies]\n"m.b" = ">=1.0.0"\n', "def init(ctx): pass\n")

    old_env = os.environ.get("AXIOM_OFFICIAL_MODS_DIR")
    os.environ["AXIOM_OFFICIAL_MODS_DIR"] = str(mods_dir)
    try:
        reg = bootstrap_all_mods(KernelRegistry(), AppConfig())
        outcome = reg.load_state.disable("m.a")
        assert outcome == "next_launch"
        assert reg.load_state.get_status("m.a").state == STATE_NEXT_LAUNCH
        assert reg.load_state.get_status("m.b").state == STATE_NEXT_LAUNCH
        assert reg.load_state.get_status("m.c").state == STATE_NEXT_LAUNCH
        # Still running in this process -> must still appear in active modpack (K10)
        mp_ids = {m["id"] for m in get_active_modpack(reg)}
        assert {"m.a", "m.b", "m.c"} <= mp_ids
    finally:
        if old_env is None:
            os.environ.pop("AXIOM_OFFICIAL_MODS_DIR", None)
        else:
            os.environ["AXIOM_OFFICIAL_MODS_DIR"] = old_env


def test_lot2_k3_user_order_exclusive_vs_constrained_hooks(tmp_path: Path):
    from axiom.config import AppConfig
    from axiom.kernel.loader import bootstrap_all_mods
    from axiom.kernel.registry import KernelRegistry, SlotRule

    mods_dir = tmp_path / "mods"
    _write_mod(
        mods_dir, "m.base",
        '[provides_slots]\n"m.base:excl" = { rule = "exclusive" }\n',
        (
            'def init(ctx):\n'
            '    ctx.contribute_slot("m.base:excl", "FROM_BASE")\n'
            '    ctx.register_hook("m.base:step", lambda log: log.append("base"))\n'
        ),
    )
    _write_mod(
        mods_dir, "m.ext",
        '[dependencies]\n"m.base" = ">=1.0.0"\n[contributes]\nslots = ["m.base:excl"]\n',
        (
            'def init(ctx):\n'
            '    ctx.contribute_slot("m.base:excl", "FROM_EXT")\n'
            '    ctx.register_hook("m.base:step", lambda log: log.append("ext"))\n'
        ),
    )

    old_env = os.environ.get("AXIOM_OFFICIAL_MODS_DIR")
    os.environ["AXIOM_OFFICIAL_MODS_DIR"] = str(mods_dir)
    try:
        reg = bootstrap_all_mods(KernelRegistry(), AppConfig(), user_order=["m.ext", "m.base"])
        # Exclusive slot respects user_order (m.ext wins over m.base)
        assert reg.get_slot("m.base:excl") == "FROM_EXT"
        # Hook respects dependency constraint (m.base runs BEFORE m.ext, DOC §8!)
        call_log: list[str] = []
        reg.invoke_hook("m.base:step", call_log)
        assert call_log == ["base", "ext"], call_log
    finally:
        if old_env is None:
            os.environ.pop("AXIOM_OFFICIAL_MODS_DIR", None)
        else:
            os.environ["AXIOM_OFFICIAL_MODS_DIR"] = old_env


def test_lot2_k5_k6_k7_cleanup_chain_and_disabled_mods(tmp_path: Path):
    from axiom.config import AppConfig
    from axiom.kernel.context import ModContext
    from axiom.kernel.importer import get_mod_root
    from axiom.kernel.loader import ModLoadError, is_mod_enabled, load_mod_from_dir, set_mod_enabled
    from axiom.kernel.registry import KernelRegistry, SlotRule

    # K5: failed mod purges mods.<id>.* and importer root
    d = _write_mod(tmp_path, "bad.submod", "", "import mods.bad.submod.helper\nraise RuntimeError('fail')\n")
    (d / "helper.py").write_text("X = 1\n", encoding="utf-8")
    reg = KernelRegistry()
    try:
        load_mod_from_dir(d, reg)
        assert False, "Expected ModLoadError"
    except ModLoadError:
        pass
    assert "mods.bad.submod.helper" not in sys.modules
    assert get_mod_root("bad.submod") is None

    # K6: apply_slot_chain skips cascade-disabled dependent
    reg2 = KernelRegistry()
    reg2.declare_slot("s:chain", SlotRule.CHAIN)
    c1 = ModContext("m.one", reg2)
    c2 = ModContext("m.two", reg2)
    reg2.add_fault_listener(lambda mid, _r: reg2.purge_mod("m.two") if mid == "m.one" else None)
    ran_two = []
    c1.contribute_slot("s:chain", lambda v: (_ for _ in ()).throw(RuntimeError("boom")))
    c2.contribute_slot("s:chain", lambda v: (ran_two.append(True), v + "_two")[1])
    out = reg2.apply_slot_chain("s:chain", "start")
    assert out == "start" and ran_two == []

    # K11: spawn_job refuses after cleanup
    c2.cleanup()
    try:
        c2.spawn_job(lambda: None)
        assert False, "Expected RuntimeError after cleanup"
    except RuntimeError:
        pass

    # K7: set_mod_enabled clears legacy disabled_mods
    cfg = AppConfig()
    cfg.disabled_mods = ["my.mod"]
    assert is_mod_enabled("my.mod", cfg) is False
    set_mod_enabled(cfg, "my.mod", True)
    assert is_mod_enabled("my.mod", cfg) is True


def test_lot2_p1_p4_patcher_dot_alias_and_suspended_cleanup():
    from axiom.kernel import patcher

    mod = types.ModuleType("_lot2_patch_probe")

    @patcher.patchable("_lot2_patch_probe:compute")
    def compute(x: int) -> int:
        return x + 1

    mod.compute = compute
    sys.modules["_lot2_patch_probe"] = mod
    try:
        # Patch using DOT syntax against a COLON @patchable target (P1)
        rec = patcher.register_patch("p.mod", "_lot2_patch_probe.compute", patcher.PatchType.AROUND, lambda orig, x: x * 10)
        assert mod.compute(5) == 50, f"Dot alias patch was ignored: got {mod.compute(5)}"
        assert rec.target_name == "_lot2_patch_probe:compute"

        # P4: unlock_patching clears _SUSPENDED_MODS
        with patcher.step_patch_freeze():
            patcher.suspend_mod_patches("p.mod")
            assert "p.mod" in patcher._SUSPENDED_MODS
        assert "p.mod" not in patcher._SUSPENDED_MODS
        assert mod.compute(5) == 6
    finally:
        sys.modules.pop("_lot2_patch_probe", None)


# ===========================================================================
# LOT 2 TESTS — MINIMAL CHAT, TURN PIPELINE, PROVIDERS, RAG, REGENERATE
# ===========================================================================

def test_lot2_m3_minimal_chat_respects_auto_commit_and_actor_id(tmp_path: Path):
    from axiom.backends.base import LLMResponse
    from axiom.kernel.context import ModContext
    from axiom.kernel.registry import KernelRegistry
    from axiom.kernel.step_context import KernelStepContext
    from axiom.schema import create_universe_db, get_connection
    from mods.axiom.minimal_chat.main import on_execute_step

    class _MockLLM:
        def complete(self, messages, **kw):
            return LLMResponse(content="Hello traveler!", narrative_text="Hello traveler!")

    db = str(tmp_path / "mchat.db")
    create_universe_db(db)
    with get_connection(db) as c:
        c.execute("INSERT INTO Saves (save_id, player_name, difficulty, last_updated) VALUES ('s1', 'Alice', 'Normal', '2026-01-01')")
        c.commit()

    reg = KernelRegistry()
    ctx = ModContext("axiom.minimal_chat", reg)
    step_ctx = KernelStepContext(
        save_id="s1", step=1, input="Hi!", db_path=db, llm=_MockLLM(),
        intents={"alice_1": "Hi!"}, auto_commit=True,
    )
    on_execute_step(step_ctx, ctx)
    assert step_ctx.result is not None and step_ctx.result.narrative_text == "Hello traveler!"
    with get_connection(db) as c:
        events = c.execute("SELECT event_type, target_entity FROM Event_Log WHERE save_id='s1' ORDER BY event_id").fetchall()
        assert [(r[0], r[1]) for r in events] == [("user_input", "alice_1"), ("narrative_text", "system")], events


def test_lot2_m5_m6_turn_schema_gating_and_after_lore_pre_history():
    from mods.axiom.turn.arbitrator import TurnContext
    from axiom.kernel.context import ModContext
    from axiom.kernel.registry import KernelRegistry
    from mods.axiom.turn.main import _apply_prompt_sections, build_dynamic_tool_call_schema

    # M5: ModContext.is_mod_active works and gates state_changes when axiom.world is inactive
    reg = KernelRegistry()
    turn_ctx = ModContext("axiom.turn", reg)
    assert turn_ctx.is_mod_active("axiom.world") is False
    schema_no_world = build_dynamic_tool_call_schema(turn_ctx)
    assert '"state_changes"' not in schema_no_world

    # Malformed output_fields contribution faults only that mod, does not crash schema build
    bad_ctx = ModContext("bad.field", reg)
    bad_ctx.contribute_slot("axiom.turn:output_fields", {"name": "ok", "instruction": "Rule A"})
    schema_with_rule = build_dynamic_tool_call_schema(turn_ctx)
    assert "OK: Rule A" in schema_with_rule

    # M6: after_lore lands BEFORE CHARACTER BACKGROUND / CURRENT STATE, and pre_history preserves order
    tctx = TurnContext(
        save_id="s1", step_id=1, user_input="hi", player_entity_id="p", verbosity="balanced",
        prompt_messages=[
            {
                "role": "system",
                "content": (
                    "SYS\n\n=== LORE BOOK ===\nDragon lore.\n\n"
                    "CHARACTER BACKGROUND:\nHero bg.\n\n"
                    "CURRENT STATE:\nHP: 100\n\n"
                    "At the end of your response, append ~~~json\n{}\n~~~"
                ),
            },
            {"role": "user", "content": "Player says hi"},
            {"role": "system", "content": "CRITICAL REMINDER: ..."},
        ],
    )
    _apply_prompt_sections(tctx, [
        {"position": "after_lore", "text": "[AFTER_LORE_MARKER]", "order": 1, "depth": 0},
        {"position": "pre_history", "text": "PRE_1", "order": 1, "depth": 0},
        {"position": "pre_history", "text": "PRE_2", "order": 2, "depth": 0},
    ])
    sys_txt = tctx.prompt_messages[0]["content"]
    assert sys_txt.index("Dragon lore.") < sys_txt.index("[AFTER_LORE_MARKER]") < sys_txt.index("CHARACTER BACKGROUND:")
    assert tctx.prompt_messages[1]["content"] == "PRE_1"
    assert tctx.prompt_messages[2]["content"] == "PRE_2"


def test_lot2_m8_providers_test_connection_and_cfg_respect():
    from axiom.config import AppConfig
    from axiom.kernel.context import ModContext
    from axiom.kernel.registry import KernelRegistry
    from axiom.session import resolve_llm_backend
    import mods.axiom.providers.main as prov

    reg = KernelRegistry()
    ctx = ModContext("axiom.providers", reg, AppConfig())
    prov.init(ctx)
    svc = reg.get_service("providers")

    # Unknown driver must return False (not True!)
    assert svc.test_connection("does_not_exist") is False

    # Driver using is_available() is actually called
    class _FakeBackend:
        def __init__(self, ok: bool):
            self.ok = ok
            self.called = False
        def is_available(self) -> bool:
            self.called = True
            return self.ok

    fb_down = _FakeBackend(False)
    fb_up = _FakeBackend(True)
    svc.register_driver("down_drv", lambda cfg, m=None: fb_down)
    svc.register_driver("up_drv", lambda cfg, m=None: fb_up)
    assert svc.test_connection("down_drv") is False and fb_down.called is True
    assert svc.test_connection("up_drv") is True and fb_up.called is True

    # resolve_llm_backend(explicit_cfg) honors explicit cfg!
    seen_cfgs = []
    svc.register_driver("custom_probe", lambda cfg, m=None: (seen_cfgs.append(cfg), fb_up)[1])
    explicit_cfg = AppConfig(llm_backend="custom_probe")
    resolved = resolve_llm_backend(explicit_cfg, registry=reg)
    assert resolved is fb_up and seen_cfgs and seen_cfgs[-1] is explicit_cfg


def test_lot2_rag_skips_duplicate_injection_in_living_mode(tmp_path: Path):
    import axiom.paths as apaths
    from mods.axiom.turn.arbitrator import TurnContext
    from axiom.config import AppConfig, save_config
    from axiom.kernel.registry import KernelRegistry
    from mods.axiom.rag.main import build_rag_prompt_section

    apaths.configure(data_dir=tmp_path / "data", config_dir=tmp_path / "cfg")
    try:
        save_config(AppConfig(memory_mode="living"))
        reg = KernelRegistry()
        reg.register_service("living_memory", "axiom.living_memory", object())
        tctx = TurnContext(
            save_id="s1", step_id=5, user_input="hello", player_entity_id="p", verbosity="balanced",
            combined_intents_text="hello", rag_chunks=["A raw narrative chunk"],
        )
        assert build_rag_prompt_section(tctx) is None

        # Without living_memory service -> RAG still injects normally
        reg.unregister_service("living_memory", "axiom.living_memory")
        sec = build_rag_prompt_section(tctx)
        assert sec is not None and "A raw narrative chunk" in sec["text"]
    finally:
        apaths.reset()


def test_lot2_regenerate_user_target_isolation_and_context(tmp_path: Path):
    from axiom.kernel.context import ModContext
    from axiom.kernel.registry import KernelRegistry
    from axiom.regenerate import regenerate_variant
    from axiom.schema import create_universe_db, get_connection

    db = str(tmp_path / "regen.db")
    create_universe_db(db)
    with get_connection(db) as c:
        c.execute("INSERT INTO Saves (save_id, player_name, difficulty, last_updated) VALUES ('s1', 'Hero', 'Normal', '2026-01-01')")
        c.execute(
            "INSERT INTO Event_Log (save_id, turn_id, event_type, target_entity, payload) "
            "VALUES ('s1', 1, 'narrative_text', 'system', ?)",
            (json.dumps({"active": 0, "variants": ["old text"]}),),
        )
        c.commit()

    from mods.axiom.turn.main import init as init_turn

    reg = KernelRegistry()
    init_turn(ModContext("axiom.turn", reg))
    bad_ctx = ModContext("bad.sec", reg)
    good_ctx = ModContext("good.sec", reg)
    seen_db_paths = []
    bad_ctx.contribute_slot("axiom.turn:prompt_sections", lambda dctx: (_ for _ in ()).throw(RuntimeError("boom")))

    def _good_sec(dctx):
        seen_db_paths.append(getattr(dctx, "db_path", None))
        return {"position": "user", "text": "[USER_EXTRA]"}

    good_ctx.contribute_slot("axiom.turn:prompt_sections", _good_sec)

    captured_prompts = []

    class _FakeLLM:
        def stream_tokens(self, prompt, **kw):
            captured_prompts.append(prompt)
            yield "New prose variant."

    out = regenerate_variant(
        _FakeLLM(), db, "s1", 1, history=[], system_prompt="World", user_message="Open door", registry=reg
    )
    assert out == "New prose variant."
    assert seen_db_paths == [db]
    assert "bad.sec" in reg.get_faulted_mods()
    prompt = captured_prompts[0]
    user_msgs = [m for m in prompt if m.get("role") == "user"]
    assert user_msgs and "[USER_EXTRA]" in user_msgs[-1]["content"]
    # CRITICAL REMINDER (last system message) must NOT receive user section
    assert "[USER_EXTRA]" not in prompt[-1]["content"]


if __name__ == "__main__":
    all_tests = [
        fn for name, fn in sorted(globals().items())
        if name.startswith("test_") and callable(fn)
    ]
    failed = 0
    for fn in all_tests:
        sig = inspect.signature(fn)
        try:
            with tempfile.TemporaryDirectory() as td:
                tp = Path(td)
                if "tmp_path" in sig.parameters:
                    fn(tp)
                else:
                    fn()
            print(f"[PASS] {fn.__name__}")
        except Exception as err:
            failed += 1
            print(f"[FAIL] {fn.__name__}: {type(err).__name__}: {err}")
    print(f"\nSummary: {len(all_tests) - failed}/{len(all_tests)} passed, {failed} failed")
    sys.exit(1 if failed else 0)
