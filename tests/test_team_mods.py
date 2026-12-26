"""Short checks of real defects found while playing with the mods."""

from __future__ import annotations

import json

import pytest

from mods.axiom.sillytavern.main import DEFAULT_PROMPT, SHORT_BOOK_CHARS, parse_st_card


def _card(tmp_path, data):
    path = tmp_path / "card.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_a_short_lore_book_is_sent_whole_and_a_long_one_is_not(tmp_path) -> None:
    def book(size):
        return {"name": "Maren", "character_book": {"entries": [
            {"keys": ["Old Tom"], "content": "x" * size},
            {"keys": ["off"], "content": "y", "enabled": False},
        ]}}

    short = parse_st_card(_card(tmp_path, book(100)))["character_book"]["entries"]
    assert [e["constant"] for e in short] == [True]
    long = parse_st_card(_card(tmp_path, book(SHORT_BOOK_CHARS + 1)))["character_book"]["entries"]
    assert [e["constant"] for e in long] == [False]


def test_card_instructions_are_kept_and_a_random_file_is_refused(tmp_path) -> None:
    card = parse_st_card(_card(tmp_path, {"name": "Maren", "system_prompt": "{{original}}",
                                          "post_history_instructions": "{{char}} is brief."}))
    assert card["system_prompt"] == f"{DEFAULT_PROMPT}\n\nMaren is brief."
    with pytest.raises(ValueError, match="not a character card"):
        parse_st_card(_card(tmp_path, {"hello": 1}))


def test_a_mod_button_can_save(tmp_path) -> None:
    """A button gets the session, not a turn: what it saves is there on the next turn."""
    from types import SimpleNamespace

    from axiom.kernel.kv_store import ModStore
    from axiom.schema import create_universe_db

    db = str(tmp_path / "u.db")
    create_universe_db(db)
    session = SimpleNamespace(db_path=db, save_id="s", turn_id=3, take_turn=lambda *_: None)
    store = ModStore("test.dice")
    store.set(session, "roll", 17)
    assert store.get(session, "roll") == 17
    store.delete(session, "roll")
    assert store.get(session, "roll") is None


def test_a_mod_that_exits_does_not_close_axiom(tmp_path) -> None:
    from axiom.kernel.loader import ModLoadError, load_mod
    from axiom.kernel.registry import KernelRegistry

    root = tmp_path / "bad.exit"
    root.mkdir()
    (root / "mod.toml").write_text('[mod]\nid="bad.exit"\nversion="1.0.0"\naxiom_api=1\nname="x"\ndescription="x"\n')
    (root / "main.py").write_text("import sys\ndef init(ctx):\n    sys.exit(3)\n")
    with pytest.raises(ModLoadError):
        load_mod(root, KernelRegistry())


def test_a_mod_that_breaks_the_turn_is_turned_off_and_named() -> None:
    from axiom.kernel.registry import KernelRegistry

    def broken(*_args):
        raise KeyError("oops")

    registry = KernelRegistry()
    registry.add_hook("axiom.kernel:execute_step", "axiom.turn", lambda _ctx: "played")
    registry.add_hook("axiom.kernel:execute_step", "someone.broken", broken)
    with pytest.raises(RuntimeError, match="someone.broken"):
        registry.invoke_last_hook_unguarded("axiom.kernel:execute_step", None)
    assert registry.invoke_last_hook_unguarded("axiom.kernel:execute_step", None) == "played"


def test_venice_images_and_the_reason_of_a_failure(tmp_path, monkeypatch) -> None:
    import base64
    from types import SimpleNamespace

    import requests

    from axiom.config import AppConfig
    from mods.axiom.illustrations.image_generator import ImageGenerator

    sent = {}

    def post(url, json, headers, timeout):
        sent.update(url=url, body=json)
        return SimpleNamespace(status_code=200, json=lambda: {"images": [base64.b64encode(b"png").decode()]})

    monkeypatch.setattr(requests, "post", post)
    cfg = AppConfig(image_backend="venice", venice_api_key="k", image_steps=80)
    assert ImageGenerator(cfg).generate_image("a gull", tmp_path, "a.png")
    assert sent["body"]["model"] == "venice-sd35" and sent["body"]["steps"] == 30
    cfg.venice_api_key = ""
    generator = ImageGenerator(cfg)
    assert generator.generate_image("a gull", tmp_path, "b.png") is None
    assert "Venice API key" in generator.last_error


def test_titles_of_mods_follow_the_language() -> None:
    from types import SimpleNamespace

    from axiom.kernel.registry import KernelRegistry
    from mods.axiom.ui.web.main import WebUIService

    said = ["Market"]
    registry = KernelRegistry()
    registry.add_to_slot("axiom.ui.web:side_panel", "a.b", {"id": "a.b", "title": lambda: said[0], "render": lambda _s: "x"})
    registry.add_to_slot("axiom.ui.web:action_button", "a.b", {"id": "a.b.c", "label": lambda: said[0], "on_click": print})
    web = WebUIService(SimpleNamespace(get_slot_entries=registry.get_slot_entries))
    said[0] = "Marché"
    assert web.render_side_panels(None)[0]["title"] == web.get_action_buttons()[0]["label"] == "Marché"


def test_the_example_mods_without_code_are_valid_and_off() -> None:
    from pathlib import Path

    from axiom.kernel.loader import is_enabled_by_default
    from axiom.kernel.manifest import parse_manifest_file
    from axiom.mod_data import check_mod

    for mod_id in ("community.stray_dog", "community.noir_narrator"):
        root = Path(__file__).resolve().parent.parent / "mods" / mod_id
        assert check_mod(root) == []
        assert not (root / "main.py").exists()
        assert not is_enabled_by_default(parse_manifest_file(root / "mod.toml"))


def test_another_version_of_a_turn_keeps_its_dice_and_its_warnings(tmp_path) -> None:
    """What a mod writes under a story comes back under a new version of it, and is not counted twice."""
    import importlib.util
    import sqlite3
    from contextlib import closing
    from pathlib import Path
    from types import SimpleNamespace

    from axiom.kernel.context import ModContext
    from axiom.kernel.manifest import parse_manifest_file
    from axiom.kernel.registry import KernelRegistry
    from axiom.schema import create_universe_db

    db = str(tmp_path / "u.db")
    create_universe_db(db)
    turn = SimpleNamespace(db_path=db, save_id="s", turn_id=2, state_turn_id=1, is_regeneration=True)
    for mod_id, state, event in (
        ("community.duel", "duel", {"mine": 6, "theirs": 1}),
        ("community.survival", "body", {"food": 0, "water": 900, "awake": 0}),
    ):
        root = Path(__file__).resolve().parent.parent / "mods" / mod_id
        spec = importlib.util.spec_from_file_location(mod_id.replace(".", "_"), root / "main.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        registry = KernelRegistry()
        ctx = ModContext(parse_manifest_file(root / "mod.toml"), registry)
        module.init(ctx)
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute("INSERT INTO Event_Log (save_id, turn_id, event_type, target_entity, payload) VALUES ('s', 2, ?, 'player', ?)",
                         (f"mod.{mod_id}.{state}", json.dumps(event)))
        show = registry.get_slot_contributions("axiom.turn:final_text_filter")[0]
        assert show("Again.", turn).startswith("Again.\n\n")
        turn.turn_id = 3
        assert show("Again.", turn) == "Again."
        turn.turn_id = 2
