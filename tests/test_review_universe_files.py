"""Universes survive being edited, packed and named (hostile review of 2026-12-24, lot A)."""

import json
import shutil
import sqlite3
import zipfile
from contextlib import closing
from pathlib import Path

import pytest

from axiom.compile import compile_universe

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture
def myria(tmp_path):
    src = tmp_path / "library" / "Myria"
    shutil.copytree(REPO / "universes" / "Myria", src, ignore=shutil.ignore_patterns(".axiom-cache"))
    (src / "assets").mkdir()
    (src / "assets" / "map.png").write_bytes(b"png")
    (src / "notes.txt").write_text("mine", encoding="utf-8")
    (src / ".gitignore").write_text(".axiom-cache/\nprivate/\n", encoding="utf-8")
    (src / "entities" / "ghost.toml").write_text(
        'entity_id="ghost"\nentity_type="npc"\nname="Ghost"\ndescription="d"\nis_active=false\n', encoding="utf-8")
    (src / "types").mkdir(exist_ok=True)
    (src / "types" / "types.toml").write_text(
        '[[types]]\ntype_id="robot"\nname="Robot"\nrole="npc"\ndescription=""\n', encoding="utf-8")
    (src / "entities" / "r2.toml").write_text(
        'entity_id="r2"\nentity_type="robot"\nname="R2"\ndescription="d"\n[stats]\nHealth="33.125"\n', encoding="utf-8")
    return src


def _tree(src):
    return {
        p.relative_to(src).as_posix(): p.read_bytes() for p in src.rglob("*")
        if p.is_file() and p.relative_to(src).parts[0] != ".axiom-cache"
    }


def _studio_round_trip(db):
    """What the desktop Studio does when Save is clicked without touching anything."""
    from mods.axiom.ui.qt.ui.widgets.entity_editor import EntityEditorWidget
    from mods.axiom.ui.qt.ui.widgets.map_editor import MapEditorWidget
    from mods.axiom.ui.qt.ui.widgets.rule_editor import RuleEditorWidget
    from mods.axiom.ui.qt.ui.widgets.stat_definition_editor import StatDefinitionEditorWidget
    from workers.db_tasks import LoadFullUniverseTask, SaveFullUniverseTask

    loaded = LoadFullUniverseTask(str(db)).execute()
    entities, rules, lore, meta, stats, events, setup = loaded[:7]
    stat_ed, ent_ed, rule_ed, map_ed = (
        StatDefinitionEditorWidget(), EntityEditorWidget(), RuleEditorWidget(), MapEditorWidget())
    stat_ed.populate(stats)
    ent_ed.set_stat_definitions(stats)
    ent_ed.populate(entities)
    rule_ed.set_stat_definitions(stats)
    rule_ed.populate(rules)
    map_ed.populate(loaded[9], loaded[10])
    for row in range(ent_ed._table.rowCount()):
        ent_ed._table.setCurrentCell(row, 0)
    for row in range(rule_ed._table.rowCount()):
        rule_ed._table.setCurrentCell(row, 0)
    locations, links = map_ed.collect_data()
    SaveFullUniverseTask(
        str(db), ent_ed.collect_data(), rule_ed.collect_data(), meta, lore, stat_ed.collect_data(),
        events, setup, locations, links,
    ).execute()


def test_saving_myria_in_the_studio_unchanged_changes_nothing(qtbot, myria):
    before_params = _params(compile_universe(myria))
    files = _tree(myria)
    db = myria / ".axiom-cache" / "universe.db"
    _studio_round_trip(db)
    assert _params(db) == before_params
    after = _tree(myria)
    assert set(files) == set(after)
    for name in ("README.md", "notes.txt", "assets/map.png", ".gitignore"):
        assert after[name] == files[name]
    assert b'"robot"' in after["entities/r2.toml"] and b"33.125" in after["entities/r2.toml"]
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute("SELECT is_active FROM Entities WHERE entity_id='ghost'").fetchone() == (0,)


def _params(db):
    with closing(sqlite3.connect(db)) as conn:
        return {k: json.loads(v) for k, v in conn.execute("SELECT stat_id, parameters FROM Stat_Definitions")}


