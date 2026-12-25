"""Rewind, fork and export compared on a game whose every row was produced by turns:
nothing is inserted by hand, unlike `test_golden_step.py` (TICKET-112)."""

from __future__ import annotations

import json
import re

from axiom.backends.base import LLMBackend, LLMResponse
from axiom.config import AppConfig
from axiom.kernel.context import ModContext
from axiom.saves import fork_save
from axiom.savestore import create_save, pack_save, unpack_save
from axiom.schema import get_connection
from axiom.session import Session
from axiom.testing.golden_harness import ScriptedLLMBackend, ScriptedTurnResponse, SessionStateCanonicalizer
from mods.axiom.living_memory.living_memory import LivingMemoryAccumulator
from tests.test_golden_step import isolated_harness_env  # noqa: F401  (fixture)


class _MemoryLLM(LLMBackend):
    """Answers the three questions of the living memory from their prompt."""

    def is_available(self):
        return True

    def stream_tokens(self, messages, **_kw):
        yield self.complete(messages).narrative_text

    def complete(self, messages, **_kw):
        system, user = messages[0]["content"], messages[-1]["content"]
        if "BELIEFS" in system and "source_fact_ids" in system:
            ids = [int(i) for i in re.findall(r"\[fact (\d+)\]", user)]
            held = [int(i) for i in re.findall(r"\[belief (\d+)\]", user)]
            actions = [{"action": "create", "subject": "Hero", "statement": f"Hero did {i}.", "source_fact_ids": [i]}
                       for i in ids]
            if held:
                actions.append({"action": "update", "observation_id": min(held),
                                "statement": f"Hero keeps going, {ids[-1]}.", "source_fact_ids": ids[-1:]})
            answer = {"actions": actions}
        elif '"facts": [' in system:
            text = re.findall(r"Event \d+[^.]*\.", user)
            answer = {"facts": [{"type": "world", "who": "Hero", "statement": s, "entities": ["Hero"]} for s in text]}
        else:
            return LLMResponse(narrative_text="Hero goes on.", tool_call=None, finish_reason="stop")
        return LLMResponse(narrative_text=json.dumps(answer), tool_call=answer, finish_reason="stop")


def _turns():
    def item(item_id, **more):
        return {"action": "add", "item_id": item_id, "name": item_id, "quantity": 1,
                "holder_kind": "entity", "holder_id": "player", **more}

    calls = [
        {"inventory_changes": [item("satchel", is_container=True)]},
        {"inventory_changes": [item("pouch", is_container=True, container_id="satchel")]},
        {"inventory_changes": [item("ring", container_id="pouch")], "elapsed_minutes": 60},
        {"modifiers": [{"entity_id": "player", "stat_key": "Health", "delta": -10, "minutes": 500}]},
        {"state_changes": [{"entity_id": "player", "stat_key": "Coin", "delta": 5}], "elapsed_minutes": 90},
        {"inventory_changes": [item("coin", container_id="pouch")]},
    ]
    return [ScriptedTurnResponse([f"Event {n} happens."], {"elapsed_minutes": 5, **call})
            for n, call in enumerate(calls, 1)]


def _shape(nodes):
    return {n["name"]: _shape(n["children"]) for n in nodes}


