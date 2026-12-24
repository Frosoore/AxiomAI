"""tests/test_audit_fixes_lot16.py

Non-regression tests of the 2026-12-18 audit (Lot 16, TICKET-129/130/131/135/137):
1. regenerate keeps the game mode of the save (TICKET-129).
2. inventory: an inventory event is written only when the change is really
   applied; a refused one becomes a narrator hint (TICKET-130).
3. beliefs: a rewind restores the text a belief had at the target turn (TICKET-131).
4. web: toggling a mod or editing memory is refused (409) during a turn (TICKET-135).
5. resolve_tick keeps an explicit temperature of 0.7; the CLI defers to the settings (TICKET-137).
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import axiom.paths
from axiom.compile import compile_universe
from axiom.savestore import create_save
from axiom.schema import create_universe_db, get_connection
from axiom.session import Session
from axiom.testing.golden_harness import ScriptedLLMBackend, ScriptedTurnResponse


@pytest.fixture
def game_env(tmp_path: Path):
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    axiom.paths.configure(data_dir=data_dir)
    myria_src = Path(__file__).resolve().parent.parent / "universes" / "Myria"
    uni_db = compile_universe(myria_src, tmp_path / "myria.db", force=True)
    with get_connection(str(uni_db)) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO Entities (entity_id, entity_type, entity_role, name, is_active) "
            "VALUES ('player', 'player', 'player', 'Hero', 1);"
        )
        conn.execute(
            "INSERT OR REPLACE INTO Entity_Stats (entity_id, stat_key, stat_value) VALUES "
            "('player', 'Health', '100'), ('player', 'Location', 'gilded_compass');"
        )
        conn.commit()
    yield {"tmp_path": tmp_path, "uni_db": uni_db}
    axiom.paths.reset()


# ── 1. TICKET-129 ──────────────────────────────────────────────────────────────

def _regen_db(tmp_path: Path, mode: str) -> tuple[str, str]:
    db_file = tmp_path / "regen.db"
    create_universe_db(str(db_file))
    save_id = "s_regen"
    with get_connection(str(db_file)) as conn:
        conn.execute(
            "INSERT INTO Saves (save_id, player_name, difficulty, last_updated, player_persona) "
            "VALUES (?, 'Hero', ?, '2026-12-18T12:00:00Z', 'adventurer');",
            (save_id, mode),
        )
        conn.execute(
            "INSERT INTO Event_Log (save_id, turn_id, event_type, target_entity, payload) "
            "VALUES (?, 1, 'narrative_text', 'system', ?);",
            (save_id, json.dumps({"active": 0, "variants": ["Original."]})),
        )
        conn.commit()
    return str(db_file), save_id


class _ProseLLM:
    def stream_tokens(self, prompt, **kw):
        yield "A new variant."


def _turn_registry():
    """Registry holding only the `axiom.turn` pipeline."""
    from axiom.kernel.context import ModContext
    from axiom.kernel.registry import KernelRegistry
    from mods.axiom.turn.main import init

    reg = KernelRegistry(activate=False)
    init(ModContext("axiom.turn", reg))
    return reg


def test_regenerate_uses_the_save_mode(tmp_path, monkeypatch):
    import axiom.regenerate as regen
    import mods.axiom.turn.regenerate as turn_regen

    db, save_id = _regen_db(tmp_path, "Hardcore")
    seen: dict = {}
    real = turn_regen.build_narrative_prompt

    def spy(*args, **kwargs):
        seen["mode"] = kwargs.get("mode")
        return real(*args, **kwargs)

    monkeypatch.setattr(turn_regen, "build_narrative_prompt", spy)
    regen.regenerate_variant(
        _ProseLLM(), db, save_id, 1, [], "System.", "I act.",
        registry=_turn_registry(), config=SimpleNamespace(),
    )
    assert seen["mode"] == "Hardcore"

    # An explicit mode wins over the stored one.
    regen.regenerate_variant(
        _ProseLLM(), db, save_id, 1, [], "System.", "I act.",
        registry=_turn_registry(), config=SimpleNamespace(), mode="Companion",
    )
    assert seen["mode"] == "Companion"


# ── 2. TICKET-130 ──────────────────────────────────────────────────────────────

def test_inventory_event_only_for_applied_changes(game_env):
    from mods.axiom.inventory.inventory import add_item

    save_info = create_save(game_env["uni_db"], "Hero", "Normal")
    save_id, save_db = save_info["save_id"], save_info["db_path"]
    with get_connection(save_db) as conn:
        add_item(conn, save_id, "healing_potion", quantity=1,
                 holder_kind="entity", holder_id="player", name="Healing Potion")
        conn.commit()

    remove = {"action": "remove", "item_id": "healing_potion", "quantity": 1,
              "holder_kind": "entity", "holder_id": "player"}
    llm = ScriptedLLMBackend([
        ScriptedTurnResponse(
            narrative_chunks=["You drink the potion. Then you drink it again."],
            tool_call={"inventory_changes": [dict(remove), dict(remove)]},
        ),
    ])
    session = Session(save_db, save_id, llm=llm, time_llm=llm)
    res = session.take_turn("Drink the potion twice")

    with get_connection(save_db) as conn:
        left = conn.execute(
            "SELECT COUNT(*) FROM Item_Instances WHERE save_id = ?;", (save_id,)
        ).fetchone()[0]
        removed_events = conn.execute(
            "SELECT COUNT(*) FROM Event_Log WHERE save_id = ? AND turn_id = 1 "
            "AND event_type = 'inventory_remove';", (save_id,)
        ).fetchone()[0]
        hints = [r[0] for r in conn.execute(
            "SELECT payload FROM Event_Log WHERE save_id = ? AND turn_id = 1 "
            "AND event_type = 'correction_hint';", (save_id,)
        )]
    assert left == 0
    assert removed_events == 1, "the refused second removal must not be logged"
    assert any("healing_potion" in h for h in hints)
    assert len(res.inventory_changes) == 1


# ── 3. TICKET-131 ──────────────────────────────────────────────────────────────

def test_belief_text_is_restored_by_rewind(game_env):
    from mods.axiom.living_memory.facts import Fact, insert_facts
    from mods.axiom.living_memory.observations import (
        Observation,
        apply_consolidation,
        get_observations,
        insert_observation,
        rollback_observations_standalone,
    )

    save_info = create_save(game_env["uni_db"], "Hero", "Normal")
    save_id, db = save_info["save_id"], save_info["db_path"]
    f2 = insert_facts(db, save_id, 2, [Fact(statement="The player helps a beggar.")])[0]
    f5 = insert_facts(db, save_id, 5, [Fact(statement="The player robs a merchant.")])[0]
    obs_id = insert_observation(db, save_id, Observation(
        statement="The player is kind.", subject="player",
        sources=[{"fact_id": f2, "turn_id": 2}], created_turn_id=2,
    ))
    apply_consolidation(
        db, save_id, 5,
        [SimpleNamespace(kind="update", observation_id=obs_id,
                         statement="The player is a thief.", source_fact_ids=[f5])],
        {f2: 2, f5: 5},
    )
    assert get_observations(db, save_id)[0].statement == "The player is a thief."

    rollback_observations_standalone(db, save_id, 3)
    restored = get_observations(db, save_id)
    assert len(restored) == 1
    assert restored[0].statement == "The player is kind."


# ── 4. TICKET-135 ──────────────────────────────────────────────────────────────

def test_web_mutations_refused_during_a_turn(monkeypatch):
    from mods.axiom.ui.web import server as main_web

    sent: list[tuple[int, str]] = []
    handler = SimpleNamespace(send_error_json=lambda code, msg: sent.append((code, msg)))
    reject = main_web.AxiomWebHandler._reject_if_turn_busy

    monkeypatch.setattr(main_web, "TURN_BUSY", False)
    assert reject(handler) is False and sent == []
    monkeypatch.setattr(main_web, "TURN_BUSY", True)
    assert reject(handler) is True
    assert sent and sent[0][0] == 409


# ── 5. TICKET-137 ──────────────────────────────────────────────────────────────

def test_explicit_temperature_0_7_is_kept(game_env):
    save_info = create_save(game_env["uni_db"], "Hero", "Normal")
    seen: list = []

    class SpyLLM(ScriptedLLMBackend):
        def stream_tokens(self, messages, **kw):
            seen.append(kw.get("temperature"))
            return super().stream_tokens(messages, **kw)

    llm = SpyLLM([ScriptedTurnResponse(narrative_chunks=["You wait."], tool_call={})])
    session = Session(save_info["db_path"], save_info["save_id"], llm=llm, time_llm=llm)
    # With a token callback the narration streams (stream_tokens = narration only).
    session.take_turn("Wait", temperature=0.7, on_token=lambda _t: None)
    assert seen and seen[0] == 0.7


def test_cli_sampler_defaults_defer_to_settings():
    import io

    from axiom.cli import play

    seen: list = []

    class FakeSession:
        turn_id = 1

        def take_turn(self, _text, **kwargs):
            seen.append(kwargs)
            return SimpleNamespace(narrative_text="ok", rejected_changes=[], inventory_changes=[], triggered_rules=[])

    lines = iter(["I wait", "/quit"])
    play.play_loop(FakeSession(), read=lambda _p: next(lines), out=io.StringIO(), err=io.StringIO())
    assert len(seen) == 1
    assert seen[0].get("temperature") is None and seen[0].get("top_p") is None
