"""The turn is a mod (M2): any pipeline, official or not, plays and regenerates a turn."""

from __future__ import annotations

import json

import pytest

from axiom.kernel import NoTurnPipelineInstalledError
from axiom.kernel.context import ModContext
from axiom.kernel.registry import KernelRegistry
from axiom.regenerate import regenerate_variant
from axiom.schema import create_universe_db, get_connection
from axiom.session import Session
from axiom.turn_batch import TurnWriteBatch
from axiom.turn_result import ArbitratorResult


class _LLM:
    def __init__(self, *tokens: str) -> None:
        self.tokens = tokens or ("New prose.",)
        self.prompts: list[list[dict]] = []

    def stream_tokens(self, messages, **kwargs):
        self.prompts.append(messages)
        yield from self.tokens


@pytest.fixture
def db(tmp_path):
    path = str(tmp_path / "u.db")
    create_universe_db(path)
    with get_connection(path) as conn:
        conn.execute(
            "INSERT INTO Saves (save_id, player_name, difficulty, last_updated) "
            "VALUES ('s', 'Hero', 'Normal', '2026-01-01');"
        )
        conn.execute(
            "INSERT INTO Event_Log (save_id, turn_id, event_type, target_entity, payload) "
            "VALUES ('s', 1, 'narrative_text', 'system', ?);",
            (json.dumps({"active": 0, "variants": ["Old."]}),),
        )
        conn.commit()
    return path


def _variants(db: str, turn_id: int = 1) -> list[str]:
    with get_connection(db) as conn:
        row = conn.execute(
            "SELECT payload FROM Event_Log WHERE turn_id = ? AND event_type = 'narrative_text';", (turn_id,)
        ).fetchone()
    return json.loads(row[0])["variants"]


def test_third_party_pipeline_plays_and_regenerates_without_axiom_turn(db):
    reg = KernelRegistry(activate=False)
    mod = ModContext("someone.turn", reg)

    def play(step):
        batch = TurnWriteBatch()
        batch.stage_event("user_input", {"text": step.input}, target_entity="player")
        batch.stage_event("narrative_text", {"active": 0, "variants": ["Mine."]}, target_entity="system")
        step.result = ArbitratorResult(narrative_text="Mine.", batch=batch)

    mod.register_hook("axiom.kernel:execute_step", play)
    mod.register_hook("axiom.kernel:regenerate_step", lambda step: setattr(step, "result", f"Again: {step.input}"))

    session = Session(db, "s", llm=_LLM(), kernel_registry=reg)
    assert session.take_turn("I wait.").narrative_text == "Mine."
    assert _variants(db, session.turn_id) == ["Mine."]
    assert session.regenerate_variant(session.turn_id, [], "I wait.") == "Again: I wait."
    assert _variants(db, session.turn_id) == ["Mine.", "Again: I wait."]


def test_minimal_chat_regenerates_free_text(db):
    from mods.axiom.minimal_chat.main import init

    reg = KernelRegistry(activate=False)
    init(ModContext("axiom.minimal_chat", reg))
    llm = _LLM("Here:\n", "~~~json\n{\"a\": 1}\n~~~")
    seen: list[str] = []
    history = [
        {"event_type": "user_input", "payload": {"text": "Hello"}},
        {"event_type": "narrative_text", "payload": {"active": 0, "variants": ["Hi."]}},
    ]
    out = regenerate_variant(llm, db, "s", 1, history, "Be brief.", "JSON?", registry=reg, on_token=seen.append)

    assert out == "".join(seen) == "Here:\n~~~json\n{\"a\": 1}\n~~~"  # nothing is stripped
    assert llm.prompts[0] == [
        {"role": "system", "content": "Be brief."},
        {"role": "user", "content": "Hello"},
        {"role": "assistant", "content": "Hi."},
        {"role": "user", "content": "JSON?"},
    ]
    assert _variants(db) == ["Old.", out]


def test_regenerate_memory_sections_follow_the_declared_order(db):
    from mods.axiom.turn.main import init

    reg = KernelRegistry(activate=False)
    init(ModContext("axiom.turn", reg))
    mod = ModContext("some.memory", reg)
    mod.contribute_slot("axiom.turn:prompt_sections", ("late", "rag", 0, "SECOND", 2))
    mod.contribute_slot("axiom.turn:prompt_sections", ("early", "rag", 0, "FIRST", 1))
    llm = _LLM()
    regenerate_variant(llm, db, "s", 1, [], "World.", "I look.", registry=reg)
    user = next(m["content"] for m in llm.prompts[0] if m["role"] == "user")
    assert -1 < user.index("FIRST") < user.index("SECOND")


