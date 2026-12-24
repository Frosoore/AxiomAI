"""Promises of the mod system (maintenance/Mods/DOC.md) that no test protected."""

from axiom.config import AppConfig
from axiom.kernel import loader
from tests.test_review_saves import _session, save  # noqa: F401  (fixture)


def test_each_interface_is_a_complete_mod(tmp_path):
    """The web server and its pages travel with the mod; an interface may import its toolkit."""
    import zipfile
    from pathlib import Path

    from axiom.kernel.archive import pack_mod
    from axiom.kernel.tester import test_mod as check_mod

    mods = Path(__file__).resolve().parent.parent / "mods"
    archive = pack_mod(mods / "axiom.ui.web", tmp_path / "web.axmod")
    names = set(zipfile.ZipFile(archive).namelist())
    assert {"main.py", "server.py", "static/index.html", "static/app.js", "static/style.css"} <= names
    for interface in ("axiom.ui.web", "axiom.ui.qt"):
        assert check_mod(mods / interface).errors == []


def test_no_official_mod_patches_the_code_of_another():
    """D9: official mods use the public points, never a patch or raw code."""
    official = [m for m, _ in loader.discover_mods() if m.id.startswith(("axiom.", "core."))]
    assert len(official) == 17
    for manifest in official:
        assert not manifest.contributes.patches, manifest.id
        assert not getattr(manifest.contributes, "raw_code", False), manifest.id


def test_regenerating_a_story_does_not_replay_the_effects_of_the_mods(save):  # noqa: F811
    """§10.6: a new version of the text changes nothing in the world."""
    session = _session(save)
    seen = []
    for hook in ("axiom.step:after_step", "axiom.turn:arbitrate_stats"):
        session.kernel_registry.add_hook(hook, "test.spy", lambda *_a, hook=hook, **_k: seen.append(hook))
    try:
        session.take_turn("I wait")
        assert set(seen) == {"axiom.step:after_step", "axiom.turn:arbitrate_stats"}
        seen.clear()
        session.regenerate_variant(1, [], "I wait")
        assert seen == []
    finally:
        session.kernel_registry.purge_mod("test.spy")


def test_the_data_of_a_mod_turned_off_sleeps_and_comes_back(save):  # noqa: F811
    """§10.3: off, played without, rewound, on again: the bag is still there."""
    from axiom.schema import get_connection
    from mods.axiom.inventory.inventory import add_item, load_inventory_tree, snapshot_present_inventory

    db, sid = save
    config = AppConfig()
    registry = loader.bootstrap_all_mods(config=config)
    with get_connection(db) as conn:
        add_item(conn, sid, "sword", holder_kind="entity", holder_id="bob")
        snapshot_present_inventory(conn, sid)
        conn.commit()
    before = load_inventory_tree(db, sid)
    assert before

    assert loader.disable_mod_hot("axiom.inventory", registry) == "now"
    assert registry.get_service("inventory") is None
    session = _session(save)
    for _ in range(3):
        session.take_turn("I wait")
    session.rewind(1)
    loader.set_mod_enabled(config, "axiom.inventory", True)
    assert loader.enable_mod_hot("axiom.inventory", config, registry) == "now"
    assert load_inventory_tree(db, sid) == before


# --- Seen on mods written by a real AI (2026-12-24) -----------------------------

_WEATHER = '''
def init(ctx):
    def field(value, turn):
        ctx.store.set(turn, "sky", value)
        ctx.config["rolled"] = value

    ctx.contribute_slot("axiom.turn:output_fields", {
        "name": "sky", "schema": "rain", "instruction": "The sky.", "handler": field})
    ctx.contribute_slot("axiom.turn:final_text_filter", lambda text: f"{text} [{ctx.config.get('rolled')}]")
    ctx.contribute_slot("axiom.ui.web:side_panel", {
        "id": "sky", "title": "Sky", "render": lambda session: %s})
    ctx.contribute_slot("axiom.ui.web:action_button", {
        "id": "clear", "label": "Clear", "on_click": lambda session: ctx.store.set_at(
            session.db_path, session.save_id, "sky", "sun", step=session.turn_id)})
'''


