"""Fallback mods (TICKET-128): `[ordering] fallback_for` in mod.toml, for any role."""

from __future__ import annotations

from pathlib import Path

import pytest

from axiom.config import AppConfig
from axiom.kernel.loader import (
    STATE_ACTIVE,
    STATE_DISABLED,
    STATE_FAILED,
    STATE_NEXT_LAUNCH,
    bootstrap_all_mods,
    plan_modpack,
    set_safe_mode,
)
from axiom.kernel.manifest import ManifestError, load_manifest
from axiom.kernel.registry import KernelRegistry

_OK = "def init(ctx):\n    pass\n"
_BOOM = 'def init(ctx):\n    raise RuntimeError("boom")\n'


def _mod(root: Path, mod_id: str, extra: str = "", code: str = _OK, *, default: bool = True) -> None:
    folder = root / mod_id
    folder.mkdir(parents=True)
    (folder / "mod.toml").write_text(
        f'[mod]\nid = "{mod_id}"\nversion = "1.0.0"\naxiom_api = 1\nname = "{mod_id}"\n'
        f"enabled_by_default = {str(default).lower()}\n{extra}",
        encoding="utf-8",
    )
    (folder / "main.py").write_text(code, encoding="utf-8")


def _provider(role: str) -> str:
    return f'[ordering]\nprovides = ["{role}"]\n'


def _fallback(role: str) -> str:
    return _provider(role) + f'fallback_for = ["{role}"]\n'


@pytest.fixture
def mods_dir(tmp_path, monkeypatch):
    root = tmp_path / "official"
    root.mkdir()
    monkeypatch.setenv("AXIOM_OFFICIAL_MODS_DIR", str(root))
    return root


def _state(config: AppConfig | None = None, **kw):
    return bootstrap_all_mods(KernelRegistry(), config or AppConfig(), **kw).load_state


def _off(*mod_ids: str) -> AppConfig:
    return AppConfig(mod_settings={mid: {"enabled": False} for mid in mod_ids})


@pytest.mark.parametrize("role", ["turn_pipeline", "weather"])
def test_any_role_any_mod_name(mods_dir, role):
    """The kernel knows neither the role nor the mod: only the manifest counts."""
    _mod(mods_dir, "x.main", _provider(role))
    _mod(mods_dir, "x.spare", _fallback(role), default=False)
    _mod(mods_dir, "x.user", f'[dependencies]\n"{role}" = "*"\n')

    st = _state()
    assert st.get_status("x.main").state == STATE_ACTIVE
    assert st.get_status("x.spare").state == STATE_DISABLED  # not needed

    st = _state(_off("x.main"))
    assert st.get_status("x.spare").state == STATE_ACTIVE
    assert st.get_status("x.user").state == STATE_ACTIVE


def test_no_promotion_without_the_declaration(mods_dir):
    _mod(mods_dir, "x.spare", _provider("weather"), default=False)
    assert _state().get_status("x.spare").state == STATE_DISABLED


def test_user_choice_wins_over_the_fallback(mods_dir):
    _mod(mods_dir, "x.spare", _fallback("weather"), default=False)
    assert _state(_off("x.spare")).get_status("x.spare").state == STATE_DISABLED


def test_next_fallback_when_the_first_fails_and_user_order(mods_dir):
    _mod(mods_dir, "x.a", _fallback("weather"), _BOOM, default=False)
    _mod(mods_dir, "x.b", _fallback("weather"), default=False)
    st = _state(user_order=["x.a", "x.b"])
    assert st.get_status("x.a").state == STATE_FAILED
    assert st.get_status("x.b").state == STATE_ACTIVE

    assert plan_modpack(config=AppConfig(), user_order=["x.b", "x.a"]).load_order == ["x.b"]


def test_provider_failing_at_load_is_replaced_before_its_dependents(mods_dir):
    _mod(mods_dir, "x.main", _provider("weather"), _BOOM)
    _mod(mods_dir, "x.spare", _fallback("weather"), default=False)
    _mod(mods_dir, "x.user", '[dependencies]\n"weather" = "*"\n')
    st = _state()
    assert [st.get_status(m).state for m in ("x.main", "x.spare", "x.user")] == [
        STATE_FAILED, STATE_ACTIVE, STATE_ACTIVE,
    ]


def test_hot_disable_through_a_dependency_keeps_dependents(mods_dir):
    """x.base takes x.main down by cascade; x.user (patches: cannot be stopped hot) survives."""
    _mod(mods_dir, "x.base")
    _mod(mods_dir, "x.main", '[dependencies]\n"x.base" = "*"\n' + _provider("weather"))
    _mod(mods_dir, "x.spare", _fallback("weather"), default=False)
    _mod(mods_dir, "x.user", '[contributes]\nraw_code = true\n[dependencies]\n"weather" = "*"\n')
    st = _state()
    assert st.disable("x.base") == "now"
    assert not st.is_active("x.main") and st.is_active("x.spare") and st.is_active("x.user")

    # The fallback itself has no fallback left: x.user would lose its role, so all wait.
    assert st.disable("x.spare") == "next_launch"
    assert st.get_status("x.user").state == STATE_NEXT_LAUNCH


