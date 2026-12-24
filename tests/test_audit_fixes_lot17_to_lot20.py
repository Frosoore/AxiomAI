"""Non-regression tests for audit fixes Lots 17, 18, 19, and 20.

Every test reproduces a real defect found during the 2026-12 code-first audit
(TICKET-131, 135, 137, 138, 139, 140, 141, 142, 143, 144) and verifies the fix
against the real implementation.
"""

from __future__ import annotations

import json
import sqlite3
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from axiom.schema import create_universe_db as init_database, get_connection


# =============================================================================
# LOT 17: Critical crashes & ChromaDB FD leak (TICKET-139, 140)
# =============================================================================


def test_lot17_generate_mod_reads_parsed_tool_call_from_real_llm_backend():
    """Real LLM backends parse JSON out of narrative_text into resp.tool_call.

    generate_mod() must recover the mod spec from resp.tool_call even when
    narrative_text is empty.
    """
    from axiom.backends.base import LLMBackend, LLMResponse
    from mods.axiom.mod_creator.creator import generate_mod

    mod_payload = {
        "mod_id": "community.toolcall_test",
        "name": "Toolcall Test",
        "version": "1.0.0",
        "author": "Tester",
        "description": "Tests parsed tool_call recovery.",
        "files": {
            "mod.toml": (
                '[mod]\n'
                'id = "community.toolcall_test"\n'
                'name = "Toolcall Test"\n'
                'version = "1.0.0"\n'
                'author = "Tester"\n'
                'axiom_api = 1\n'
                'entry = "main.py"\n'
            ),
            "main.py": "def init(ctx):\n    pass\n",
        },
    }

    class _RealParsingBackend(LLMBackend):
        def is_available(self) -> bool:
            return True

        def complete(self, messages, **kwargs):
            raw = f"```json\n{json.dumps(mod_payload)}\n```"
            narrative, tool_call = self.parse_tool_call(raw)
            # Prove the real base parser stripped the JSON out of narrative_text
            assert narrative == ""
            assert isinstance(tool_call, dict)
            return LLMResponse(narrative_text=narrative, tool_call=tool_call)

        def stream_tokens(self, messages, **kwargs):
            yield ""

    result = generate_mod("Create a trivial mod", llm_backend=_RealParsingBackend())
    assert result.mod_id == "community.toolcall_test"
    assert (result.staged_dir / "mod.toml").is_file()
    assert (result.staged_dir / "main.py").is_file()


def test_lot17_hardcore_deletion_does_not_crash_without_vector_worker(tmp_path: Path):
    """HardcoreMixin._start_hardcore_deletion must not raise AttributeError when
    TabletopView has _vector_init_worker/_vector_update_worker instead of _vector_worker.
    """
    from mods.axiom.ui.qt.ui.tabletop_hardcore import HardcoreMixin

    started = []

    class _FakeWorker:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.deletion_complete = MagicMock()
            self.deletion_failed = MagicMock()
            self.status_update = MagicMock()

        def start(self):
            started.append(self.kwargs)

    class _Host(HardcoreMixin):
        def __init__(self):
            self._db_path = str(tmp_path / "u.db")
            self._save_id = "save_hc"
            self._main_window = MagicMock()
            self._narrative_worker = None
            self._db_worker = object()  # QObject without isRunning()
            self._vector_init_worker = None
            self._vector_update_worker = None
            # Deliberately NO self._vector_worker attribute!

        def _on_hardcore_deletion_complete(self):
            pass

        def _on_hardcore_deletion_failed(self, msg: str):
            pass

    host = _Host()
    with patch("mods.axiom.ui.qt.ui.tabletop_hardcore.HardcoreWorker", _FakeWorker):
        host._start_hardcore_deletion()

    assert len(started) == 1
    assert started[0]["save_id"] == "save_hc"


def test_lot17_settings_dialog_maps_claude_to_anthropic_fields():
    """The Cloud tab tests and lists models with anthropic_api_key for claude."""
    from mods.axiom.providers.ui.providers_settings_tabs import CloudSettingsTab

    tab = CloudSettingsTab()
    tab._cloud_provider_combo.setCurrentIndex(tab._cloud_provider_combo.findData("claude"))
    tab._cloud_key.setText("k")
    cfg, builtin = tab._draft_config()
    assert (cfg.llm_backend, cfg.anthropic_api_key, builtin) == ("claude", "k", False)


