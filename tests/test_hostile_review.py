"""Defects found by the hostile review of 2026-12-25."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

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


def test_the_buttons_that_install_and_remove_a_mod(home, tmp_path):
    from axiom.kernel.archive import pack_mod
    from axiom.kernel.loader import get_kernel_registry, is_mod_active
    from axiom.kernel.store import StoreError, install_and_start
    from mods.axiom.ui.web.server import AxiomWebHandler, _build_mods_overview

    get_kernel_registry()
    answers = []
    handler = SimpleNamespace(
        _reject_if_turn_busy=lambda: False, send_json=answers.append, send_error_json=lambda code, text: answers.append((code, text)))
    mod = _mod(tmp_path / "test.moor", {"data/items/i.toml": 'item_id = "torch"\nname = "Torch"\ndescription = "Burns."\n'})
    archive = Path(pack_mod(mod, tmp_path / "moor.axmod"))
    AxiomWebHandler.handle_api_upload(handler, "/api/mods/install", {}, {"file": {"filename": "moor.axmod", "data": archive.read_bytes()}})
    assert isinstance(answers[0], dict) and answers[0]["outcome"] == "now", answers
    answers.clear()
    assert is_mod_active("test.moor")
    shown = {m["id"]: m["removable"] for m in _build_mods_overview()["mods"]}
    assert shown["test.moor"] and not shown["axiom.turn"]
    AxiomWebHandler.handle_api_post(handler, "/api/mods/uninstall", {"mod_id": "test.moor"})
    assert answers.pop()["status"] == "success" and not is_mod_active("test.moor")
    AxiomWebHandler.handle_api_post(handler, "/api/mods/uninstall", {"mod_id": "axiom.turn"})
    assert answers.pop()[0] == 400
    with pytest.raises(StoreError):
        install_and_start(tmp_path / "nothing.axmod")


def test_a_world_with_a_foreign_name_is_downloaded(tmp_path):
    from mods.axiom.ui.web.server import AxiomWebHandler

    sent = {}
    handler = SimpleNamespace(send_response=lambda *_: None, send_cors_headers=lambda: None, end_headers=lambda: None,
                              send_header=sent.__setitem__, wfile=SimpleNamespace(write=lambda data: None))
    (tmp_path / "x").write_bytes(b"x")
    AxiomWebHandler.send_download(handler, tmp_path / "x", "森の世界.axiom")
    sent["Content-Disposition"].encode("latin-1")
    assert "filename*=UTF-8''%E6%A3%AE" in sent["Content-Disposition"]
