"""Mods, archives and command line (hostile review of 2026-12-24, lot D)."""

import hashlib
import json
import sqlite3
import zipfile
from contextlib import closing
from types import SimpleNamespace

import pytest

from axiom.config import AppConfig, load_config
from axiom.kernel import loader
from axiom.kernel.registry import KernelRegistry, SlotRule

MOD = '[mod]\nid = "{id}"\nname = "M"\nversion = "{version}"\naxiom_api = "1"\n{more}'


def _mod(folder, mod_id="me.demo", version="1.0.0", more=""):
    folder.mkdir(parents=True)
    from axiom.kernel.api import KERNEL_API
    (folder / "mod.toml").write_text(
        MOD.format(id=mod_id, version=version, more=more).replace('axiom_api = "1"', f'axiom_api = "{KERNEL_API}"'),
        encoding="utf-8")
    return folder


def test_packing_from_the_folder_itself_does_not_pack_the_archives(tmp_path, monkeypatch):
    from axiom.kernel.archive import pack_mod

    src = _mod(tmp_path / "demo")
    monkeypatch.chdir(src)
    pack_mod(src)
    archive = pack_mod(src)
    assert zipfile.ZipFile(archive).namelist() == ["mod.toml"]


def test_an_update_replaces_a_copy_placed_by_hand_without_deleting_it(tmp_path):
    from axiom.kernel.archive import pack_mod
    from axiom.kernel.store import install_mod_from_store

    root = tmp_path / "mods"
    by_hand = _mod(root / "a_folder")
    (by_hand / "notes.txt").write_text("mine", encoding="utf-8")
    archive = pack_mod(_mod(tmp_path / "new", version="2.0.0"), tmp_path / "new.axmod")
    index = tmp_path / "index.json"
    index.write_text(json.dumps({"mods": [{
        "id": "me.demo", "name": "M", "version": "2.0.0", "download_url": str(archive),
        "sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
    }]}), encoding="utf-8")
    install_mod_from_store("me.demo", dest_dir=root, repo_url=index, enable=False)
    seen = {m.id: (m.version, p.name) for m, p in loader.discover_mods([root])}
    assert seen["me.demo"] == ("2.0.0", "me.demo")
    assert (root / ".a_folder.replaced" / "notes.txt").read_text(encoding="utf-8") == "mine"


def test_a_preset_forgets_the_choice_made_on_a_standby_mod():
    config = AppConfig()
    loader.set_mod_enabled(config, "axiom.minimal_chat", True)
    loader.choose_mods(config, "all")
    assert "enabled" not in config.mod_settings.get("axiom.minimal_chat", {})


def test_a_slot_keeps_its_rule_when_one_of_two_declaring_mods_leaves():
    registry = KernelRegistry()
    registry.declare_slot("s", SlotRule.EXCLUSIVE, "a")
    registry.declare_slot("s", SlotRule.EXCLUSIVE, "b")
    registry.purge_mod("a")
    assert registry.get_slot_rule("s") == SlotRule.EXCLUSIVE
    registry.purge_mod("b")
    assert registry.get_slot_rule("s") == SlotRule.COLLECT


def test_enabling_an_impossible_mod_says_why_and_disabling_lists_the_real_victims(tmp_path, monkeypatch):
    root = tmp_path / "mods"
    _mod(root / "x", "me.orphan", more='enabled_by_default = false\n[dependencies]\n"no.such" = "*"\n')
    config = AppConfig()
    registry = loader.bootstrap_all_mods(config=config, extra_dirs=[root])
    loader.set_mod_enabled(config, "me.orphan", True)
    assert loader.enable_mod_hot("me.orphan", config, registry) == "failed"
    assert "no.such" in loader.get_mod_status("me.orphan", registry).reason

    before = loader.active_mods(registry)
    assert loader.disable_mod_hot("axiom.turn", registry) == "now"
    gone = loader.stopped_with("axiom.turn", before, registry)
    assert gone and not any(loader.is_mod_active(m, registry) for m in gone)
    assert "axiom.ui.web" not in gone  # the minimal chat took over


def test_enabling_an_unknown_mod_is_refused(capsys):
    from axiom.cli.mods_cmd import run_mod_enable

    assert run_mod_enable(SimpleNamespace(mod_id="axiom.trun")) == 1
    assert "axiom.trun" in capsys.readouterr().err
    assert "axiom.trun" not in load_config().mod_settings


def _universe(folder, name="U"):
    folder.mkdir(parents=True)
    (folder / "universe.toml").write_text(f'[meta]\nname = "{name}"\n', encoding="utf-8-sig")
    (folder / "lore").mkdir()
    (folder / "lore" / "a.md").write_text('+++\nname = "A"\n+++\ntext', encoding="utf-8-sig")
    return folder