def test_nested_conditions_and_edited_bounds(qtbot):
    from mods.axiom.ui.qt.ui.widgets.rule_editor import RuleEditorWidget
    from mods.axiom.ui.qt.ui.widgets.stat_definition_editor import StatDefinitionEditorWidget

    group = {"operator": "OR", "clauses": [
        {"stat": "Gold", "comparator": ">", "value": "5"}, {"stat": "HP", "comparator": "<", "value": "1"}]}
    editor = RuleEditorWidget()
    editor.populate([{"rule_id": "r", "priority": 0, "target_entity": "*", "actions": [],
                      "conditions": {"operator": "AND", "clauses": [group]}}])
    editor._table.setCurrentCell(0, 0)
    assert editor.collect_data()[0]["conditions"]["clauses"] == [group]
    assert "Gold > 5 OR HP < 1" in editor._cond_table.item(0, 0).text()

    stats = StatDefinitionEditorWidget()
    stats.populate([{"stat_id": "coin", "name": "Coin", "value_type": "numeric", "description": "",
                     "parameters": {"min": 0, "start": 50, "temporary": True}}])
    assert stats.collect_data()[0]["parameters"] == {"min": 0, "start": 50, "temporary": True}
    stats._table.item(0, 4).setText("min:0, max:9")
    assert stats.collect_data()[0]["parameters"] == {"min": 0, "max": 9, "start": 50, "temporary": True}


def test_map_editor_keeps_names_positions_and_distances(qtbot):
    from mods.axiom.ui.qt.ui.widgets.map_editor import (
        LocationNodeItem, MapEditorWidget, ScientificDistanceEntryDialog)

    editor = MapEditorWidget()
    qtbot.addWidget(editor)
    locs = [{"location_id": i, "name": i, "scale": "city", "parent_id": p, "x": 0, "y": 0}
            for i, p in (("a", None), ("b", None), ("c", "a"))]
    editor.populate(locs, [])
    editor._tree_model.item(0, 0).setText("Alpha")
    node = next(n for n in editor._scene.items() if isinstance(n, LocationNodeItem) and n.location_id == "b")
    node.setPos(40, 50)
    editor._selected_parent_id = "a"
    editor._refresh_scene()
    saved = {l["location_id"]: l for l in editor.collect_data()[0]}
    assert saved["a"]["name"] == "Alpha" and (saved["b"]["x"], saved["b"]["y"]) == (40, 50)
    for km in (0, 7, 100, 12345, 50000, 3 * 10**9):
        dialog = ScientificDistanceEntryDialog(None, km)
        qtbot.addWidget(dialog)
        assert dialog.get_value() == km


def test_replace_map_accepts_any_order_and_repairs(tmp_path):
    from axiom.db_helpers import replace_map
    from axiom.schema import create_universe_db

    db = tmp_path / "u.db"
    create_universe_db(str(db))
    loc = lambda i, p=None: {"location_id": i, "name": i, "scale": "city", "parent_id": p}
    with closing(sqlite3.connect(db)) as conn:
        conn.execute("PRAGMA foreign_keys=ON;")
        replace_map(conn, [loc("child", "top"), loc("top"), loc("lost", "gone"), loc("x", "y"), loc("y", "x")],
                    [{"source_id": "top", "target_id": "child", "distance_km": 1},
                     {"source_id": "top", "target_id": "child", "distance_km": 2},
                     {"source_id": "top", "target_id": "nowhere", "distance_km": 3}])
        conn.commit()
        rows = dict(conn.execute("SELECT location_id, parent_id FROM Locations"))
        assert rows["child"] == "top" and rows["lost"] is None and set(rows) == {"child", "top", "lost", "x", "y"}
        assert conn.execute("SELECT distance_km FROM Location_Connections").fetchall() == [(2,)]


def test_pack_keeps_games_and_ships_no_private_copy(tmp_path, myria):
    from axiom.cli.main import main
    from axiom.package import pack_universe

    db = compile_universe(myria)
    with closing(sqlite3.connect(db)) as conn:
        conn.execute("INSERT INTO Saves (save_id, player_name, difficulty, last_updated) "
                     "VALUES ('s', 'Old hero', 'Normal', '2026-01-01')")
        conn.commit()
    backups = myria / ".axiom-cache" / "auto_backups"
    backups.mkdir()
    shutil.copyfile(db, backups / "rewind_universe.db")
    toml = myria / "universe.toml"
    toml.write_text(toml.read_text(encoding="utf-8") + "\n# edited\n", encoding="utf-8")

    out = pack_universe(myria, myria / "out.axiom")
    pack_universe(myria, out)
    assert main(["compile", str(myria), "--force"]) == 0
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute("SELECT player_name FROM Saves").fetchall() == [("Old hero",)]
    names = zipfile.ZipFile(out).namelist()
    assert not [n for n in names if "backup" in n or n.endswith(".axiom")]
    assert ".axiom-cache/universe.db" in names and "notes.txt" in names


def test_two_universes_never_share_a_name(tmp_path, myria):
    from axiom.library import universe_name_taken
    from axiom.package import _unique_name

    library = myria.parent
    (library / "Flat.db").touch()
    assert universe_name_taken(library, "Myria") and universe_name_taken(library, "Flat")
    assert _unique_name(library, "Flat") == "Flat_1" and _unique_name(library, "New") == "New"
