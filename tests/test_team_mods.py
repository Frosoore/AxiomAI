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
