"""TICKET-150: a game always has a player character that the turn can change."""

import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

from axiom.compile import compile_universe
from axiom.db_helpers import load_active_entities
from axiom.events import EventSourcer
from axiom.savestore import create_save, prepare_save_for_play
from core.bundled_universes import BUNDLED_ROOT, install_bundled_universes

MYRIA = BUNDLED_ROOT / "Myria"
SHEET = {
    "Arcane Focus": "100", "Coin": "50", "Health": "100", "Location": "gilded_compass", "Notoriety": "0",
}


def _player(db: str) -> dict:
    return next(e for e in load_active_entities(db) if e["entity_type"] == "player")


def _without_player(src: Path, dest: Path) -> Path:
    shutil.copytree(src, dest, ignore=shutil.ignore_patterns(".axiom-cache", "player.toml"))
    return dest


def test_myria_starts_with_its_player(tmp_path):
    save = create_save(compile_universe(MYRIA, tmp_path / "m.db", force=True), "Ysa", "Normal")
    db = save["db_path"]
    assert (_player(db)["entity_id"], _player(db)["name"]) == ("player", "Ysa")
    assert EventSourcer(db).get_current_stats(save["save_id"], "player") == SHEET


def test_a_universe_without_player_gets_one(tmp_path):
    src = _without_player(MYRIA, tmp_path / "Other")
    save = create_save(compile_universe(src, tmp_path / "o.db", force=True), "Ysa", "Normal")
    assert _player(save["db_path"])["name"] == "Ysa"


def test_an_existing_game_and_library_copy_are_completed(tmp_path):
    library = tmp_path / "library"
    src = _without_player(MYRIA, library / "Myria")
    marker = tmp_path / "bundles.txt"
    marker.write_text("Myria\n", encoding="utf-8")
    universe_db = src / ".axiom-cache" / "universe.db"
    compile_universe(src, universe_db, force=True)
    save = create_save(universe_db, "Ysa", "Normal")
    db, save_id = save["db_path"], save["save_id"]
    with closing(sqlite3.connect(db)) as conn, conn:  # a game made before the fix
        conn.execute("DELETE FROM Entities WHERE entity_id = 'player';")
    EventSourcer(db).append_event(save_id, 1, "stat_change", "maela", {"stat_key": "Health", "delta": -10})
    EventSourcer(db).rebuild_state_cache(save_id)

    assert "Myria" not in install_bundled_universes(BUNDLED_ROOT, library, marker)
    assert (src / "entities" / "player.toml").is_file()
    assert prepare_save_for_play(universe_db, save_id) == db

    assert EventSourcer(db).get_current_stats(save_id, "player") == SHEET
    assert EventSourcer(db).get_current_stats(save_id, "maela")["Health"] == "90"
    assert _player(db)["name"] == "Ysa"


def test_a_universe_with_its_own_player_is_not_touched(tmp_path):
    library = tmp_path / "library"
    mine = _without_player(MYRIA, library / "Myria")
    (mine / "entities" / "hero.toml").write_text('entity_id = "hero"\nentity_type = "player"\nname = "Aria"\n')
    install_bundled_universes(BUNDLED_ROOT, library, tmp_path / "bundles.txt")
    assert not (mine / "entities" / "player.toml").exists()
    save = create_save(compile_universe(mine, tmp_path / "m.db", force=True), "Ysa", "Normal")
    assert _player(save["db_path"])["name"] == "Aria"
