"""The universes shipped with Axiom, how they reach the player, and their translations."""

import io
import json
import shutil
import sqlite3
import tomllib
from contextlib import closing
from types import SimpleNamespace

import pytest

import axiom.config
from axiom.bundles import BUNDLED_ROOT, install_bundled_universes
from axiom.compile import CACHE_DIRNAME, compile_universe
from axiom.config import AppConfig
from axiom.decompile import decompile_universe
from axiom.rules import RulesEngine
from axiom.savestore import create_save
from axiom.session import is_player_death_triggered
from axiom.translations import translate_questions, translated_text

SHIPPED = ["Eleven_Minutes", "Kettle_Station", "Myria", "Small_Repairs"]
LANGUAGES = ["de", "es", "fr", "it", "ja", "ko", "pt", "ru", "zh"]


def _toml(path):
    return tomllib.loads(path.read_text(encoding="utf-8"))


def _copy(name, dest):
    shutil.copytree(BUNDLED_ROOT / name, dest, ignore=shutil.ignore_patterns(CACHE_DIRNAME))
    return dest


def _db(name, tmp_path):
    return compile_universe(_copy(name, tmp_path / name), tmp_path / f"{name}.db", force=True)


def _meta(conn):
    return dict(conn.execute("SELECT key, value FROM Universe_Meta;").fetchall())


def _questions(conn):
    return [{"setup_id": i, "question": q, "options": o}
            for i, q, o in conn.execute("SELECT setup_id, question, options FROM Story_Setup ORDER BY setup_id;")]


def _speak(monkeypatch, language):
    monkeypatch.setattr(axiom.config, "load_config", lambda *a, **k: AppConfig(language=language))


def test_shipped_universes():
    assert sorted(p.parent.name for p in BUNDLED_ROOT.glob("*/universe.toml")) == SHIPPED


@pytest.mark.parametrize("name", SHIPPED)
def test_a_shipped_universe_is_playable(name, tmp_path):
    src = BUNDLED_ROOT / name
    places = _toml(src / "locations" / "map.toml")
    ids = {p["location_id"] for p in places["locations"]}
    roads = {(c["source_id"], c["target_id"]) for c in places["connections"]}
    assert {i for road in roads for i in road} == ids, "a place no road leads to"
    assert all((b, a) in roads for a, b in roads), "a one-way road"

    stats = {s["name"]: s for s in _toml(src / "stats" / "definitions.toml")["definitions"]}
    # Said by the author, never guessed by the AI at the start of each game.
    assert all("temporary" in s and (not s["temporary"] or s.get("dynamics")) for s in stats.values())
    entities = [_toml(p) for p in (src / "entities").glob("*.toml")]
    for entity in entities:
        sheet = dict(entity.get("stats", {}))
        assert sheet.pop("Location", next(iter(ids))) in ids, entity["entity_id"]
        assert {k for k in sheet if not k.startswith("__")} <= set(stats), entity["entity_id"]
    assert sum(e["entity_type"] == "player" for e in entities) == 1
    companion = _toml(src / "universe.toml")["companion"]
    assert companion["enabled"] and companion["hero_id"] in {e["entity_id"] for e in entities}

    # Something happens within the first hour, and later too.
    minutes = sorted(_toml(p)["trigger_minute"] for p in (src / "events").glob("*.toml"))
    assert minutes[0] <= 60 and len(minutes) >= 5

    save = create_save(_db(name, tmp_path), "Ysa", "Normal")
    with closing(sqlite3.connect(save["db_path"])) as conn:
        assert conn.execute("SELECT COUNT(*) FROM Event_Log WHERE turn_id = 0;").fetchone()[0]


@pytest.mark.parametrize("name", ["Myria", "Eleven_Minutes", "Kettle_Station"])
def test_death_is_announced_at_zero_health(name, tmp_path):
    from axiom.db_helpers import load_rules_for_session

    engine = RulesEngine(load_rules_for_session(str(_db(name, tmp_path))))
    sheet = _toml(BUNDLED_ROOT / name / "entities" / "player.toml")["stats"]

    for health, dead in (("40", False), ("0", True)):
        actions = engine.evaluate("player", {**sheet, "Health": health})
        assert is_player_death_triggered(SimpleNamespace(triggered_rules=actions)) is dead


@pytest.mark.parametrize("name", SHIPPED)
@pytest.mark.parametrize("language", LANGUAGES)
def test_what_is_read_first_is_translated(name, language, tmp_path):
    with closing(sqlite3.connect(_db(name, tmp_path))) as conn:
        meta = _meta(conn)
        for key, stored in (("first_message", "first_message"), ("description", "universe_description")):
            text = translated_text(conn, key, meta[stored], language)
            assert text != meta[stored]
            assert text.count("---VARIANT---") == meta[stored].count("---VARIANT---")
        originals = _questions(conn)
        shown = translate_questions(conn, originals, language)
    assert all(a["question"] != b["question"] for a, b in zip(originals, shown, strict=True))
    assert [len(json.loads(q["options"] or "[]")) for q in shown] == [
        len(json.loads(q["options"] or "[]")) for q in originals]