def test_lot17_vector_memory_close_and_rag_lru_eviction(tmp_path: Path):
    """VectorMemory.close() releases SharedSystemClient entry; RagService bounds open instances."""
    from axiom.memory import VectorMemory, close_all_vector_memories
    from mods.axiom.rag.main import RagService

    p1 = str(tmp_path / "vec1")
    vm = VectorMemory(persist_dir=p1)
    vm.embed_chunk("s1", 1, "The dragon sleeps beneath the mountain.")
    assert vm._chroma_client is not None
    vm.close()
    assert vm._chroma_client is None
    assert vm._collection is None

    # RagService LRU eviction
    svc = RagService()
    svc._MAX_CACHED_INSTANCES = 2
    a = svc.get_vector_memory("save_a")
    b = svc.get_vector_memory("save_b")
    c = svc.get_vector_memory("save_c")
    assert len(svc._instances) == 2
    assert not any(k.endswith(":save_a") for k in svc._instances)
    assert a._chroma_client is None
    assert any(k.endswith(":save_b") for k in svc._instances)
    assert any(k.endswith(":save_c") for k in svc._instances)
    svc.close_all()
    assert len(svc._instances) == 0
    assert b._chroma_client is None and c._chroma_client is None
    close_all_vector_memories()


# =============================================================================
# LOT 18: Persistence, Living Memory, Inventory, Regenerate, Compile
# (TICKET-131, 137, 141, 142)
# =============================================================================


def test_lot18_universal_client_preserves_explicit_temperature_0_7():
    """Passing temperature=0.7 explicitly must NOT be overwritten by default_temperature."""
    from axiom.backends.universal import UniversalClient

    client = UniversalClient(
        base_url="http://localhost:1234/v1",
        api_key="k",
        model_name="m",
        temperature=1.25,
    )
    payload_explicit = client._get_payload([{"role": "user", "content": "hi"}], temperature=0.7)
    assert payload_explicit["temperature"] == 0.7

    payload_default = client._get_payload([{"role": "user", "content": "hi"}], temperature=None)
    assert payload_default["temperature"] == 1.25


def test_lot18_living_memory_rollback_restores_fresh_belief_and_soft_delete(tmp_path: Path):
    """1. Consolidator UPDATE + rewind restores prev_statement with stale=False so relevant_observations() returns it.
    2. Consolidator DELETE soft-deletes (hidden from count/get) and rewind resurrects it.
    3. Rewind clears LivingMemoryAccumulator pending narratives (TICKET-102).
    4. Consolidator parses fenced ```json blocks.
    """
    from mods.axiom.living_memory.consolidate import ConsolidationAction, _payload_to_items
    from mods.axiom.living_memory.living_memory import (
        clear_pending_for_save,
        get_living_memory_accumulator,
    )
    from mods.axiom.living_memory.observations import (
        apply_consolidation,
        count_observations,
        get_observations,
        rollback_observations,
    )
    from mods.axiom.living_memory.recall import relevant_beliefs

    # Fenced JSON parsing
    from axiom.backends.base import LLMResponse
    fenced = 'Sure!\n```json\n{"actions": [{"action": "create", "statement": "Elena is cautious.", "subject": "Elena"}]}\n```'
    items = _payload_to_items(LLMResponse(narrative_text=fenced))
    assert len(items) == 1 and items[0]["action"] == "create"

    db_path = str(tmp_path / "lm.db")
    init_database(db_path)
    save_id = "save_lm"
    with get_connection(db_path) as conn:
        conn.execute(
            "INSERT INTO Saves (save_id, player_name, difficulty, last_updated) VALUES (?, 'Hero', 'Normal', '2026-01-01');",
            (save_id,),
        )
        conn.commit()

    # Turn 1: create two observations
    apply_consolidation(
        db_path,
        save_id,
        1,
        [
            ConsolidationAction(kind="create", statement="Elena distrusts strangers.", subject="Elena", source_fact_ids=[1]),
            ConsolidationAction(kind="create", statement="The bridge is intact.", subject="", source_fact_ids=[2]),
        ],
        {1: 1, 2: 1},
    )
    obs_t1 = {o.statement: o.observation_id for o in get_observations(db_path, save_id)}
    elena_id = obs_t1["Elena distrusts strangers."]
    bridge_id = obs_t1["The bridge is intact."]

    # Turn 3: update Elena, soft-delete bridge
    apply_consolidation(
        db_path,
        save_id,
        3,
        [
            ConsolidationAction(kind="update", observation_id=elena_id, statement="Elena trusts the hero.", source_fact_ids=[3]),
            ConsolidationAction(kind="delete", observation_id=bridge_id, source_fact_ids=[4]),
        ],
        {3: 3, 4: 3},
    )
    assert count_observations(db_path, save_id) == 1
    assert get_observations(db_path, save_id)[0].statement == "Elena trusts the hero."

    # Accumulator pending cleared on rewind
    acc = get_living_memory_accumulator()
    acc._pending[save_id] = [(3, "Future turn narrative")]
    clear_pending_for_save(save_id)
    assert save_id not in acc._pending or acc._pending[save_id] == []

    # Rollback to turn 2 (using plain sqlite3 connection without Row factory!)
    with sqlite3.connect(db_path) as raw_conn:
        rollback_observations(raw_conn, save_id, target_turn_id=2)
        raw_conn.commit()

    restored = {o.observation_id: o for o in get_observations(db_path, save_id)}
    assert set(restored.keys()) == {elena_id, bridge_id}
    assert restored[elena_id].statement == "Elena distrusts strangers."
    assert restored[elena_id].stale is False
    assert restored[bridge_id].statement == "The bridge is intact."
    assert restored[bridge_id].stale is False

    # relevant_beliefs() must include the cleanly restored belief (not filtered as stale)
    rel = relevant_beliefs(db_path, save_id, max_turn_id=2, on_scene=["Elena"], limit=5)
    assert any("Elena distrusts strangers." in line for line in rel)


