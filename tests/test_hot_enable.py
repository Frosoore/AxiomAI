"""A mod can be started without relaunching Axiom (TICKET-134, D-5)."""

from __future__ import annotations

import pytest

from axiom.config import AppConfig
from axiom.kernel.loader import bootstrap_all_mods, enable_mod_hot, set_mod_enabled
from axiom.kernel.registry import KernelRegistry
from tests.test_mod_fallbacks import _BOOM, _fallback, _mod, _off, _provider, mods_dir  # noqa: F401

_HOOK = 'def init(ctx):\n    ctx.register_hook("t.x:hook", lambda: ctx.mod_id)\n'
_NEEDS = '[dependencies]\n"{}" = "*"\n'


def _boot(config):
    return bootstrap_all_mods(KernelRegistry(), config).load_state


def _enable(state, config, mod_id):
    set_mod_enabled(config, mod_id, True)
    return enable_mod_hot(mod_id, config, state.registry)


def test_mod_and_those_waiting_for_it_start_in_order(mods_dir):  # noqa: F811
    _mod(mods_dir, "a.base", code=_HOOK)
    _mod(mods_dir, "b.user", _NEEDS.format("a.base"), code=_HOOK)
    _mod(mods_dir, "c.alone", code=_HOOK)
    config = _off("a.base")
    state = _boot(config)
    assert state.registry.invoke_hook("t.x:hook") == ["c.alone"]
    running = state.contexts["c.alone"]

    assert _enable(state, config, "a.base") == "now"
    assert state.registry.invoke_hook("t.x:hook") == ["a.base", "b.user", "c.alone"]
    assert state.contexts["c.alone"] is running  # the others are not reloaded
    assert [state.statuses[m].order for m in state.load_order] == [0, 1, 2]
    assert _enable(state, config, "a.base") == "now"  # already running

    assert state.disable("a.base") == "now"
    assert state.registry.invoke_hook("t.x:hook") == ["c.alone"]
    assert _enable(state, config, "a.base") == "now"  # off then on again
    assert state.registry.invoke_hook("t.x:hook") == ["a.base", "b.user", "c.alone"]


def test_the_fallback_leaves_when_the_real_mod_is_back(mods_dir):  # noqa: F811
    _mod(mods_dir, "x.main", _provider("weather"), code=_HOOK)
    _mod(mods_dir, "x.spare", _fallback("weather"), code=_HOOK, default=False)
    _mod(mods_dir, "x.user", _NEEDS.format("weather"), code=_HOOK)
    config = _off("x.main")
    state = _boot(config)
    assert state.registry.invoke_hook("t.x:hook") == ["x.spare", "x.user"]
    assert _enable(state, config, "x.main") == "now"
    assert state.registry.invoke_hook("t.x:hook") == ["x.main", "x.user"]


@pytest.mark.parametrize("extra", ["[contributes]\nraw_code = true\n", '[contributes]\npatches = ["m:f"]\n'])
def test_patches_and_raw_code_wait_for_the_next_launch(mods_dir, extra):  # noqa: F811
    _mod(mods_dir, "p.raw", extra, code=_HOOK)
    _mod(mods_dir, "p.child", _NEEDS.format("p.raw"), code=_HOOK)
    config = _off("p.raw", "p.child")
    state = _boot(config)
    assert _enable(state, config, "p.raw") == "next_launch"
    assert _enable(state, config, "p.child") == "next_launch"  # its dependency is not running
    assert state.registry.invoke_hook("t.x:hook") == []


def test_failure_unknown_mod_and_mod_installed_since(mods_dir):  # noqa: F811
    _mod(mods_dir, "f.boom", code=_BOOM)
    _mod(mods_dir, "f.child", _NEEDS.format("f.boom"), code=_HOOK)
    config = _off("f.boom")
    state = _boot(config)
    assert _enable(state, config, "f.boom") == "failed"
    assert "boom" in state.statuses["f.boom"].reason and not state.is_active("f.child")
    assert _enable(state, config, "f.nowhere") == "not_loaded"
    _mod(mods_dir, "f.new", code=_HOOK)
    assert _enable(state, config, "f.new") == "now"


def test_the_open_save_gets_the_tables_of_the_new_mod(tmp_path):
    """Real mods: the turn comes back, and a mod's migrations reach the save being played."""
    from axiom.db_helpers import create_new_save
    from axiom.kernel.context import ModContext
    from axiom.schema import create_universe_db, get_connection
    from axiom.session import Session
    from tests.test_turn_pipeline_b2 import _ScriptLLM

    db = str(tmp_path / "u.db")
    create_universe_db(db)
    save_id = create_new_save(db, "Aria", "Normal")
    config = AppConfig()
    registry = bootstrap_all_mods(KernelRegistry(), config)
    session = Session(db, save_id, llm=_ScriptLLM(), kernel_registry=registry)
    set_mod_enabled(config, "axiom.world", False)
    assert registry.load_state.disable("axiom.world") == "now"
    assert not registry.is_mod_active("axiom.turn") and registry.is_mod_active("axiom.minimal_chat")
    assert _enable(registry.load_state, config, "axiom.world") == "now"
    assert registry.is_mod_active("axiom.turn") and not registry.is_mod_active("axiom.minimal_chat")

    ctx = ModContext("late.mod", registry)
    ctx.register_migrations(1, {0: lambda conn: conn.execute("CREATE TABLE Late (a);")})
    try:
        assert session.take_turn("I wait.").narrative_text
        with get_connection(db) as conn:
            assert conn.execute("SELECT COUNT(*) FROM Late;").fetchone()[0] == 0
    finally:
        ctx.cleanup()


@pytest.mark.parametrize("crash", ["at launch", "during the game"])
def test_an_unrelated_mod_does_not_remove_the_fallback_of_a_crashed_one(mods_dir, crash):  # noqa: F811
    _mod(mods_dir, "x.main", _provider("weather"), _BOOM if crash == "at launch" else _HOOK)
    _mod(mods_dir, "x.spare", _fallback("weather"), code=_HOOK, default=False)
    _mod(mods_dir, "x.user", _NEEDS.format("weather"), code=_HOOK)
    _mod(mods_dir, "y.other", code=_HOOK)
    config = _off("y.other")
    state = _boot(config)
    if crash == "during the game":
        state.registry.report_fault("x.main", "a test", RuntimeError("boom"))
    assert state.is_active("x.spare") and state.is_active("x.user")
    assert _enable(state, config, "y.other") == "now"
    assert state.is_active("x.spare") and state.is_active("x.user") and state.is_active("y.other")