def _weather_mod(folder, render="ctx.store.get(session, 'sky', 'none')"):
    folder.mkdir(parents=True)
    (folder / "mod.toml").write_text(
        '[mod]\nid = "me.weather"\nversion = "1.0.0"\naxiom_api = 1\nname = "Weather"\n'
        '[contributes]\nslots = ["axiom.turn:output_fields", "axiom.turn:final_text_filter", '
        '"axiom.ui.web:side_panel", "axiom.ui.web:action_button"]\n'
        '[storage]\nsky = { policy = "versioned_kv" }\n', encoding="utf-8")
    (folder / "main.py").write_text(_WEATHER % render, encoding="utf-8")
    return folder


def test_a_mod_shows_its_field_in_the_text_and_its_data_on_the_web_page(save):  # noqa: F811
    from axiom.testing.golden_harness import ScriptedLLMBackend, ScriptedTurnResponse

    _weather_mod(loader.get_user_mods_dir() / "me.weather")
    config = AppConfig()
    config.mod_settings["me.weather"] = {"enabled": True}
    registry = loader.bootstrap_all_mods(config=config)
    session = _session(save)
    session._llm = ScriptedLLMBackend([ScriptedTurnResponse(["It pours."], {"sky": "rain"})] * 4)
    session.kernel_registry = registry
    assert session.take_turn("I look up").narrative_text == "It pours. [rain]"
    web = registry.get_service("web_ui")
    assert [p["text"] for p in web.render_side_panels(session)] == ["rain"]
    web.run_action("clear", session)
    assert [p["text"] for p in web.render_side_panels(session)] == ["sun"]
    assert "me.weather" not in registry.get_faulted_mods()


def test_the_check_of_a_mod_opens_its_web_panels(tmp_path):
    from axiom.testing.mod_game import check_mod_in_game

    assert check_mod_in_game(_weather_mod(tmp_path / "ok" / "me.weather")).problems == []
    html = check_mod_in_game(_weather_mod(tmp_path / "html" / "me.weather", "'<b>rain</b>'")).problems
    assert len(html) == 1 and "plain text" in html[0]
    broken = check_mod_in_game(_weather_mod(tmp_path / "ko" / "me.weather", "session.nothing")).problems
    assert len(broken) == 1 and "turned off" in broken[0]


def test_a_field_described_by_a_json_schema_is_shown_as_an_example():
    """The narrator copies the shape it is shown: a schema shown as is was never filled in."""
    from mods.axiom.turn.main import _example_of

    item = {"type": "object", "properties": {"npc": {"type": "string"}, "delta": {"type": "integer"},
                                             "mood": {"type": "string", "enum": ["calm", "angry"]}}}
    assert _example_of({"type": "array", "items": item}) == [{"npc": "...", "delta": 0, "mood": "calm | angry"}]
    for example in (0, "rain", [{"action": "add"}], {"type": "sword", "power": 3}, {"type": "object"}):
        assert _example_of(example) == example


def test_the_last_words_to_the_narrator_ask_for_the_data_block(save):  # noqa: F811
    """Without it a real AI often stopped after the story, and nothing of the turn was recorded."""
    from axiom.testing.golden_harness import ScriptedLLMBackend, ScriptedTurnResponse

    seen = []

    class Narrator(ScriptedLLMBackend):
        def stream_tokens(self, messages, **kwargs):
            seen.append(messages)
            return super().stream_tokens(messages, **kwargs)

        def complete(self, messages, **kwargs):
            seen.append(messages)
            return super().complete(messages, **kwargs)

    session = _session(save)
    session._llm = Narrator([ScriptedTurnResponse(["It rains."], {"elapsed_minutes": 1})] * 6)
    session.take_turn("I wait")
    assert "~~~json" in seen[0][-1]["content"]
    seen.clear()
    session.regenerate_variant(1, [], "I wait")
    assert "~~~json" not in seen[0][-1]["content"]  # a new text, no new effects
