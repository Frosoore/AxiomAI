"""AI answers and shared universes are checked before they are stored (hostile review, 2026-12-24)."""

import sqlite3
from contextlib import closing

import pytest

from axiom.backends.base import LLMResponse
from axiom.compile import CompileError, compile_universe
from axiom.populate import populate_entities, populate_events, populate_map

UNIVERSE = '[meta]\nname = "U"\n'


@pytest.fixture
def universe(tmp_path):
    src = tmp_path / "U"
    src.mkdir()
    (src / "universe.toml").write_text(UNIVERSE, encoding="utf-8")
    return src


class AI:
    def __init__(self, answer):
        self.answer = answer

    def complete(self, *_args, **_kwargs):
        return LLMResponse(content="", narrative_text="", tool_call=self.answer)


def _rows(db, sql):
    with closing(sqlite3.connect(db)) as conn:
        return conn.execute(sql).fetchall()


def test_populate_survives_wrong_values_and_the_universe_still_compiles(universe):
    db = str(compile_universe(universe))
    populate_events(db, llm=AI([
        "just a sentence", {"title": "Eclipse", "trigger_minute": "day 3", "description": None},
        {"title": None, "event_id": "feast", "trigger_minute": "120"},
    ]))
    populate_entities(db, llm=AI([None, {"name": "Zed", "stats": None, "description": None}, {"name": None}]))
    populate_map(db, llm=AI({"locations": [
        {"location_id": "inn", "name": "Inn", "parent_id": "town", "x": "left"},
        {"location_id": "town", "name": "Town", "parent_id": "nowhere"},
    ], "connections": [{"source_id": "inn", "target_id": "town", "distance_km": None}]}))
    db = str(compile_universe(universe, force=True))
    assert dict(_rows(db, "SELECT event_id, trigger_minute FROM Scheduled_Events")) == {"feast": 120}  # "day 3" would fire at once
    assert _rows(db, "SELECT name, description FROM Entities") == [("Zed", "")]
    assert dict(_rows(db, "SELECT location_id, parent_id FROM Locations")) == {"inn": "town", "town": None}


def test_a_wrong_value_names_the_place_to_look_at(universe):
    (universe / "events").mkdir()
    (universe / "events" / "e.toml").write_text('event_id="e"\ntitle="t"\ntrigger_minute="soon"\n', encoding="utf-8")
    with pytest.raises(CompileError, match="events/"):
        compile_universe(universe)


@pytest.mark.parametrize("path", ["../secret.txt", "{abs}"])
def test_a_universe_cannot_read_a_file_outside_its_folder(universe, path):
    secret = universe.parent / "secret.txt"
    secret.write_text("my key", encoding="utf-8")
    path = path.replace("{abs}", secret.as_posix())
    (universe / "universe.toml").write_text(UNIVERSE + f'[narrative]\nglobal_lore_file = "{path}"\n', encoding="utf-8")
    with pytest.raises(CompileError, match="must stay in the universe folder"):
        compile_universe(universe)
