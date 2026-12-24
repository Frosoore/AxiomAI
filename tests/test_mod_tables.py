"""The mods create their own tables; the kernel only runs their functions (TICKET-136)."""

from __future__ import annotations

import sqlite3

import pytest

from axiom import storage_registry as sr
from axiom.db_helpers import create_new_save, load_saves
from axiom.kernel.manifest import ManifestError, parse_manifest_string
from axiom.schema import create_universe_db, get_connection, migrate_schema

_MOD_TABLES = (
    "Facts", "Observations", "Mental_Models", "Timeline", "Fired_Scheduled_Events",
    "Active_Modifiers", "Modifier_Snapshots", "Item_Instances", "Inventory_Snapshots", "Items_Inventory",
)


def _tables(db):
    with sqlite3.connect(db) as conn:
        return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table';")}


@pytest.fixture
def db(tmp_path):
    path = str(tmp_path / "u.db")
    create_universe_db(path)
    return path


def test_old_database_gets_the_tables_back(db):
    with sqlite3.connect(db) as conn:
        for table in _MOD_TABLES:
            conn.execute(f"DROP TABLE {table};")
    migrate_schema(db)
    assert set(_MOD_TABLES) <= _tables(db)


def test_rewind_and_fork_work_on_a_database_without_mod_tables(db):
    save_id = create_new_save(db, "Aria", "Normal")
    with sqlite3.connect(db) as conn:
        for table in _MOD_TABLES:
            conn.execute(f"DROP TABLE {table};")
    with get_connection(db) as conn:
        sr.execute_rewind(conn, save_id, 0, external=False)
    assert set(_MOD_TABLES) <= _tables(db)


def test_flat_bag_is_taken_over_once(db):
    save_id = create_new_save(db, "Aria", "Normal")
    with sqlite3.connect(db) as conn:
        conn.execute("DROP TABLE Item_Instances;")
        conn.execute("INSERT INTO Entities (entity_id, entity_type, name) VALUES ('aria', 'player', 'Aria');")
        conn.execute("INSERT INTO Items_Inventory VALUES (?, 'aria', 'old_rope', 2);", (save_id,))
    load_saves(db)
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT item_id, quantity FROM Item_Instances;").fetchall() == [("old_rope", 2)]
        conn.execute("DELETE FROM Item_Instances;")  # the player dropped everything
    load_saves(db)
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM Item_Instances;").fetchone()[0] == 0


def test_a_broken_mod_table_does_not_prevent_the_others(db):
    def broken(conn):
        conn.execute("CREATE TABLE Half_Done (a);")
        raise RuntimeError("bug")

    before = sr.CORE_STORAGE_REGISTRY[:]
    sr.get_mod_tables()
    with sr._REGISTRY_LOCK:
        sr.CORE_STORAGE_REGISTRY.insert(0, sr.TableStorageSpec(
            "Half_Done", sr.StoragePolicy.CUSTOM, create_table=broken, owner="someone.broken"))
    try:
        with sqlite3.connect(db) as conn:
            conn.execute("DROP TABLE Facts;")
            conn.execute("INSERT INTO Universe_Meta VALUES ('k', 'v');")
            sr.create_mod_tables(conn)
        assert "Facts" in _tables(db) and "Half_Done" not in _tables(db)
        with sqlite3.connect(db) as conn:
            assert conn.execute("SELECT value FROM Universe_Meta WHERE key='k';").fetchone() == ("v",)
    finally:
        sr.CORE_STORAGE_REGISTRY[:] = before or sr.CORE_STORAGE_REGISTRY[1:]


def test_manifest_create_key():
    base = '[mod]\nid = "a.b"\nversion = "1.0.0"\naxiom_api = 1\nname = "B"\n[storage]\n'
    ok = parse_manifest_string(base + 'x = { policy = "custom", table = "X", create = "tables:make" }')
    assert ok.storage["x"]["create"] == "tables:make"
    for bad in ('x = { policy = "custom", create = "tables:make" }', 'x = { policy = "custom", table = "X", create = "oops" }'):
        with pytest.raises(ManifestError, match="create"):
            parse_manifest_string(base + bad)


def test_kernel_schema_names_no_mod_table():
    from pathlib import Path

    source = (Path(sr.__file__).parent / "schema.py").read_text(encoding="utf-8")
    assert not [t for t in _MOD_TABLES if f"TABLE IF NOT EXISTS {t} " in source or f'"{t}"' in source]


def test_a_create_that_commits_does_not_lock_the_save(tmp_path, monkeypatch):
    import sqlite3
    from types import SimpleNamespace

    def script(conn):
        conn.executescript("CREATE TABLE IF NOT EXISTS Scripted (a);")

    def commit_then_fail(conn):
        conn.commit()
        raise RuntimeError("boom")

    specs = [SimpleNamespace(create_table=f, table_name="T", owner="x.y") for f in (script, commit_then_fail)]
    monkeypatch.setattr(sr, "_specs", lambda: specs)
    with sqlite3.connect(tmp_path / "s.db") as conn:
        sr.create_mod_tables(conn)
        assert conn.execute("SELECT COUNT(*) FROM Scripted;").fetchone()[0] == 0
