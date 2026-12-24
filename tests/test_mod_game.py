"""`axiom mod test` plays a short scripted game with the mod (C3, DOC §12)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from axiom.testing.mod_game import check_mod_in_game

_TOML = """[mod]
id = "game.{name}"
version = "1.0.0"
axiom_api = 1
name = "T"

[contributes]
hooks = ["axiom.step:after_step"]
{extra}
"""

_GOOD = """
def after(ctx):
    seen = CTX.store.get(ctx, "seen", 0)
    CTX.store.set(ctx, "seen", seen + 1)

def init(ctx):
    global CTX
    CTX = ctx
    ctx.register_hook("axiom.step:after_step", after)
"""

_CRASH = """
def after(ctx):
    if ctx.turn_id == 3:
        raise RuntimeError("boom")

def init(ctx):
    ctx.register_hook("axiom.step:after_step", after)
"""

_OWN_TABLE = """
from axiom.schema import get_connection

def after(ctx):
    def write():
        with get_connection(ctx.db_path) as own:
            own.execute("CREATE TABLE IF NOT EXISTS My_Notes (save_id, note)")
    write()

def init(ctx):
    ctx.register_hook("axiom.step:after_step", after)
"""

_MODULE_STATE = """
COUNT = {"n": 0}

def after(ctx):
    COUNT["n"] += 1
    CTX.store.set_at(ctx.db_path, ctx.save_id, "n", COUNT["n"], step=1)

def init(ctx):
    global CTX
    CTX = ctx
    ctx.register_hook("axiom.step:after_step", after)
"""


def test_the_game_finds_what_goes_wrong(tmp_path):
    kv = '[storage]\nseen = { policy = "versioned_kv" }'
    cases = {
        "good": (_GOOD, kv),
        "crash": (_CRASH, ""),
        "table": (_OWN_TABLE, ""),
        "past": (_MODULE_STATE, kv),
        "alone": (_GOOD, '[dependencies]\n"nobody.here" = "*"'),
    }
    for name, (code, extra) in cases.items():
        root = tmp_path / f"game.{name}"
        root.mkdir()
        (root / "mod.toml").write_text(_TOML.format(name=name, extra=extra), encoding="utf-8")
        (root / "main.py").write_text(code, encoding="utf-8")

    repo = Path(__file__).resolve().parents[1]
    paths = {name: tmp_path / f"game.{name}" for name in cases}
    paths["survival"] = repo / "mods" / "community.survival"
    with ThreadPoolExecutor(2) as pool:
        got = dict(zip(paths, pool.map(check_mod_in_game, paths.values())))

    assert got["good"].problems == [] and not got["good"].skipped
    assert got["survival"].problems == [] and not got["survival"].skipped
    assert "boom" in got["crash"].problems[0] and "turn 3" in got["crash"].problems[0].lower()
    assert any("my_notes" in p for p in got["table"].problems)
    assert any("rewind" in p.lower() for p in got["past"].problems)
    assert "nobody.here" in got["alone"].skipped and not got["alone"].problems
