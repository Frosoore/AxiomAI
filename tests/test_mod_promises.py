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