def test_lot18_pack_universe_strips_runtime_entities(tmp_path: Path):
    """_runtime_free_cache_copy must strip Entities WHERE origin = 'runtime' and their stats."""
    from axiom.package import _runtime_free_cache_copy

    src_db = tmp_path / "cache.db"
    init_database(str(src_db))
    with get_connection(str(src_db)) as conn:
        conn.execute(
            "INSERT INTO Entities (entity_id, name, entity_type, origin, is_active) VALUES ('hero', 'Hero', 'player', 'definition', 1);"
        )
        conn.execute(
            "INSERT INTO Entities (entity_id, name, entity_type, origin, is_active) VALUES ('goblin_99', 'Goblin', 'npc', 'runtime', 1);"
        )
        conn.execute("INSERT INTO Entity_Stats (entity_id, stat_key, stat_value) VALUES ('hero', 'HP', '100');")
        conn.execute("INSERT INTO Entity_Stats (entity_id, stat_key, stat_value) VALUES ('goblin_99', 'HP', '20');")
        conn.commit()

    workdir = tmp_path / "work"
    workdir.mkdir()
    dst_db = _runtime_free_cache_copy(src_db, workdir)
    with get_connection(str(dst_db)) as conn:
        eids = {r[0] for r in conn.execute("SELECT entity_id FROM Entities;").fetchall()}
        sids = {r[0] for r in conn.execute("SELECT entity_id FROM Entity_Stats;").fetchall()}
    assert eids == {"hero"}
    assert sids == {"hero"}