def test_a_game_made_of_turns_only_comes_back_the_same(isolated_harness_env):  # noqa: F811
    env = isolated_harness_env
    with get_connection(str(env["uni_db"])) as conn:
        conn.execute("DELETE FROM Scheduled_Events WHERE event_id NOT IN ('quiet_men', 'artillery_delivery');")
        conn.execute("UPDATE Scheduled_Events SET trigger_minute = 40 WHERE event_id = 'quiet_men';")
        conn.execute("UPDATE Scheduled_Events SET trigger_minute = 130 WHERE event_id = 'artillery_delivery';")
        conn.commit()
    save = create_save(env["uni_db"], "Hero", "Normal")
    save_id, db = save["save_id"], save["db_path"]
    llm = ScriptedLLMBackend(_turns())
    session = Session(db, save_id, llm=llm, time_llm=llm)
    guild = ModContext("test.guild", session.kernel_registry)
    guild.journal.register_reducer("joined", lambda n, _e: n + 1, 0)

    def after(turn):
        guild.store.set(turn, "rank", turn.turn_id)
        guild.journal.emit(turn, "joined", {"n": turn.turn_id})

    guild.register_hook("axiom.step:after_step", after)
    memory, config = LivingMemoryAccumulator(), AppConfig(
        memory_mode="living", memory_beliefs_enabled=True, memory_mental_models_enabled=True)

    def play(until):
        while session.turn_id < until:
            session.take_turn("I go on.")
            done = memory.run_extract_now(db, save_id, session.turn_id, cfg=config, llm=_MemoryLLM(), force_catchup=True)
            assert done["facts_stored"] == 1, done

    play(4)
    reference = SessionStateCanonicalizer.canonicalize(db, save_id)
    rows = reference["tables"]
    for table in ("Facts", "Observations", "Mental_Models", "Mod_KV", "Fired_Scheduled_Events", "Active_Modifiers",
                  "Timeline"):
        assert rows.get(table), table
    assert len(rows["Fired_Scheduled_Events"]) == 1
    (held,) = [r for r in reference["inventory"] if r["holder_id"] == "player"]
    assert _shape(held["items"]) == {"Satchel": {"Pouch": {"Ring": {}}}}

    play(6)
    later = SessionStateCanonicalizer.canonicalize(db, save_id)
    assert len(later["tables"]["Fired_Scheduled_Events"]) == 2
    assert guild.journal.state_at(db, save_id, "joined") == 6

    def same(other_db, other_id):
        got = SessionStateCanonicalizer.canonicalize(other_db, other_id)
        for profile, before in zip(got["tables"]["Mental_Models"], rows["Mental_Models"], strict=True):
            # A profile rewritten after the target turn is emptied, for the next pass to write.
            profile["summary"] = profile["summary"] or before["summary"]
        assert SessionStateCanonicalizer.diff(reference, got) == []
        assert guild.store.get_at(other_db, other_id, "rank") == 4
        assert guild.journal.state_at(other_db, other_id, "joined") == 4

    same(db, fork_save(db, save_id, at_turn=4))
    session.rewind(4)
    same(db, save_id)
    archive = env["tmp_path"] / "game.axiomsave"
    pack_save(env["uni_db"], save_id, archive)
    unpacked = unpack_save(archive, env["uni_db"], force=True)
    same(unpacked["db_path"], unpacked["save_id"])


def test_a_container_inside_another_is_found_not_created_again(isolated_harness_env):  # noqa: F811
    save = create_save(isolated_harness_env["uni_db"], "Hero", "Normal")
    who = {"holder_kind": "entity", "holder_id": "player"}
    llm = ScriptedLLMBackend([
        ScriptedTurnResponse(["Bags."], {"elapsed_minutes": 5, "inventory_changes": [
            {"action": "add", "item_id": "satchel", "is_container": True, **who},
            {"action": "add", "item_id": "pouch", "is_container": True, "container_id": "satchel", **who},
            {"action": "add", "item_id": "ring", "container_id": "pouch", **who}]}),
        ScriptedTurnResponse(["Coin in, ring out."], {"elapsed_minutes": 5, "inventory_changes": [
            {"action": "add", "item_id": "coin", "container_id": "pouch", **who},
            {"action": "remove", "item_id": "ring", "container_id": "pouch", **who}]}),
    ])
    session = Session(save["db_path"], save["save_id"], llm=llm, time_llm=llm)

    def bag():
        state = SessionStateCanonicalizer.canonicalize(save["db_path"], save["save_id"])
        return [_shape(r["items"]) for r in state["inventory"] if r["holder_id"] == "player"]

    session.take_turn("I pack.")
    assert bag() == [{"Satchel": {"Pouch": {"Ring": {}}}}]
    session.take_turn("I pay.")
    assert bag() == [{"Satchel": {"Pouch": {"Coin": {}}}}]
