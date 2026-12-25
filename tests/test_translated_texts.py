"""Presets, world names and help texts follow the player's language."""
import re
import tomllib
from pathlib import Path

from axiom.db_helpers import read_universe_card_metadata
from axiom.presets import STAT_PRESETS, translated_presets

ROOT = Path(__file__).resolve().parent.parent
LANGUAGES = {p.stem: tomllib.loads(p.read_text(encoding="utf-8")) for p in (ROOT / "core" / "locales").glob("*.toml")}


def test_presets_keep_their_shape_in_every_language():
    for language, words in LANGUAGES.items():
        presets = translated_presets(words.__getitem__)
        for genre, stats in STAT_PRESETS.items():
            assert len({s["id"] for s in presets[genre]}) == len(stats)
            for original, shown in zip(stats, presets[genre], strict=True):
                assert shown["name"] and shown["description"], (language, genre)
                options = original["parameters"].get("options", [])
                assert len(shown["parameters"].get("options", [])) == len(options), (language, genre, shown["name"])
                if language == "en":
                    assert {k: v for k, v in shown.items() if k != "id"} == original


def test_the_name_of_a_world_is_shown_in_the_players_language(tmp_path, monkeypatch):
    from axiom.compile import compile_universe
    db = tmp_path / "w.db"
    compile_universe(ROOT / "universes" / "Small_Repairs", db)
    monkeypatch.setattr("axiom.config.load_config", lambda: type("C", (), {"language": "fr"})())
    assert read_universe_card_metadata(str(db))[0] == "Petites réparations"
    monkeypatch.setattr("axiom.config.load_config", lambda: type("C", (), {"language": "en"})())
    assert read_universe_card_metadata(str(db))[0] == "Small Repairs"


def test_help_texts_name_real_words_and_one_way_of_speaking():
    """French: "vous" everywhere; no old names of screens in any help page."""
    pages = {k: v for k, v in LANGUAGES["fr"].items() if k.startswith("doc_")}
    assert not [k for k, v in pages.items() if re.search(r"\b(tu|ton|tes|toi)\b", v.lower()) and not re.search(r"\b(son|le|un) ton\b|ton,|: ton", v.lower())]
    assert not [k for k in pages if k.endswith("_d")]