def test_another_provider_keeps_the_role_without_fallback(mods_dir):
    _mod(mods_dir, "x.one", _provider("weather"))
    _mod(mods_dir, "x.two", _provider("weather"))
    _mod(mods_dir, "x.spare", _fallback("weather"), default=False)
    st = _state()
    assert st.disable("x.one") == "now"
    assert st.is_active("x.two") and not st.is_active("x.spare")


def test_fault_loads_the_fallback_and_faulted_mods_never_come_back(mods_dir):
    _mod(mods_dir, "x.main", _provider("weather"))
    _mod(mods_dir, "x.a", _fallback("weather"), default=False)
    _mod(mods_dir, "x.b", _fallback("weather"), default=False)
    st = _state(user_order=["x.a", "x.b"])
    st.registry.disable_mod("x.main", "boom")
    assert st.is_active("x.a") and not st.is_active("x.b")
    st.registry.disable_mod("x.a", "boom")
    assert st.is_active("x.b")
    st.registry.disable_mod("x.b", "boom")
    assert not any(st.is_active(m) for m in ("x.main", "x.a", "x.b"))


def test_safe_mode_never_promotes(mods_dir):
    _mod(mods_dir, "x.spare", _fallback("weather"), default=False)
    set_safe_mode(True)
    try:
        assert not _state().is_active("x.spare")
    finally:
        set_safe_mode(False)


def test_fallback_must_be_provided(tmp_path):
    _mod(tmp_path, "x.bad", '[ordering]\nfallback_for = ["weather"]\n')
    with pytest.raises(ManifestError, match="provides"):
        load_manifest(tmp_path / "x.bad" / "mod.toml")


_RIVALS = ('[ordering]\nprovides = ["weather"]\n', '[ordering]\nprovides = ["weather"]\nfallback_for = ["weather"]\nconflicts = ["weather"]\n')


def test_turning_everything_on_keeps_the_real_mod(mods_dir):
    """`a.spare` comes first in the alphabet: it used to replace the real one at the next launch."""
    from axiom.kernel.loader import enable_mod_hot, set_mod_enabled

    _mod(mods_dir, "x.main", _RIVALS[0])
    _mod(mods_dir, "a.spare", _RIVALS[1], default=False)
    config = AppConfig()
    st = _state(config)
    set_mod_enabled(config, "a.spare", True)
    assert enable_mod_hot("a.spare", config, st.registry) == "failed"
    assert "x.main" in st.get_status("a.spare").reason  # says who is in its place
    assert _state(config).get_status("x.main").state == STATE_ACTIVE

    # Ranked first by the user, it is their choice: it takes effect at the next launch.
    order = ["a.spare", "x.main"]
    st = _state(_off("a.spare"), user_order=order)
    assert enable_mod_hot("a.spare", AppConfig(mod_settings={"a.spare": {"enabled": True}}), st.registry) == "next_launch"
    assert st.get_status("x.main").state == STATE_ACTIVE
    assert _state(config, user_order=order).get_status("a.spare").state == STATE_ACTIVE


def test_safe_mode_still_rewinds_the_tables_of_the_mods(tmp_path, monkeypatch):
    """No code of the mod runs there, but its table must follow: it used to keep turns that no
    longer exist, and block the game at the next normal launch."""
    from axiom.storage_registry import find_storage_spec, get_mod_tables

    monkeypatch.setenv("AXIOM_DATA_DIR", str(tmp_path))
    from axiom.kernel.loader import get_user_mods_dir

    _mod(get_user_mods_dir(), "z.notes",
         '[storage]\nnotes = { policy = "step_keyed_table", table = "Z_Notes", step_column = "turn_id", '
         'columns = ["save_id", "turn_id"], create = "main:create" }\n', code='raise RuntimeError("run")\n')
    set_safe_mode(True)
    try:
        _state()
        assert find_storage_spec("Z_Notes").step_column == "turn_id"
        assert "Z_Notes" not in get_mod_tables()  # its `create` is code: not run
    finally:
        set_safe_mode(False)


def test_a_running_mod_reads_the_settings_just_saved(mods_dir):
    _mod(mods_dir, "x.main")
    st = _state()
    st.refresh_settings(AppConfig(mod_settings={"x.main": {"tone": "warm"}}))
    assert st.contexts["x.main"].config["tone"] == "warm"