def test_lot18_inventory_cycle_guard_container_remove_and_fork_def(tmp_path: Path):
    """1. _subtree_height raises InventoryError (not RecursionError) on cyclic rows.
    2. validate_inventory_change(action='remove') resolves container_name -> instance holder.
    3. fork_item_instances recreates missing Item_Definitions before inserting Item_Instances.
    """
    from mods.axiom.inventory.inventory import (
        InventoryError,
        _subtree_height,
        add_item,
        ensure_item_definition,
    )
    from mods.axiom.inventory.main import validate_inventory_change
    from mods.axiom.inventory.storage import fork_item_instances

    db_path = str(tmp_path / "inv.db")
    init_database(db_path)
    with get_connection(db_path) as conn:
        conn.execute("INSERT INTO Saves (save_id, player_name, difficulty, last_updated) VALUES ('s1', 'Hero', 'Normal', '2026-01-01');")
        conn.execute("INSERT INTO Saves (save_id, player_name, difficulty, last_updated) VALUES ('s2', 'Hero', 'Normal', '2026-01-01');")
        conn.execute("INSERT INTO Entities (entity_id, name, entity_type, origin, is_active) VALUES ('player_1', 'Hero', 'player', 'definition', 1);")
        ensure_item_definition(conn, "leather_bag", name="Leather Bag", is_container=True)
        ensure_item_definition(conn, "gold_coin", name="Gold Coin", is_container=False)
        bag_id = add_item(conn, "s1", "leather_bag", holder_kind="entity", holder_id="player_1")
        add_item(conn, "s1", "gold_coin", holder_kind="instance", holder_id=bag_id, quantity=5)
        conn.commit()

        # Remove from container by container_name
        change = {"action": "remove", "item_id": "gold_coin", "quantity": 2, "container_name": "Leather Bag"}
        ok, reason = validate_inventory_change(
            db_path,
            "s1",
            change,
            default_entity_id="player_1",
        )
        assert ok is True, reason
        assert change["holder_kind"] == "instance"
        assert change["holder_id"] == bag_id

        # Cycle guard on corrupted rows
        conn.execute("INSERT INTO Item_Instances VALUES ('c1', 's1', 'leather_bag', 1, 'instance', 'c2');")
        conn.execute("INSERT INTO Item_Instances VALUES ('c2', 's1', 'leather_bag', 1, 'instance', 'c1');")
        with pytest.raises(InventoryError, match="Circular"):
            _subtree_height(conn, "c1", save_id="s1")
        conn.execute("DELETE FROM Item_Instances WHERE instance_id IN ('c1', 'c2');")

        # Simulate missing Item_Definitions for a snapshot item and fork
        conn.execute("DELETE FROM Item_Instances WHERE save_id = 's1';")
        conn.execute("DELETE FROM Item_Definitions WHERE item_id = 'gold_coin';")
        conn.execute(
            "INSERT OR REPLACE INTO Inventory_Snapshots (save_id, turn_id, state_json) VALUES (?, ?, ?);",
            (
                "s1",
                1,
                json.dumps([
                    {"instance_id": "inst_coin", "item_id": "gold_coin", "quantity": 3, "holder_kind": "entity", "holder_id": "player_1", "name": "Gold Coin", "is_container": False}
                ]),
            ),
        )
        conn.commit()
        fork_item_instances(conn, "s1", "s2", target_turn=1)
        conn.commit()
        recreated = conn.execute("SELECT item_id FROM Item_Definitions WHERE item_id = 'gold_coin';").fetchone()
        assert recreated is not None


def test_lot18_session_fork_and_load_separated_save(tmp_path: Path):
    """Session.fork() on a separated save followed by Session.load(new_save_id) binds to the sibling DB."""
    from axiom.savestore import create_save
    from axiom.session import Session

    uni_dir = tmp_path / "MyUni"
    uni_dir.mkdir()
    uni_db = str(uni_dir / "cache.db")
    init_database(uni_db)
    with get_connection(uni_db) as conn:
        conn.execute(
            "INSERT INTO Entities (entity_id, name, entity_type, origin, is_active) VALUES ('player_1', 'Hero', 'player', 'definition', 1);"
        )
        conn.commit()

    created = create_save(uni_db, "Hero", "Normal")
    orig_id = created["save_id"]
    save_db = str(created["db_path"])
    with get_connection(save_db) as conn:
        conn.execute(
            "INSERT INTO Event_Log (save_id, turn_id, event_type, target_entity, payload) "
            "VALUES (?, 1, 'user_input', 'player_1', '{\"text\": \"hello\"}');",
            (orig_id,),
        )
        conn.commit()

    sess = Session(save_db, orig_id, llm=None)
    new_id = sess.fork(player_name="Forked Branch", at_turn=1)
    sess.load(new_id)
    assert sess._save_id == new_id
    assert Path(sess._db_path).name == f"save_{new_id}.db"
    assert sess._sourcer._db_path == sess._db_path


