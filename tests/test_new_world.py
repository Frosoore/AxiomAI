"""A new world, one question at a time: the dialog of the desktop, and what is written."""

from __future__ import annotations

import sqlite3
from contextlib import closing

from axiom.db_helpers import create_new_save, provision_blank_universe
from axiom.schema import create_universe_db
from axiom.world_check import check_world
from core.localization import tr
from workers.new_world import write_start


def _world(tmp_path, **answers) -> str:
    db = str(tmp_path / "w.db")
    create_universe_db(db)
    provision_blank_universe(db, "Harbour")
    write_start(db, answers)
    return db


def test_a_world_of_five_answers_is_complete_and_can_be_played(tmp_path) -> None:
    db = _world(tmp_path, description="A port.", world="It always rains.", place="The quay", opening="Rain.",
                person="Ada", who="Sells maps.", health=True, money=True)
    assert check_world(db) == [("world_check_blank", {"name": "The quay"})]  # its description is not asked
    create_new_save(db, "Alix", "Hardcore")
    with closing(sqlite3.connect(db)) as conn:
        stats = dict(conn.execute("SELECT stat_key, stat_value FROM Entity_Stats WHERE entity_id = 'player'"))
        assert stats == {"Location": "start", tr("new_world_health"): "100", tr("new_world_money"): "20"}
        assert conn.execute("SELECT count(*) FROM Rules WHERE actions LIKE '%Player_Death%'").fetchone() == (1,)


def test_only_the_name_is_needed(tmp_path) -> None:
    db = _world(tmp_path, health=False)
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute("SELECT entity_id FROM Entities").fetchall() == [("player",)]
        assert not conn.execute("SELECT 1 FROM Rules").fetchall()


def test_the_dialog_asks_one_question_at_a_time(qtbot) -> None:
    from mods.axiom.ui.qt.ui.new_world_dialog import STEPS, NewWorldDialog

    dialog = NewWorldDialog()
    qtbot.addWidget(dialog)
    dialog.show()
    assert not dialog._next.isEnabled() and not dialog._back.isVisible()
    dialog.fields["name"].setText("Harbour")
    for _ in STEPS[1:]:
        dialog._next.click()
    dialog.fields["money"].setChecked(True)
    assert dialog._next.text() == tr("web_create_world") and dialog._back.isVisible()
    dialog._next.click()
    assert dialog.result() == NewWorldDialog.DialogCode.Accepted
    assert dialog.answers() == {"name": "Harbour", "description": "", "world": "", "place": "", "opening": "",
                                "person": "", "who": "", "health": True, "money": True}


def test_every_progress_message_of_the_workers_is_said_in_the_players_language() -> None:
    import re
    from pathlib import Path

    from mods.axiom.ui.qt.ui.main_window import _INTERNAL_STATUS

    for path in (Path(__file__).parent.parent / "workers").glob("*.py"):
        for formatted, message in re.findall(r'status_update\.emit\((f?)"([^"]*)"\)', path.read_text(encoding="utf-8")):
            assert not formatted and message in _INTERNAL_STATUS, f"{path.name}: {message}"


def test_an_unnamed_month_is_said_in_the_players_language(monkeypatch) -> None:
    import core.localization as loc

    monkeypatch.setattr(loc, "_CURRENT_LANG", "fr")
    assert (loc.month_words("Month 3"), loc.month_words("Firstmelt")) == ("mois 3, jour", "Firstmelt")
