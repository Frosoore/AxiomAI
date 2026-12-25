"""A game whose mod is not installed any more, or not on this computer (reports of the
modpacks agent, TICKET-170): its data follows the game all the same."""

import sqlite3

import pytest

from axiom.schema import get_connection
from axiom.storage_registry import StoragePolicy, TableStorageSpec, execute_fork, execute_rewind, register_table_storage, unregister_storage
from tests.test_turn_changes import play  # noqa: F401  (fixture)


@pytest.fixture
def diary(play):  # noqa: F811
    """A game of three turns with a mod that writes one page a turn, then uninstalled."""
    db, sid = play.session.db_path, play.session.save_id
    spec = TableStorageSpec(
        table_name="Test_Diary", policy=StoragePolicy.STEP_KEYED, is_runtime=True, step_column="turn_id",
        columns=("save_id", "turn_id", "page"), owner="test.diary")
    register_table_storage(spec)
    try:
        for _ in range(3):
            play("Nothing.")
        with get_connection(db) as conn:
            conn.execute("CREATE TABLE Test_Diary (save_id TEXT, turn_id INTEGER, page TEXT, PRIMARY KEY (save_id, turn_id));")
            conn.executemany("INSERT INTO Test_Diary VALUES (?, ?, ?);", [(sid, t, f"page {t}") for t in (1, 2, 3)])
            execute_rewind(conn, sid, 3, external=False)  # as any opening of the game: the table is written down
    finally:
        unregister_storage(spec)
    return db, sid


def _pages(db, save_id):
    with get_connection(db) as conn:
        return [r[0] for r in conn.execute("SELECT turn_id FROM Test_Diary WHERE save_id = ? ORDER BY 1;", (save_id,))]


def test_the_table_of_an_absent_mod_goes_back_with_the_game(play, diary):  # noqa: F811
    play.session.rewind(1)
    assert _pages(*diary) == [1]


def test_a_copy_and_a_new_identity_take_its_rows_along(play, diary, tmp_path):  # noqa: F811
    from axiom.savestore import duplicate_save

    db, sid = diary
    with get_connection(db) as conn:
        conn.execute("INSERT INTO Saves (save_id, player_name, difficulty, last_updated) VALUES ('copy', 'B', 'Normal', '');")
        execute_fork(conn, sid, "copy", 2, external=False)
        assert conn.execute("SELECT count(*) FROM Test_Diary WHERE save_id = 'copy';").fetchone()[0] == 2
        conn.rollback()
    twin = duplicate_save(tmp_path / "myria.db", sid)
    assert _pages(twin["db_path"], twin["save_id"]) == [1, 2, 3] and _pages(twin["db_path"], sid) == []


def test_a_forged_list_of_tables_touches_nothing_else(play, diary):  # noqa: F811
    """The list comes from the file of the game, which may come from anybody."""
    db, sid = diary
    with get_connection(db) as conn:
        conn.execute("UPDATE Save_Meta SET value = ? WHERE key = 'mod_tables';", (
            '{"Universe_Meta": {"step": "rowid"}, "Test_Diary; DROP TABLE Saves": {"step": "turn_id"}, '
            '"Entities": {"step": "entity_id"}, "Test_Diary": {"step": "1=1 OR turn_id"}, "x": 3}',))
        before = conn.execute("SELECT count(*) FROM Entities;").fetchone()[0]
        execute_rewind(conn, sid, 1, external=False)
        assert conn.execute("SELECT count(*) FROM Entities;").fetchone()[0] == before
    assert _pages(db, sid) == [1, 2, 3]  # no usable step: left alone


def test_a_copy_follows_the_real_columns(play):  # noqa: F811
    """The mod is older or newer than the table that the game holds."""
    db, sid = play.session.db_path, play.session.save_id
    spec = TableStorageSpec(
        table_name="Test_Diary", policy=StoragePolicy.STEP_KEYED, is_runtime=True, step_column="turn_id",
        columns=("save_id", "turn_id", "page", "not_yet_there"), owner="test.diary")
    register_table_storage(spec)
    try:
        with get_connection(db) as conn:
            conn.execute("CREATE TABLE Test_Diary (save_id TEXT, turn_id INTEGER, page TEXT, from_a_newer_one TEXT);")
            conn.execute("INSERT INTO Test_Diary VALUES (?, 0, 'a', 'b');", (sid,))
            conn.execute("INSERT INTO Saves (save_id, player_name, difficulty, last_updated) VALUES ('copy', 'B', 'Normal', '');")
            execute_fork(conn, sid, "copy", 0, external=False)
            assert tuple(conn.execute("SELECT page, from_a_newer_one FROM Test_Diary WHERE save_id = 'copy';").fetchone()) == ("a", "b")
    finally:
        unregister_storage(spec)


def test_an_exported_state_does_not_tell_past_events_again(play, tmp_path):  # noqa: F811
    from axiom.saves import export_save_state, import_save_state

    for minutes in (40, 40):  # council_bells is planned at 35, courier_in_the_harbour at 240
        play("Time goes.")
        with get_connection(play.session.db_path) as conn:
            conn.execute("UPDATE Timeline SET in_game_time = ? WHERE turn_id = ?;", (minutes, play.session.turn_id))
    path = export_save_state(play.session.db_path, play.session.save_id, tmp_path / "s.toml")
    assert "axiomsave" in path.read_text(encoding="utf-8")
    new = import_save_state(play.session.db_path, path)
    with get_connection(play.session.db_path) as conn:
        told = [r[0] for r in conn.execute("SELECT event_id FROM Fired_Scheduled_Events WHERE save_id = ?;", (new,))]
    assert told and all("courier" not in t for t in told)


def test_the_game_remembers_the_mods_really_used(play, monkeypatch):  # noqa: F811
    from axiom.kernel import loader
    from axiom.savestore import check_save_modpack_compatibility, describe_modpack_differences, get_save_modpack

    db = play.session.db_path
    with_extra = [*loader.get_active_modpack(play.session.kernel_registry), {"id": "test.extra", "version": "1", "name": "E", "hash": "x"}]
    monkeypatch.setattr(loader, "get_active_modpack", lambda registry=None: list(with_extra))
    play("Nothing.")
    assert get_save_modpack(db)[-1]["id"] == "test.extra"
    updated = [{**m, "hash": "after an update", "version": "9"} for m in with_extra[:-1]]
    compat = check_save_modpack_compatibility(db, updated)
    assert compat["missing_mods"] == ["test.extra"] and not compat["changed_mods"] and not compat["version_mismatches"]
    assert describe_modpack_differences(compat) == "- test.extra: not installed"