def test_lot18_regenerate_has_write_batch_and_epoch_guard(tmp_path: Path):
    """regenerate_variant provides TurnWriteBatch on dctx and discards variant if epoch advances."""
    from axiom.backends.base import LLMBackend, LLMResponse
    from axiom.epoch import get_session_epoch_manager
    from axiom.regenerate import regenerate_variant

    db_path = str(tmp_path / "regen.db")
    init_database(db_path)
    save_id = "save_regen"
    with get_connection(db_path) as conn:
        conn.execute("INSERT INTO Saves (save_id, player_name, difficulty, last_updated) VALUES (?, 'Hero', 'Normal', '2026-01-01');", (save_id,))
        conn.execute(
            "INSERT INTO Event_Log (save_id, turn_id, event_type, target_entity, payload) "
            "VALUES (?, 1, 'narrative_text', 'narrator', ?);",
            (save_id, json.dumps({"active": 0, "variants": ["Original text."]})),
        )
        conn.commit()

    seen_has_batch = []

    from axiom.kernel.context import ModContext
    from axiom.kernel.registry import KernelRegistry
    from mods.axiom.turn.main import init as init_turn

    def _sec(dctx):
        seen_has_batch.append(getattr(dctx, "write_batch", None) is not None)
        return ("system", 0, "Extra prompt info")

    reg = KernelRegistry(activate=False)
    init_turn(ModContext("axiom.turn", reg))
    ModContext("test.mod", reg).contribute_slot("axiom.turn:prompt_sections", _sec)

    mgr = get_session_epoch_manager(save_id)

    class _EpochBumpingLLM(LLMBackend):
        def is_available(self) -> bool:
            return True

        def complete(self, messages, **kwargs):
            # Simulate a rewind happening while LLM was running!
            mgr.bump()
            return LLMResponse(narrative_text="Stale variant text.")

        def stream_tokens(self, messages, **kwargs):
            mgr.bump()
            yield "Stale variant text."

    regenerate_variant(
        llm=_EpochBumpingLLM(),
        db_path=db_path,
        save_id=save_id,
        turn_id=1,
        history=[],
        system_prompt="System",
        user_message="Try again",
        registry=reg,
    )
    assert seen_has_batch == [True]
    # Stale variant must NOT have been appended because epoch bumped mid-generation
    with get_connection(db_path) as conn:
        raw = conn.execute(
            "SELECT payload FROM Event_Log WHERE save_id = ? AND turn_id = 1 AND event_type = 'narrative_text';",
            (save_id,),
        ).fetchone()[0]
    payload = json.loads(raw)
    assert payload["variants"] == ["Original text."]


def test_lot18_compile_custom_output_db_preserves_cache_hash_and_hook_savepoint(tmp_path: Path):
    """1. compile_universe with custom output_db does not clobber default cache_hash.txt.
    2. A failing axiom.universe:compile hook has its partial SQL rolled back by SAVEPOINT.
    """
    from axiom.compile import CACHE_DIRNAME, CACHE_HASH_NAME, _invoke_universe_hook_isolated, compile_universe

    uni = tmp_path / "TestUni"
    uni.mkdir()
    (uni / "universe.toml").write_text('name = "TestUni"\nlanguage = "en"\n', encoding="utf-8")

    default_db = compile_universe(uni)
    hash_file = uni / CACHE_DIRNAME / CACHE_HASH_NAME
    assert default_db.exists()
    assert hash_file.exists()
    original_hash = hash_file.read_text(encoding="utf-8")

    # Custom output_db must not overwrite cache_hash.txt
    hash_file.write_text("sentinel-hash", encoding="utf-8")
    custom_db = tmp_path / "custom.db"
    compile_universe(uni, output_db=custom_db)
    assert custom_db.exists()
    assert hash_file.read_text(encoding="utf-8") == "sentinel-hash"
    hash_file.write_text(original_hash, encoding="utf-8")

    # Hook SAVEPOINT rollback on partial write + error
    faults = []

    def _bad_hook(context):
        context["conn"].execute("INSERT INTO Universe_Meta (key, value) VALUES ('leaked_by_bad_hook', '1');")
        raise RuntimeError("boom")

    def _good_hook(context):
        context["conn"].execute("INSERT INTO Universe_Meta (key, value) VALUES ('written_by_good_hook', '1');")

    class _Reg:
        _disabled_mods = set()
        _hooks = {
            "axiom.universe:compile": [("bad.mod", _bad_hook), ("good.mod", _good_hook)]
        }

        def report_fault(self, mod_id, where, err):
            faults.append(mod_id)

    with get_connection(str(custom_db)) as conn:
        _invoke_universe_hook_isolated(_Reg(), "axiom.universe:compile", conn, {"conn": conn, "universe_dir": uni})
        conn.commit()
        keys = {r[0] for r in conn.execute("SELECT key FROM Universe_Meta;").fetchall()}

    assert faults == ["bad.mod"]
    assert "leaked_by_bad_hook" not in keys
    assert "written_by_good_hook" in keys


# =============================================================================
# LOT 19: Kernel, Patcher, Resolver, Loader, Store, Game Mods (TICKET-143)
# =============================================================================


