"""Mods are told when a game is changed outside a turn (TICKET-133, DOC §6.1)."""

from __future__ import annotations

import pytest

from axiom.db_helpers import create_new_save
from axiom.events import EventSourcer
from axiom.kernel.context import ModContext
from axiom.kernel.registry import KernelRegistry, get_active_registry, set_active_registry
from axiom.regenerate import append_variant
from axiom.saves import apply_correction
from axiom.schema import create_universe_db, get_connection


@pytest.fixture
def game(tmp_path):
    db = str(tmp_path / "u.db")
    create_universe_db(db)
    save_id = create_new_save(db, "Aria", "Normal")
    with get_connection(db) as conn:
        conn.execute("INSERT INTO Entities (entity_id, entity_type, name) VALUES ('aria', 'player', 'Aria');")
    EventSourcer(db).append_event(save_id, 1, "user_input", "aria", {"text": "I wait."})
    EventSourcer(db).append_event(save_id, 1, "narrative_text", "world", {"active": 0, "variants": ["One.", "Two."]})
    previous = get_active_registry()
    registry = KernelRegistry()
    seen: list = []
    ctx = ModContext("test.listener", registry)
    ctx.register_hook("axiom.session:on_narrative_edited", lambda e: seen.append((e.save_id, e.turn_id, e.text)))
    ctx.register_hook("axiom.session:on_state_edited", lambda e: seen.append((e.save_id, e.turn_id, e.parts)))
    yield db, save_id, seen, registry
    set_active_registry(previous)


def test_variant_switch_regeneration_and_message_edit(game):
    db, save_id, seen, _ = game
    from workers.db_tasks import UpdateVariantTask

    assert UpdateVariantTask(db, save_id, 1, 1).execute() == "Two."
    append_variant(db, save_id, 1, "Three.")
    EventSourcer(db).update_event_payload(save_id, 1, "narrative_text", {"text": "Mine."})
    EventSourcer(db).update_event_payload(save_id, 1, "user_input", {"text": "Not a narration."})
    EventSourcer(db).update_event_payload(save_id, 9, "narrative_text", {"text": "No such turn."})
    assert seen == [(save_id, 1, "Two."), (save_id, 1, "Three."), (save_id, 1, "Mine.")]


def test_state_correction_names_what_changed(game):
    db, save_id, seen, _ = game
    apply_correction(db, save_id, {"entities": {"aria": {"hp": "5"}}})
    apply_correction(db, save_id, {"entities": {"aria": {"hp": "5"}}})  # nothing changes
    apply_correction(db, save_id, {"session_lore": [{"name": "Gate", "content": "Old."}]})
    assert seen == [(save_id, 1, ("entities",)), (save_id, 1, ("session_lore",))]


def test_canonize_in_the_save(game):
    db, save_id, seen, _ = game
    from axiom.canonize import _insert_session_canon

    _insert_session_canon(db, [{"name": "Kael"}], [], origin_turn=1, save_id=save_id)
    _insert_session_canon(db, [{"name": "Kael"}], [], origin_turn=1, save_id=save_id)  # already there
    assert seen == [(save_id, 1, ("entities",))]


def test_a_faulty_listener_does_not_break_the_edit(game):
    db, save_id, seen, registry = game
    ModContext("test.broken", registry).register_hook("axiom.session:on_narrative_edited", lambda e: 1 / 0)
    assert EventSourcer(db).update_event_payload(save_id, 1, "narrative_text", {"text": "Kept."})
    assert seen == [(save_id, 1, "Kept.")] and "test.broken" in registry.get_faulted_mods()


def test_the_semantic_memory_follows_the_variant(game, monkeypatch, tmp_path):
    """Switching variant used to leave the previous text in the memory (Qt and web)."""
    db, save_id, _, registry = game
    from mods.axiom.rag import main as rag

    class Memory:
        calls: list = []

        def update_turn_narrative(self, *args):
            self.calls.append(args)

    service, memory = rag.RagService(tmp_path / "vectors"), Memory()
    monkeypatch.setattr(rag, "get_rag_service", lambda: service)
    rag.init(ModContext("axiom.rag", registry))
    EventSourcer(db).update_event_payload(save_id, 1, "narrative_text", {"active": 1, "variants": ["One.", "Two."]})
    assert Memory.calls == [] and not (tmp_path / "vectors").exists()  # no memory yet: none is created
    service.set_vector_memory(save_id, memory)
    EventSourcer(db).update_event_payload(save_id, 1, "narrative_text", {"active": 1, "variants": ["One.", "Two."]})
    assert Memory.calls == [(save_id, 1, "Two.")]