def test_regenerate_llm_error_reaches_the_caller(db):
    from mods.axiom.turn.main import init

    class _Down:
        def stream_tokens(self, messages, **kwargs):
            raise ConnectionError("LLM unreachable")
            yield  # pragma: no cover

    reg = KernelRegistry(activate=False)
    init(ModContext("axiom.turn", reg))
    with pytest.raises(ConnectionError, match="LLM unreachable"):
        regenerate_variant(_Down(), db, "s", 1, [], "World.", "I look.", registry=reg)
    assert _variants(db) == ["Old."]


def test_regenerate_without_pipeline_says_so(db):
    with pytest.raises(NoTurnPipelineInstalledError):
        regenerate_variant(_LLM(), db, "s", 1, [], "World.", "I look.", registry=KernelRegistry(activate=False))
    assert _variants(db) == ["Old."]


def test_two_pipelines_only_one_writes_the_variant(db):
    reg = KernelRegistry(activate=False)
    calls: list[str] = []
    for mod_id in ("a.turn", "b.turn"):
        def write(step, mod_id=mod_id):
            calls.append(mod_id)
            step.result = mod_id
        ModContext(mod_id, reg).register_hook("axiom.kernel:regenerate_step", write)
    reg.set_mod_order(["a.turn", "b.turn"])
    assert regenerate_variant(_LLM(), db, "s", 1, [], "World.", "I look.", registry=reg) == "b.turn"
    assert calls == ["b.turn"]


def test_two_pipelines_only_one_plays_the_turn(db):
    """TICKET-149: a second pipeline used to play the same turn too (two LLM calls)."""
    reg = KernelRegistry(activate=False)
    calls: list[str] = []
    for mod_id in ("a.turn", "b.turn"):
        def play(step, mod_id=mod_id):
            calls.append(mod_id)
            batch = TurnWriteBatch()
            batch.stage_event("narrative_text", {"active": 0, "variants": [mod_id]}, target_entity="system")
            step.result = ArbitratorResult(narrative_text=mod_id, batch=batch)
        ModContext(mod_id, reg).register_hook("axiom.kernel:execute_step", play)
    reg.set_mod_order(["a.turn", "b.turn"])
    session = Session(db, "s", llm=_LLM(), kernel_registry=reg)
    assert session.take_turn("I wait.").narrative_text == "b.turn" and calls == ["b.turn"]


def test_play_only_pipeline_gets_a_clear_error(db):
    reg = KernelRegistry(activate=False)
    ModContext("someone.turn", reg).register_hook("axiom.kernel:execute_step", lambda step: None)
    with pytest.raises(NoTurnPipelineInstalledError, match="does not support regeneration"):
        regenerate_variant(_LLM(), db, "s", 1, [], "World.", "I look.", registry=reg)


def test_wrong_result_type_never_reaches_the_save(db):
    reg = KernelRegistry(activate=False)
    ModContext("someone.turn", reg).register_hook(
        "axiom.kernel:regenerate_step",
        lambda step: setattr(step, "result", ArbitratorResult(narrative_text="Hi")),
    )
    with pytest.raises(TypeError, match="ArbitratorResult"):
        regenerate_variant(_LLM(), db, "s", 1, [], "World.", "I look.", registry=reg)
    assert _variants(db) == ["Old."]


def test_step_given_to_the_pipeline_is_usable(db):
    """No None sampler, and patches are frozen while the variant is written."""
    from axiom.kernel.patcher import is_patching_locked

    seen: list = []

    def write(step):
        seen.extend([step.temperature, step.top_p, step.min_p, step.dry_multiplier, is_patching_locked()])
        step.result = "ok"

    reg = KernelRegistry(activate=False)
    ModContext("someone.turn", reg).register_hook("axiom.kernel:regenerate_step", write)
    regenerate_variant(_LLM(), db, "s", 1, [], "World.", "I look.", registry=reg)
    assert all(isinstance(value, float) for value in seen[:4]) and seen[4] is True
    assert not is_patching_locked()


def test_empty_token_does_not_fault_a_stream_filter(db):
    from mods.axiom.turn.main import init

    reg = KernelRegistry(activate=False)
    init(ModContext("axiom.turn", reg))
    ModContext("some.filter", reg).contribute_slot("axiom.turn:stream_filter", lambda tok: tok[0].upper() + tok[1:])
    shown: list[str] = []
    regenerate_variant(
        _LLM("", "hello ", "", "you"), db, "s", 1, [], "W.", "I look.", registry=reg, on_token=shown.append
    )
    assert shown == ["Hello ", "You"] and not reg.get_faulted_mods()


