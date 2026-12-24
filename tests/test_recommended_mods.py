"""An universe can recommend mods; it never requires them (TICKET-127, DOC §14 D-9)."""

from __future__ import annotations

import tomllib

import pytest

from axiom.compile import CompileError, compile_universe
from axiom.config import load_config
from axiom.db_helpers import create_new_save
from axiom.decompile import decompile_universe
from axiom.events import EventSourcer
from axiom.kernel.loader import bootstrap_all_mods
from axiom.package import pack_universe, unpack_universe
from axiom.savestore import describe_missing_recommended_mods

_MODS = '[mods]\n"axiom.turn" = ">=1.0"\n"nobody.nothing" = "*"\n"community.survival" = ">=0.1"\n"axiom.time" = ">=99.0"\n'


def _universe(tmp_path, mods=_MODS):
    src = tmp_path / "src"
    src.mkdir(exist_ok=True)
    (src / "universe.toml").write_text('[meta]\nname = "W"\n' + mods, encoding="utf-8")
    return src


def test_recommendation_travels_and_warns_a_new_game(tmp_path):
    archive = pack_universe(_universe(tmp_path), tmp_path / "w.axiom")
    db = str(compile_universe(unpack_universe(archive, tmp_path / "installed")))
    wanted = tomllib.loads(_MODS)["mods"]
    decompile_universe(db, tmp_path / "again")
    assert tomllib.loads((tmp_path / "again" / "universe.toml").read_text(encoding="utf-8"))["mods"] == wanted

    save_id = create_new_save(db, "Aria", "Normal")
    registry = bootstrap_all_mods(config=load_config())
    lines = describe_missing_recommended_mods(db, save_id, registry).splitlines()
    assert len(lines) == 3
    assert "- nobody.nothing: not installed" in lines
    assert "- community.survival (>=0.1): turned off" in lines
    assert any(line.startswith("- axiom.time (>=99.0): version ") for line in lines)

    EventSourcer(db).append_event(save_id, 1, "user_input", "player", {"text": "hi"})
    assert describe_missing_recommended_mods(db, save_id, registry) == ""


def test_no_recommendation_no_warning(tmp_path):
    db = str(compile_universe(_universe(tmp_path, "")))
    assert describe_missing_recommended_mods(db, create_new_save(db, "Aria", "Normal")) == ""


@pytest.mark.parametrize("mods", ['[mods]\naxiom.turn = ">=1.0"\n', '[mods]\n"a.b" = "newest"\n', 'mods = 3\n[x]\n'])
def test_a_mistake_is_reported(tmp_path, mods):
    src = _universe(tmp_path)
    (src / "universe.toml").write_text(mods + '[meta]\nname = "W"\n', encoding="utf-8")
    with pytest.raises(CompileError, match=r"\[mods\]"):
        compile_universe(src)
