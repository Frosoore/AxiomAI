"""The desktop game screen, played for real with a fake AI (hostile review, 2026-12-24, lot G)."""

import sqlite3
import threading
from contextlib import closing
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from PySide6.QtWidgets import QMessageBox

from axiom.savestore import create_save
from axiom.schema import create_universe_db
from mods.axiom.ui.qt.ui.tabletop_view import TabletopView
from tests.test_review_saves import FakeAI


@pytest.fixture
def game(qtbot, tmp_path, monkeypatch):
    """(view, fake AI, open(save_name) -> save info), without the semantic memory."""
    ai = FakeAI()
    monkeypatch.setattr("axiom.session.resolve_llm_backend", lambda *_a, **_k: ai)
    monkeypatch.setattr("mods.axiom.ui.qt.ui.tabletop_view._service", lambda _name: None)
    for box in ("critical", "warning", "information"):
        monkeypatch.setattr(QMessageBox, box, MagicMock(return_value=QMessageBox.Ok))
    universe = tmp_path / "universes" / "U.db"
    universe.parent.mkdir()
    create_universe_db(str(universe))
    with closing(sqlite3.connect(universe)) as conn:
        conn.execute("INSERT INTO Universe_Meta VALUES ('first_message', 'Welcome.')")
        conn.commit()
    window = MagicMock()
    view = TabletopView(main_window=window)
    qtbot.addWidget(view)

    def open_save(name, difficulty="Normal"):
        info = create_save(str(universe), name, difficulty)
        with qtbot.waitSignal(view.session_loaded, timeout=15000):
            view.load_session(info["db_path"], info["save_id"])
        return info

    yield view, ai, open_save
    view._leave_session()
    from mods.axiom.ui.qt.ui import tabletop_view
    for worker in tabletop_view._ENDING_WORKERS:
        worker.wait(10000)
    # Nothing may still run when the next test starts.
    if view._db_worker is not None:
        view._db_worker._pool.waitForDone(10000)
    for thread in threading.enumerate():
        if thread.daemon and thread.name.startswith("axiom"):
            thread.join(10)


def _play(qtbot, view, text):
    view._on_send_message(text)
    qtbot.waitUntil(lambda: not view._is_busy() and view._chat._send_button.isEnabled(), timeout=15000)


def _messages(info):
    with closing(sqlite3.connect(info["db_path"])) as conn:
        return conn.execute(
            "SELECT turn_id FROM Event_Log WHERE event_type='user_input' ORDER BY turn_id").fetchall()


def test_leaving_during_a_turn_does_not_pour_it_into_the_next_game(game, qtbot):
    view, ai, open_save = game
    first = open_save("Ann")
    release = threading.Event()
    ai.answers = [lambda: release.wait(10) and "TEXT OF ANN"]
    view._on_send_message("I sing")
    worker = view._narrative_worker
    qtbot.waitUntil(lambda: not ai.answers, timeout=10000)
    view._on_hub_clicked()
    second = open_save("Bea")
    release.set()
    assert worker.wait(10000)
    qtbot.wait(100)
    assert "TEXT OF ANN" not in view._chat._narrative_display.toPlainText()
    assert view._turn_id == 0 and _messages(first) == [] and _messages(second) == []


def test_moving_the_verbosity_slider_during_a_turn_changes_nothing_else(game, qtbot):
    view, ai, open_save = game
    open_save("Ann")
    release = threading.Event()
    ai.answers = [lambda: release.wait(10) and "Done."]
    view._on_send_message("I sing")
    qtbot.waitUntil(lambda: not ai.answers, timeout=10000)
    view._on_verbosity_changed(0)
    view._on_regenerate_requested(1)
    view._on_rewind_clicked()
    qtbot.wait(300)
    assert view._turn_id == 1 and "I sing" in view._chat._narrative_display.toPlainText()
    assert not view._chat._send_button.isEnabled() and view._regen_worker is None
    release.set()
    qtbot.waitUntil(lambda: not view._is_busy(), timeout=10000)


def test_editing_a_message_with_a_failing_ai_keeps_the_game(game, qtbot, monkeypatch):
    view, ai, open_save = game
    info = open_save("Ann")
    for text in ("one", "two", "three"):
        _play(qtbot, view, text)
    ai.answers = [RuntimeError("down")]
    monkeypatch.setattr("PySide6.QtWidgets.QInputDialog.getMultiLineText", lambda *_a: ("ONE", True))
    view._on_edit_message_requested("user_input", 1)
    qtbot.waitUntil(lambda: not view._is_busy() and view._turn_id == 3, timeout=15000)
    assert len(_messages(info)) == 3
    view._on_edit_message_requested("user_input", 2)
    qtbot.waitUntil(lambda: not view._is_busy() and view._chat._send_button.isEnabled(), timeout=15000)
    assert view._turn_id == 2 and len(_messages(info)) == 2


def test_hardcore_death_deletes_the_save(game, qtbot):
    view, _ai, open_save = game
    info = open_save("Ann", "Hardcore")
    result = MagicMock(triggered_rules=[{"rule_id": "r", "actions": [{"type": "trigger_event", "event": "Player_Death"}]}])
    assert view._check_for_player_death(result) is True
    qtbot.waitUntil(lambda: view._main_window.show_hub.called, timeout=15000)
    assert not Path(info["db_path"]).exists()


def test_hardcore_death_never_deletes_a_universe_that_holds_the_save(tmp_path):
    from axiom.saves import create_new_save
    from workers.hardcore_worker import HardcoreWorker

    universe = tmp_path / "U.db"
    create_universe_db(str(universe))
    save_id = create_new_save(str(universe), "Ann", "Hardcore")
    HardcoreWorker(str(universe), save_id, str(tmp_path), str(tmp_path / "v"))._execute()
    assert universe.exists()


def test_a_game_that_cannot_be_read_goes_back_to_the_hub(game, qtbot, tmp_path):
    view, _ai, _open = game
    broken = tmp_path / "save_x.db"
    with closing(sqlite3.connect(broken)) as conn:
        conn.execute("CREATE TABLE T (x)")
    with qtbot.waitSignal(view.loading_failed, timeout=15000):
        view.load_session(str(broken), "x")
    qtbot.wait(300)
    assert QMessageBox.critical.call_count == 1