def test_regenerated_turn_sees_the_state_it_started_from(db, monkeypatch):
    """TICKET-129: the inventory and memories the turn itself produced are not shown."""
    import mods.axiom.inventory.main as inventory
    import mods.axiom.living_memory.main as memory
    from axiom.config import AppConfig
    from mods.axiom.inventory.inventory import add_item, snapshot_inventory
    from mods.axiom.living_memory.facts import Fact, insert_facts
    from mods.axiom.turn.main import init

    monkeypatch.setattr("axiom.config.load_config", lambda: AppConfig(memory_mode="living"))
    with get_connection(db) as conn:
        conn.execute(
            "INSERT INTO Entities (entity_id, name, entity_type, description, is_active) "
            "VALUES ('player', 'Hero', 'player', '', 1);"
        )
        add_item(conn, "s", "torch", holder_id="player", name="Old Torch")
        snapshot_inventory(conn, "s", 0)
        add_item(conn, "s", "crown", holder_id="player", name="Stolen Crown")
        snapshot_inventory(conn, "s", 1)
        conn.commit()
    insert_facts(db, "s", 0, [Fact(statement="The door is locked.")])
    insert_facts(db, "s", 1, [Fact(statement="The king was robbed.")])

    reg = KernelRegistry(activate=False)
    init(ModContext("axiom.turn", reg))
    ModContext("axiom.inventory", reg).contribute_slot(
        "axiom.turn:prompt_sections", inventory.build_inventory_prompt_section)
    ModContext("axiom.living_memory", reg).contribute_slot(
        "axiom.turn:prompt_sections", memory.build_living_memory_prompt_section)
    llm = _LLM()
    regenerate_variant(llm, db, "s", 1, [], "World.", "I steal it.", registry=reg)
    prompt = "\n".join(m["content"] for m in llm.prompts[0])
    assert "Old Torch" in prompt and "The door is locked." in prompt
    assert "Stolen Crown" not in prompt and "The king was robbed." not in prompt


def test_empty_variant_is_refused(db):
    """TICKET-148: a JSON-only answer must not replace the text with nothing."""
    from mods.axiom.turn.main import init

    reg = KernelRegistry(activate=False)
    init(ModContext("axiom.turn", reg))
    with pytest.raises(RuntimeError, match="no text"):
        regenerate_variant(_LLM('~~~json\n{"a": 1}\n~~~'), db, "s", 1, [], "W.", "I look.", registry=reg)
    assert _variants(db) == ["Old."]


@pytest.mark.parametrize("raw, kept", [
    ('He says {"well": ok} then leaves.', 'He says {"well": ok} then leaves.'),
    ('He nods. {"state_changes": [{"a": "}"}]}', "He nods."),
    ('He nods. {"state_changes": [', "He nods."),
    ('Odd {"x": 1} sign.\n{"tag": "dialogue"}', 'Odd {"x": 1} sign.'),
    ('He nods.\n~~~json\n{"a": {"b": 1}}\n~~~\nThen leaves.', "He nods.\nThen leaves."),
    ('He nods.\n```json\n{"a": 1', "He nods."),
])
def test_strip_json_keeps_the_prose(raw, kept):
    from mods.axiom.turn.regenerate import strip_json_block

    assert strip_json_block(raw) == kept


def test_turn_mod_works_from_an_axmod_archive(tmp_path):
    """The turn is now several files: they must load from the archive, not from the repo."""
    import subprocess
    import sys
    import zipfile
    from pathlib import Path

    repo = Path(__file__).resolve().parent.parent
    (tmp_path / "site").mkdir()
    (tmp_path / "site" / "axiom").symlink_to(repo / "axiom", target_is_directory=True)
    archive = tmp_path / "axiom.turn.axmod"
    with zipfile.ZipFile(archive, "w") as zf:
        for path in (repo / "mods" / "axiom.turn").rglob("*"):
            if path.is_file() and "__pycache__" not in path.parts:
                zf.write(path, path.relative_to(repo / "mods" / "axiom.turn"))
    script = (
        "import sys\n"
        "from axiom.kernel.loader import load_mod_from_archive\n"
        "from axiom.kernel.registry import KernelRegistry\n"
        "reg = KernelRegistry()\n"
        "load_mod_from_archive(sys.argv[1], reg)\n"
        "assert reg.has_hook('axiom.kernel:execute_step') and reg.has_hook('axiom.kernel:regenerate_step')\n"
        "print(sys.modules['mods.axiom.turn.arbitrator'].__file__)\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script, str(archive)],
        cwd=tmp_path / "site", capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert str(repo / "mods") not in result.stdout
