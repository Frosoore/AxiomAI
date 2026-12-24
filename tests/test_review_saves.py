"""Games survive corrections, rewinds and failures (hostile review of 2026-12-24, lot A)."""

import sqlite3
from contextlib import closing

import pytest

from axiom.backends.base import GenerationCancelled, LLMBackend, LLMResponse
from axiom.canonize import _insert_session_canon
from axiom.config import AppConfig, load_config, save_config
from axiom.events import EventSourcer
from axiom.kernel.loader import bootstrap_all_mods, is_safe_mode, set_safe_mode
from axiom.saves import apply_correction, apply_structured_state, materialize_state
from axiom.savestore import create_save, fork_save_separated
from axiom.schema import create_universe_db
from axiom.session import Session


class FakeAI(LLMBackend):
    """Each answer is a text, an exception, or a function called while "the AI writes"."""

    def __init__(self, *answers):
        self.answers = list(answers)

    def is_available(self):
        return True

    def _next(self):
        answer = self.answers.pop(0) if self.answers else "Nothing happens."
        if callable(answer):
            answer = answer()
        if isinstance(answer, BaseException):
            raise answer
        return answer

    def complete(self, messages, **_kwargs):
        text = self._next()
        return LLMResponse(content=text, narrative_text=text)

    def stream_tokens(self, messages, **_kwargs):
        yield self._next()


@pytest.fixture
def save(tmp_path):
    universe = tmp_path / "universes" / "U.db"
    universe.parent.mkdir()
    create_universe_db(str(universe))
    with closing(sqlite3.connect(universe)) as conn:
        conn.execute("INSERT INTO Entities (entity_id, entity_type, name, description) VALUES ('bob','npc','Bob','')")
        conn.execute("INSERT INTO Entity_Stats VALUES ('bob','HP','10')")
        conn.execute("INSERT INTO Stat_Definitions (stat_id, name, description, value_type, parameters) "
                     "VALUES ('HP','HP','','numeric','{}')")
        conn.commit()
    info = create_save(str(universe), "Ann", "Normal")
    return info["db_path"], info["save_id"]


def _session(save):
    return Session(save[0], save[1], llm=FakeAI())


def _turns(save):
    with closing(sqlite3.connect(save[0])) as conn:
        return conn.execute("SELECT turn_id, payload FROM Event_Log WHERE event_type='user_input' ORDER BY event_id").fetchall()


def test_correcting_a_save_keeps_the_dates_of_its_lore(save):
    db, sid = save
    with closing(sqlite3.connect(db)) as conn:
        conn.executemany(
            "INSERT INTO Session_Lore (entry_id, save_id, category, name, keywords, content, origin_turn) "
            "VALUES (?, ?, 'c', ?, '', 'text', ?)", [("g", sid, "Genesis", 0), ("o", sid, "Oath", 2), ("t", sid, "Tpyo", 8)])
        conn.commit()
    EventSourcer(db).append_event(sid, 10, "user_input", "player", {"text": "x"})

    def dates():
        with closing(sqlite3.connect(db)) as conn:
            return dict(conn.execute("SELECT name, origin_turn FROM Session_Lore"))

    lore = [{k: v for k, v in e.items() if k != "origin_turn"} for e in materialize_state(db, sid)["session_lore"]]
    next(e for e in lore if e["entry_id"] == "t")["name"] = "Typo"
    apply_correction(db, sid, {"session_lore": lore})
    assert dates() == {"Genesis": 0, "Oath": 2, "Typo": 8}
    apply_structured_state(db, sid, {"session_lore": materialize_state(db, sid)["session_lore"]})
    assert dates() == {"Genesis": 0, "Oath": 2, "Typo": 8}
    apply_correction(db, sid, {"session_lore": []}, at_turn=2)
    assert dates() == {"Typo": 8}


def test_a_correction_of_the_past_does_not_change_the_present(save):
    db, sid = save
    log = EventSourcer(db)
    for turn, value in ((2, "8"), (9, "3")):
        log.append_event(sid, turn, "stat_set", "bob", {"entity_id": "bob", "stat_key": "HP", "value": value})
    apply_correction(db, sid, {"entities": {"bob": {"HP": "20"}}}, at_turn=2)
    assert log.state_at(sid, up_to_turn_id=2)["bob"]["HP"] == "20"
    assert log.state_at(sid)["bob"]["HP"] == "3"


def test_canonized_characters_follow_rewinds_and_forks(save):
    db, sid = save
    log = EventSourcer(db)
    log.append_event(sid, 1, "user_input", "player", {"text": "x"})
    _insert_session_canon(db, [{"name": "Early"}], [], origin_turn=1, save_id=sid)
    log.append_event(sid, 5, "user_input", "player", {"text": "y"})
    _insert_session_canon(db, [{"name": "Zed"}], [], origin_turn=5, save_id=sid)

    def names(path):
        with closing(sqlite3.connect(path)) as conn:
            return {r[0] for r in conn.execute("SELECT name FROM Entities WHERE entity_type='npc'")}

    fork = fork_save_separated(db, sid, at_turn=2)
    assert names(fork["db_path"]) == {"Bob", "Early"} and names(db) == {"Bob", "Early", "Zed"}
    _session(save).rewind(1)
    assert names(db) == {"Bob", "Early"}


def test_a_turn_is_dropped_if_the_game_went_back_meanwhile(save):
    session = _session(save)
    session.take_turn("a")
    session.take_turn("b")
    session._llm.answers = [lambda: session.rewind(1) and "Three."]
    with pytest.raises(GenerationCancelled):
        session.take_turn("c")
    assert [t for t, _ in _turns(save)] == [1] and session.turn_id == 1
    session.take_turn("d")
    assert [t for t, _ in _turns(save)] == [1, 2]


def test_editing_a_message_never_loses_the_game(save):
    session = _session(save)
    for text in "abc":
        session.take_turn(text)
    before = _turns(save)
    session._llm.answers = [ConnectionError("down")]
    with pytest.raises(ConnectionError):
        session.replace_player_message(1, "z")
    assert _turns(save) == before and session.turn_id == 3
    session.replace_player_message(2, "z")
    assert [t for t, _ in _turns(save)] == [1, 2] and "z" in _turns(save)[1][1]


def test_unreadable_settings_are_kept_aside(tmp_path):
    from axiom.paths import get_settings_file

    save_config(AppConfig(gemini_api_key="mine"))
    path = get_settings_file()
    text = path.read_text(encoding="utf-8")
    path.write_text(text, encoding="utf-8-sig")
    assert load_config().gemini_api_key == "mine"
    path.write_text(text[:-1] + ",}", encoding="utf-8")
    config = load_config()
    save_config(config)
    assert "mine" in path.with_name("settings.json.unreadable").read_text(encoding="utf-8")
    assert not list(path.parent.glob("*.tmp"))


def test_safe_mode_still_rewinds_the_data_of_the_mods():
    from axiom.storage_registry import find_storage_spec

    assert not is_safe_mode()
    set_safe_mode(True)
    bootstrap_all_mods(config=AppConfig())
    for table in ("Timeline", "Facts", "Active_Modifiers", "Item_Instances"):
        assert find_storage_spec(table) is not None, table
