"""Defects found by the hostile review of 2026-12-25."""

import json
import sqlite3
from contextlib import closing

import pytest

from axiom.cli.main import main
from axiom.mod_data import check_mod


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("AXIOM_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("AXIOM_CONFIG_DIR", str(tmp_path / "conf"))
    from axiom.kernel.loader import get_user_mods_dir, reset_kernel_registry
    reset_kernel_registry()
    yield get_user_mods_dir()
    reset_kernel_registry()


def _mod(folder, files, mod_id="test.moor"):
    folder.mkdir(parents=True)
    (folder / "mod.toml").write_text(
        f'[mod]\nid = "{mod_id}"\nversion = "1.0.0"\naxiom_api = 1\nname = "Moor"\n', encoding="utf-8")
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text, encoding="utf-8")
    return folder


@pytest.mark.parametrize("name,text,said", [
    ("events/e.toml", 'event_id = "e"\ntitle = "Eclipse"\ntrigger_minutes = 2880\n', "did you mean 'trigger_minute'"),
    ("items/i.toml", 'item_id = "i"\ncategorie = "arme"\n', "did you mean 'category'"),
])
def test_a_misspelt_content_mod_is_told(tmp_path, name, text, said):
    problems = check_mod(_mod(tmp_path / "m", {f"data/{name}": text}))
    assert problems and said in problems[0]


def test_a_mod_is_installed_from_a_file_and_removed(home, tmp_path, capsys):
    source = _mod(tmp_path / "src", {"data/prompts/p.md": "It always rains."})
    assert main(["mod", "pack", str(source), "-o", str(tmp_path / "moor.axmod")]) == 0
    assert main(["mods", "install", str(tmp_path / "moor.axmod")]) == 0
    assert (home / "test.moor" / "mod.toml").is_file()
    assert main(["mods", "uninstall", "test.moor"]) == 0
    assert not (home / "test.moor").exists()
    assert main(["mods", "uninstall", "axiom.turn"]) == 1
    broken = _mod(tmp_path / "broken", {"main.py": "def init(:"}, "test.broken")
    assert main(["mods", "install", str(broken)]) == 1
    assert "Syntax error" in capsys.readouterr().err


def test_the_list_says_a_mod_is_broken(home, capsys):
    _mod(home / "test.broken", {"main.py": "def init(:"}, "test.broken")
    main(["mods", "enable", "test.broken"])
    main(["mods", "list"])
    out = capsys.readouterr().out
    assert "BROKEN" in out and "Syntax error" in out


def test_turning_off_a_mod_names_those_that_stop_with_it(home, capsys):
    main(["mods", "disable", "axiom.world", "--yes"])
    assert "axiom.turn" in capsys.readouterr().out
    assert main(["mods", "order", "axiom.doesnotexist"]) == 1


def test_a_card_becomes_a_universe_with_the_name_of_the_player(tmp_path):
    from axiom.savestore import create_save
    from mods.axiom.sillytavern.main import import_card

    card = tmp_path / "card.json"
    card.write_text(json.dumps({"data": {"name": "M" * 400, "first_mes": "Hello {{user}}.", "description": "A sailor."}}),
                    encoding="utf-8")
    db = import_card(card, tmp_path / "lib")
    assert import_card(card, tmp_path / "lib") != db
    save = create_save(db, "Ann", "Normal")
    with closing(sqlite3.connect(save["db_path"])) as conn:
        told = conn.execute("SELECT payload FROM Event_Log WHERE turn_id = 0 AND event_type = 'narrative_text'").fetchone()
    assert json.loads(told[0])["variants"] == ["Hello Ann."]
    card.write_text('{"data": []}', encoding="utf-8")
    with pytest.raises(ValueError):
        import_card(card, tmp_path / "lib2")
    assert not (tmp_path / "lib2").exists()