def test_lot19_api_catalogue_and_semver_prerelease():
    """axiom.help_system:contributions is a public slot; pre-release < release."""
    from axiom.kernel.api import check_extension_point, version_satisfies

    assert check_extension_point("axiom.help_system:contributions", "slot") is None
    assert version_satisfies("1.0.0-alpha", ">=1.0.0") is False
    assert version_satisfies("1.0.0-foo", ">=1.0.0") is False
    assert version_satisfies("1.0.0", ">=1.0.0") is True
    assert version_satisfies("1.0.0-foo", "<1.0.0") is True


def test_lot19_patcher_fault_mid_call_and_around_no_double_exec():
    """1. A BEFORE patch that faults in unfrozen mode must NOT let the same mod's AFTER patch run.
    2. An AROUND patch whose inner call raises must NOT re-execute orig_func a second time.
    """
    from axiom.kernel.patcher import PatchType, patchable, register_patch, remove_patches_by_mod

    calls = []

    @patchable("test.lot19:sample_fn")
    def sample_fn(x):
        calls.append(("orig", x))
        return x * 2

    def bad_before(x):
        calls.append(("before", x))
        raise RuntimeError("before boom")

    def after_same_mod(res, x):
        calls.append(("after", res))
        return res + 1

    register_patch("lot19.badmod", "test.lot19:sample_fn", PatchType.BEFORE, bad_before)
    register_patch("lot19.badmod", "test.lot19:sample_fn", PatchType.AFTER, after_same_mod)
    try:
        out = sample_fn(5)
        assert out == 10
        assert ("after", 10) not in calls
    finally:
        remove_patches_by_mod("lot19.badmod")

    # AROUND wrapping an inner ValueError must not re-run orig_func
    inner_runs = []

    @patchable("test.lot19:failing_inner")
    def failing_inner():
        inner_runs.append(1)
        raise ValueError("real inner error")

    def around_wrapper(next_fn):
        return next_fn()

    register_patch("lot19.aroundmod", "test.lot19:failing_inner", PatchType.AROUND, around_wrapper)
    try:
        with pytest.raises(ValueError, match="real inner error"):
            failing_inner()
        assert len(inner_runs) == 1
    finally:
        remove_patches_by_mod("lot19.aroundmod")


def test_lot19_resolver_conflict_chain_does_not_drop_innocent_third_mod():
    """With priority A > B > C and B conflicts [A, C]: A wins over B, so C must survive."""
    from axiom.kernel.manifest import ModManifest, ModOrdering
    from axiom.kernel.resolver import resolve_load_order

    def _m(mid, conflicts=()):
        return ModManifest(
            id=mid, name=mid, version="1.0.0", author="t", axiom_api=1,
            ordering=ModOrdering(conflicts=list(conflicts)),
        )

    mods_map = {
        m.id: m
        for m in [_m("mod.a"), _m("mod.b", conflicts=["mod.a", "mod.c"]), _m("mod.c")]
    }
    plan = resolve_load_order(
        mods_map,
        user_order=["mod.a", "mod.b", "mod.c"],
    )
    assert "mod.a" in plan.load_order
    assert "mod.b" not in plan.load_order
    assert "mod.c" in plan.load_order


def test_lot19_manifest_validation_and_store_case_insensitive_toml(tmp_path: Path):
    """1. Manifest rejects '..' / trailing dot in mod_id and non-dict [dependencies].
    2. safe_extract_zip normalizes MOD.TOML -> mod.toml.
    """
    from axiom.kernel.manifest import ManifestError, load_manifest
    from axiom.kernel.store import safe_extract_zip

    bad_dir = tmp_path / "bad_id"
    bad_dir.mkdir()
    (bad_dir / "mod.toml").write_text(
        '[mod]\nid = "a..b"\nname = "Bad"\nversion = "1.0.0"\nauthor = "t"\naxiom_api = "1.0"\nentry = "main.py"\n',
        encoding="utf-8",
    )
    with pytest.raises(ManifestError):
        load_manifest(bad_dir)

    bad_deps = tmp_path / "bad_deps"
    bad_deps.mkdir()
    (bad_deps / "mod.toml").write_text(
        '[mod]\nid = "a.b"\nname = "Bad"\nversion = "1.0.0"\nauthor = "t"\naxiom_api = "1.0"\nentry = "main.py"\n'
        'dependencies = ["nope"]\n',
        encoding="utf-8",
    )
    with pytest.raises(ManifestError):
        load_manifest(bad_deps)

    zpath = tmp_path / "upper.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.writestr("my_mod/MOD.TOML", '[mod]\nid = "community.upper"\nname = "Upper"\nversion = "1.0.0"\nauthor = "t"\naxiom_api = "1.0"\nentry = "main.py"\n')
        zf.writestr("my_mod/main.py", "def init(ctx):\n    pass\n")
    dest = tmp_path / "out_mod"
    mod_root = safe_extract_zip(zpath, dest)
    assert (mod_root / "mod.toml").is_file()


