"""The narrator may name a stat by its id (« sante ») when the character holds « Santé »."""

from __future__ import annotations

import sqlite3
from types import SimpleNamespace

from axiom.schema import create_universe_db


def test_a_wound_on_the_id_of_a_stat_reaches_the_stat(tmp_path):
    from mods.axiom.world.main import on_arbitrate_mutations

    db = str(tmp_path / "u.db")
    create_universe_db(db)
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO Stat_Definitions (stat_id, name, value_type) VALUES ('sante', 'Santé', 'numeric');")
    ctx = SimpleNamespace(
        db_path=db, all_stats={"player": {"Santé": "90"}}, save_id="s", turn_id=1, player_entity_id="player",
        raw_state_changes=[{"entity_id": "player", "stat_key": "sante", "delta": -5}], write_batch=None,
        applied_changes=[], rejected_changes=[], rejected_changes_detailed=[], triggered_rules=[])
    on_arbitrate_mutations(ctx)
    assert ctx.rejected_changes == []
    assert ctx.all_stats["player"] == {"Santé": "85"}