def test_playing_an_archive_twice_uses_the_same_copy_and_a_bad_one_leaves_nothing(tmp_path):
    from axiom.cli.play import _resolve_playable_db
    from axiom.package import PackageError, pack_universe, unpack_universe
    from axiom.paths import get_universes_dir

    archive = pack_universe(_universe(tmp_path / "src"), tmp_path / "u.axiom")
    first = _resolve_playable_db(str(archive))
    assert _resolve_playable_db(str(archive)) == first
    with closing(sqlite3.connect(first)) as conn:
        assert conn.execute("SELECT name FROM Lore_Book").fetchall() == [("A",)]
    bad = tmp_path / "bad.axiom"
    with zipfile.ZipFile(bad, "w") as zf:
        zf.writestr("universe.toml", '[meta]\nname = "Bad"\n[narrative]\nglobal_lore_file = "../x"\n')
    before = sorted(get_universes_dir().iterdir())
    with pytest.raises(Exception) as caught:
        unpack_universe(bad, get_universes_dir())
    assert "universe folder" in str(caught.value) or isinstance(caught.value, PackageError)
    assert sorted(get_universes_dir().iterdir()) == before


def test_items_in_bags_and_the_calendar_reach_the_desktop_panel(tmp_path):
    from axiom.savestore import create_save, list_saves
    from axiom.universe_format import calendar_to_meta
    from axiom.schema import create_universe_db, get_connection
    from mods.axiom.inventory.inventory import add_item
    from workers.db_tasks import LoadFullGameStateTask

    universe = tmp_path / "universes" / "U.db"
    universe.parent.mkdir()
    create_universe_db(str(universe))
    with closing(sqlite3.connect(universe)) as conn:
        conn.execute("INSERT INTO Universe_Meta VALUES ('calendar_config', ?)",
                     (calendar_to_meta({"hours_per_day": 10}),))
        conn.commit()
    info = create_save(str(universe), "Ann", "Normal")
    db, sid = info["db_path"], info["save_id"]
    loader.get_kernel_registry()
    with get_connection(db) as conn:
        bag = add_item(conn, sid, "bag", holder_kind="entity", holder_id="player", is_container=True)
        add_item(conn, sid, "coin", holder_kind="instance", holder_id=bag)
        conn.execute("INSERT INTO Timeline (save_id, turn_id, in_game_time, description) VALUES (?, 1, 630, 'x')", (sid,))
        conn.commit()
    _stats, items, timeline = LoadFullGameStateTask(db, sid).execute()
    assert [i["name"].strip() for i in items["player"]] == ["Bag", "Coin"]
    assert "10:30" not in timeline[0]["when"] and "0:30" in timeline[0]["when"]

    from shutil import copyfile
    from pathlib import Path
    copyfile(db, Path(db).with_name("save_tmp_abc.db"))
    assert len(list_saves(str(universe))) == 1


def test_an_image_drawn_during_a_rewind_is_thrown_away(tmp_path, monkeypatch):
    from axiom.epoch import get_session_epoch_manager
    from mods.axiom.illustrations import image_generator
    from mods.axiom.illustrations.main import get_illustrations_service

    def draw(self, prompt, folder, name):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(b"png")
        if draw.rewind:
            get_session_epoch_manager("s").bump()
        return str(folder / name)

    monkeypatch.setattr(image_generator.ImageGenerator, "generate_prompt", lambda self, **_k: "p")
    monkeypatch.setattr(image_generator.ImageGenerator, "generate_image", draw)
    service = get_illustrations_service()
    service.remember_root("s", tmp_path)
    draw.rewind = False
    assert service.generate_turn_image("s", 1, "x", cfg=AppConfig(), force=True).name == "turn_1.png"
    draw.rewind = True
    assert service.generate_turn_image("s", 2, "x", cfg=AppConfig(), force=True) is None
    assert [p.name for p in (tmp_path / "assets" / "s").iterdir()] == ["turn_1.png"]


def test_the_error_log_of_the_last_session_is_kept(tmp_path, monkeypatch):
    from axiom import logger

    path = tmp_path / "session.log"
    path.write_text("an earlier error", encoding="utf-8")
    monkeypatch.setattr(logger, "_session_log_path", path)
    monkeypatch.setattr(logger, "_errors_occurred", False)
    logger._cleanup_session_log()
    assert path.exists()
    path.write_text("", encoding="utf-8")
    logger._cleanup_session_log()
    assert not path.exists()