def test_lot19_turn_multiple_in_chat_depths_and_time_cancellation():
    """1. axiom.turn inserts multiple in_chat sections at exact depths without index drift.
    2. axiom.time._ask_timekeeper re-raises GenerationCancelled.
    """
    from axiom.backends.base import GenerationCancelled
    from mods.axiom.time.main import _ask_timekeeper

    class _CancelledLLM:
        def complete(self, *a, **kw):
            raise GenerationCancelled("stopped")

    fake_ctx = SimpleNamespace(
        time_llm=_CancelledLLM(),
        llm=_CancelledLLM(),
        combined_intents_text="I wait by the gate.",
        user_input="I wait by the gate.",
        narrative_text="The sun sets slowly.",
        elapsed_minutes=None,
    )
    with pytest.raises(GenerationCancelled):
        _ask_timekeeper(fake_ctx)

    # Check REAL axiom.turn._apply_prompt_sections with multiple in_chat depths
    from mods.axiom.turn.main import _apply_prompt_sections

    turn_ctx = SimpleNamespace(
        prompt_messages=[
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "u1"},
            {"role": "assistant", "content": "a1"},
            {"role": "user", "content": "u2"},
        ]
    )
    _apply_prompt_sections(
        turn_ctx,
        [
            {"position": "in_chat", "depth": 0, "order": 0, "text": "D0"},
            {"position": "in_chat", "depth": 2, "order": 0, "text": "D2"},
        ],
    )
    contents = [m["content"] for m in turn_ctx.prompt_messages]
    assert contents == ["sys", "u1", "D2", "a1", "u2", "D0"]


def test_lot19_illustrations_atomic_write_guarded_by_epoch(tmp_path: Path):
    """A stale illustration thread finishing after rewind must NOT overwrite the new turn's PNG."""
    from axiom.epoch import get_session_epoch_manager
    from mods.axiom.illustrations.main import on_after_step

    save_id = "save_illus"
    assets_dir = tmp_path / "assets" / save_id
    assets_dir.mkdir(parents=True)
    target = assets_dir / "turn_1.png"
    target.write_bytes(b"VALID_NEW_TURN_PNG")

    mgr = get_session_epoch_manager(save_id)
    stale_epoch = mgr.current

    def _fake_generate_turn_image(**kwargs):
        # Simulate rewind happening while image generation was running
        mgr.bump()
        out = assets_dir / kwargs["filename"]
        out.write_bytes(b"STALE_OLD_TIMELINE_PNG")
        return str(out)

    fake_cfg = SimpleNamespace(image_generation_enabled=True, image_provider="sd")
    ctx = SimpleNamespace(
        save_id=save_id,
        turn_id=1,
        narrative_text="A dark fortress looms over the cliff.",
        data_root=tmp_path,
        location_desc="",
        character_desc="",
        game_state_tag="exploration",
        llm=None,
        epoch=stale_epoch,
        epoch_checker=lambda: mgr.current,
    )

    class _SyncModCtx:
        def spawn_job(self, fn, **kwargs):
            fn()

    from mods.axiom.illustrations.main import get_illustrations_service
    svc = get_illustrations_service()
    with patch("mods.axiom.illustrations.main.axiom_config.load_config", return_value=fake_cfg), \
         patch.object(svc, "generate_turn_image", side_effect=_fake_generate_turn_image):
        on_after_step(ctx, mod_ctx=_SyncModCtx())

    assert target.read_bytes() == b"VALID_NEW_TURN_PNG"
    assert not list(assets_dir.glob("*.tmp_*.png"))


# =============================================================================
# LOT 20: Web Security / Concurrency & Golden Harness (TICKET-135, 144)
# =============================================================================