def test_a_game_opens_in_the_language_of_the_player(tmp_path, monkeypatch):
    from axiom.cli.play import _read_first_message

    db = _db("Kettle_Station", tmp_path)
    for language, start in (("fr", "Vous vous réveillez"), ("en", "You wake"), ("xx", "You wake")):
        _speak(monkeypatch, language)
        save = create_save(db, "Ysa", "Normal")
        assert _read_first_message(save["db_path"], save["save_id"]).startswith(start)


def test_a_changed_original_is_shown_and_translations_survive(tmp_path):
    db = _db("Small_Repairs", tmp_path)
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("UPDATE Universe_Meta SET value = 'A new opening.' WHERE key = 'first_message';")
    decompile_universe(db, tmp_path / "back")
    assert (tmp_path / "back" / "translations" / "fr.toml").is_file()
    again = compile_universe(tmp_path / "back", tmp_path / "again.db", force=True)
    with closing(sqlite3.connect(again)) as conn:
        assert translated_text(conn, "first_message", "A new opening.", "fr") == "A new opening."
        text = _meta(conn)["universe_description"]
        assert translated_text(conn, "description", text, "fr") != text


# ------------------------------------------------------------ in the library

def test_an_untouched_copy_follows_the_new_version(tmp_path):
    bundle, library, marker = tmp_path / "bundle", tmp_path / "library", tmp_path / "marker.txt"
    for name in ("A", "B", "C"):
        _copy("Small_Repairs", bundle / name)
    assert install_bundled_universes(bundle, library, marker) == ["A", "B", "C"]
    (library / "B" / "README.md").write_text("my notes", encoding="utf-8")
    create_save(compile_universe(library / "C", library / "C" / CACHE_DIRNAME / "universe.db", force=True), "Y", "Normal")
    for name in ("A", "B", "C"):
        (bundle / name / "README.md").write_text("version 2", encoding="utf-8")
    assert install_bundled_universes(bundle, library, marker) == []
    assert (library / "A" / "README.md").read_text(encoding="utf-8") == "version 2"
    assert (library / "B" / "README.md").read_text(encoding="utf-8") == "my notes"
    assert (library / "C" / "README.md").read_text(encoding="utf-8") not in ("version 2", "my notes")
    assert sorted(p.name for p in library.iterdir()) == ["A", "B", "C"]


def test_axiom_play_lists_the_shipped_universes(tmp_path, monkeypatch, capsys):
    from axiom.cli.play import _choose_universe

    _speak(monkeypatch, "fr")
    monkeypatch.setenv("AXIOM_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("AXIOM_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setattr("sys.stdin", io.StringIO())
    install_bundled_universes()
    assert _choose_universe() is None
    out = capsys.readouterr().out
    assert all(f". {name}\n" in out for name in SHIPPED)
    assert "Vapeur, poudre" in out


def test_the_package_carries_the_universes(tmp_path):
    import export_engine

    export_engine.export(tmp_path / "pkg", "9.9.9", False)
    carried = tmp_path / "pkg" / "axiom" / "bundled_universes"
    assert sorted(p.parent.name for p in carried.glob("*/universe.toml")) == SHIPPED
    assert not list(carried.rglob("*.db"))


# ------------------------------------------------------------ secrets

def test_a_secret_reaches_the_narrator_only_when_it_is_spoken_of(tmp_path):
    from mods.axiom.turn.arbitrator import ArbitratorEngine

    save = create_save(_db("Small_Repairs", tmp_path), "Ysa", "Normal")
    engine = ArbitratorEngine(db_path=save["db_path"])

    def told(text):
        return {e["name"] for e in engine._fetch_relevant_lore(save["save_id"], text) if e["category"] == "Secret"}

    assert told("Where is Hester Tolliver? Why did she leave the shop and the town?") == set()
    for text in ("I walk up to the old pump house.", "Je monte à la vieille maison des pompes.", "我走向旧泵房。",
                 "Я иду к старой насосной станции."):
        assert told(text) == {"The Old Pump House"}, text


def test_a_moved_data_folder_receives_the_universes(tmp_path, monkeypatch):
    monkeypatch.setenv("AXIOM_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("AXIOM_CONFIG_DIR", str(tmp_path / "config"))
    assert install_bundled_universes() == SHIPPED
    assert (tmp_path / "data" / "universes" / "Myria" / "universe.toml").is_file()


@pytest.mark.parametrize("name", SHIPPED)
def test_the_names_shown_are_translated(name, tmp_path, monkeypatch):
    """Places, stats, their states and objects: in the 9 languages, the game keeps its own names."""
    from axiom.decompile import decompile_universe
    from axiom.translations import translated_names

    src, db = BUNDLED_ROOT / name, str(_db(name, tmp_path))
    stats = _toml(src / "stats" / "definitions.toml")["definitions"]
    shown = {p["name"] for p in _toml(src / "locations" / "map.toml")["locations"]} | {s["name"] for s in stats}
    shown |= {o for s in stats for o in s["parameters"].get("options", [])}
    shown |= {_toml(p)["name"] for p in (src / "items").glob("*.toml")}
    for language in LANGUAGES:
        names = translated_names(db, language)
        assert set(names) == shown, language
        assert all(v.strip() for v in names.values())
    assert translated_names(db, "en") == {}
    decompile_universe(db, tmp_path / "again")  # the studio writes the files again
    again = compile_universe(tmp_path / "again", tmp_path / "again.db", force=True)
    assert translated_names(str(again), "fr") == translated_names(db, "fr")