def test_lot20_web_security_extensions_store_repo_and_bundled_protection(tmp_path: Path):
    """1. _validate_store_repo_url rejects file:// and non-.json paths.
    2. /api/universes/import rejects non-.axiom/.zip files with 403.
    3. /api/universe/params rejects bundled universes with 403.
    4. /api/session/inventory/move & /api/session/canonize return 409 when TURN_BUSY.
    """
    import main_web

    ok, _ = main_web._validate_store_repo_url("file:///etc/passwd")
    assert ok is False

    txt = tmp_path / "secret.txt"
    txt.write_text("secret", encoding="utf-8")
    ok, _ = main_web._validate_store_repo_url(str(txt))
    assert ok is False

    idx = tmp_path / "index.json"
    idx.write_text("[]", encoding="utf-8")
    ok, _ = main_web._validate_store_repo_url(str(idx))
    assert ok is True

    captured: dict = {}

    class _FakeHandler(main_web.AxiomWebHandler):
        def __init__(self):
            pass

        def send_json(self, data, status=200):
            captured.clear()
            captured.update(status=status, data=data)

        def send_error_json(self, status, msg):
            captured.clear()
            captured.update(status=status, error=msg)

    h = _FakeHandler()

    # Non-.axiom file rejected with 403
    h.handle_api_post("/api/universes/import", {"path": str(txt)})
    assert captured["status"] == 403

    # Bundled universe rejected on mutating /api/universe/params
    bundled = Path(main_web.__file__).resolve().parent / "universes" / "Myria"
    if bundled.exists():
        h.handle_api_post("/api/universe/params", {"universe_path": str(bundled), "llm_temperature": 0.9})
        assert captured["status"] == 403

    # TURN_BUSY returns 409 on mutating endpoints
    old_session = main_web.ACTIVE_SESSION
    old_busy = main_web.TURN_BUSY
    try:
        main_web.ACTIVE_SESSION = SimpleNamespace(_db_path=str(tmp_path / "x.db"), _save_id="s1")
        main_web.TURN_BUSY = True
        for ep in ("/api/session/inventory/move", "/api/session/canonize", "/api/session/memory/extract"):
            captured.clear()
            h.handle_api_post(ep, {})
            assert captured["status"] == 409, f"{ep} should return 409 when TURN_BUSY"
    finally:
        main_web.ACTIVE_SESSION = old_session
        main_web.TURN_BUSY = old_busy


def test_lot20_golden_harness_catches_orphan_future_rows_at_present_and_missing_instance_id(tmp_path: Path):
    """1. canonicalize(..., at_turn=present) must NOT mask orphaned turn_id > present rows.
    2. _build_normalized_inventory_tree must not collide items missing instance_id.
    """
    from axiom.testing.golden_harness import SessionStateCanonicalizer

    # 1. Missing instance_id items should not collide (both items preserved under holder p1)
    tree = SessionStateCanonicalizer._build_normalized_inventory_tree([
        {"item_id": "apple", "quantity": 1, "holder_kind": "entity", "holder_id": "p1"},
        {"item_id": "bread", "quantity": 1, "holder_kind": "entity", "holder_id": "p1"},
    ])
    assert len(tree) == 1
    assert [it["item_id"] for it in tree[0]["items"]] == ["apple", "bread"]

    # 2. Orphaned future row in Snapshots when present == 1 and at_turn == 1
    db_path = str(tmp_path / "golden_orphan.db")
    init_database(db_path)
    save_id = "s_orphan"
    with get_connection(db_path) as conn:
        conn.execute("INSERT INTO Saves (save_id, player_name, difficulty, last_updated) VALUES (?, 'Hero', 'Normal', '2026-01-01');", (save_id,))
        conn.execute(
            "INSERT INTO Event_Log (save_id, turn_id, event_type, target_entity, payload) "
            "VALUES (?, 1, 'user_input', 'player_1', '{\"text\": \"go\"}');",
            (save_id,),
        )
        conn.execute(
            "INSERT INTO Snapshots (save_id, turn_id, state_json) VALUES (?, 1, '{}');",
            (save_id,),
        )
        conn.commit()

    clean_state = SessionStateCanonicalizer.canonicalize(db_path, save_id, at_turn=1)

    # Inject orphaned future row at turn 2 while Event_Log present is still turn 1
    with get_connection(db_path) as conn:
        conn.execute(
            "INSERT INTO Snapshots (save_id, turn_id, state_json) VALUES (?, 2, '{\"leaked\": true}');",
            (save_id,),
        )
        conn.commit()

    dirty_state = SessionStateCanonicalizer.canonicalize(db_path, save_id, at_turn=1)
    assert dirty_state != clean_state
