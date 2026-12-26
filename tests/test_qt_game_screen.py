"""The desktop's game screen: the map the player knows, what a turn counted, undoing a turn."""

import json
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QMessageBox, QPushButton

from axiom.schema import get_connection
from core.localization import set_language, tr

PLACES = [("inn", "The Inn", 0, 0), ("mill", "The Mill", 1, 0), ("wood", "Old Wood", 2, 0), ("lair", "Secret Lair", 3, 0),
          ("keep", "Grey Keep", 9, 9)]


@pytest.fixture
def world(tmp_path):
    from axiom.schema import create_universe_db

    db = str(tmp_path / "u.db")
    create_universe_db(db)
    with get_connection(db) as conn:
        conn.executemany("INSERT INTO Locations (location_id, name, scale, x, y) VALUES (?, ?, 'zone', ?, ?);", PLACES)
        for a, b, km in (("inn", "mill", 3), ("mill", "wood", 0), ("wood", "lair", 5)):
            conn.execute("INSERT INTO Location_Connections VALUES (?, ?, ?);", (a, b, km))
            conn.execute("INSERT INTO Location_Connections VALUES (?, ?, ?);", (b, a, km))
        conn.execute("INSERT INTO Entities (entity_id, entity_type, name) VALUES ('p', 'player', 'Ysa');")
        conn.execute("INSERT INTO Entity_Stats VALUES ('p', 'Location', 'inn');")
        conn.execute("INSERT INTO Saves (save_id, player_name, difficulty, last_updated) VALUES ('s', 'Ysa', 'Normal', '');")
        conn.commit()
    return db


def _log(db, turn, kind, payload):
    with get_connection(db) as conn:
        conn.execute("INSERT INTO Event_Log (save_id, turn_id, event_type, target_entity, payload) VALUES ('s', ?, ?, 'p', ?);",
                     (turn, kind, json.dumps(payload)))
        conn.commit()


def _states(data):
    return {p["id"]: p["state"] for p in data["places"]}


def test_the_map_tells_only_what_the_player_knows(world):
    from axiom.player_map import known_map

    start = known_map(world, "s", "p", "inn")
    assert _states(start) == {"inn": "here", "mill": "heard"}
    assert next(p for p in start["places"] if p["id"] == "mill")["distance_km"] == 3

    _log(world, 1, "stat_set", {"entity_id": "p", "stat_key": "Location", "value": "mill"})
    _log(world, 1, "narrative_text", {"active": 0, "variants": ["From the hill you see Grey Keep."]})
    moved = known_map(world, "s", "p", "mill")
    assert _states(moved) == {"inn": "visited", "mill": "here", "wood": "heard", "keep": "heard"}
    assert "lair" not in json.dumps(moved)
    assert len(moved["links"]) == 2  # once whatever the direction


def test_a_move_that_no_longer_counts_was_not_made(world):
    from axiom.player_map import known_map

    _log(world, 1, "stat_set", {"entity_id": "p", "stat_key": "Location", "value": "wood", "undone": True})
    assert "wood" not in _states(known_map(world, "s", "p", "inn"))


def test_places_at_the_same_point_are_drawn_apart():
    from mods.axiom.ui.qt.ui.widgets.story_map import around, spread

    places = [{"id": str(i), "x": 5.0, "y": 5.0} for i in range(9)]
    for points in (spread(places, 700, 500), around(places, "0")):
        found = [(round(p.x(), 2), round(p.y(), 2)) for p in points.values()]
        assert len(set(found)) == 9


def test_going_somewhere_writes_the_action(world, qtbot):
    from axiom.player_map import known_map
    from mods.axiom.ui.qt.ui.place_panel import MapDialog, PlacePanel

    panel = PlacePanel()
    qtbot.addWidget(panel)
    asked = []
    panel.travel_requested.connect(lambda *place: asked.append(place))
    panel.show_map(known_map(world, "s", "p", "inn"))
    next(b for b in panel.findChildren(QPushButton) if "Mill" in b.text()).click()
    assert asked == [("mill", "The Mill")]
    assert any(tr("web_minutes", count=45) in b.text() for b in panel.findChildren(QPushButton))  # 3 km on foot
    panel.show_map({"here": "", "places": [], "links": []})
    assert panel.isHidden()  # a world without places

    dialog = MapDialog(known_map(world, "s", "p", "inn"))
    qtbot.addWidget(dialog)
    assert dialog.go_btn.isHidden()  # already there
    dialog.choose("mill")
    assert not dialog.go_btn.isHidden() and dialog.chosen()["name"] == "The Mill"


def test_what_a_turn_counted_in_words():
    from mods.axiom.ui.qt.ui.turn_changes import told, worth_telling

    set_language("en")
    health = {"kind": "stat", "entity_name": "Ysa", "stat": "Health", "before": "80", "after": "72", "counted": True}
    plate = {"kind": "item", "entity_name": "", "action": "add", "item_name": "Plate", "quantity": 2, "from_name": "",
             "to_name": "Ysa", "counted": True}
    assert told(health) == "Ysa · Health: 80 → 72"
    assert told(plate) == "Ysa: + 2 Plate"
    assert told({**plate, "action": "move", "quantity": 1, "from_name": "Ysa", "to_name": "Osei"}) == "Plate: Ysa → Osei"
    assert (told(health, player="Ysa"), told(plate, player="Ysa")) == ("Health: 80 → 72", "+ 2 Plate")
    assert told({**plate, "to_name": "Ann"}, player="Ysa") == "Ann: + 2 Plate"  # not a gain of the player
    assert worth_telling(health, "Ysa") and worth_telling(plate, "Ysa")
    assert not worth_telling({**health, "after": "79.9"}, "Ysa")  # a drift
    assert not worth_telling({**health, "counted": False}, "Ysa")


def test_a_change_is_unticked_in_the_game(world, qtbot):
    from mods.axiom.ui.qt.ui.turn_changes import ChangesDialog
    from workers.db_tasks import LoadSceneTask, SetChangeCountedTask

    _log(world, 1, "stat_set", {"entity_id": "p", "stat_key": "Location", "value": "mill"})
    changes = LoadSceneTask(world, "s", "p", "mill").execute()["changes"]
    assert [(c["before"], c["after"]) for c in changes] == [("The Inn", "The Mill")]  # not the ids
    dialog = ChangesDialog(changes)
    qtbot.addWidget(dialog)
    asked = []
    dialog.counted_changed.connect(lambda change_id, on: asked.append((change_id, on)))
    dialog.boxes[0].click()
    dialog.put_back()  # refused by the engine
    assert dialog.boxes[0].isChecked() and not dialog.boxes[0].font().strikeOut() and len(asked) == 1
    asked.clear()
    dialog.boxes[0].click()
    assert asked == [(changes[0]["id"], False)]
    assert SetChangeCountedTask(world, "s", *asked[0]).execute() == ""
    assert not LoadSceneTask(world, "s", "p", "inn").execute()["changes"][0]["counted"]
    assert SetChangeCountedTask(world, "s", 999, False).execute() == "unknown"


def test_only_the_last_text_has_buttons(qtbot):
    from mods.axiom.ui.qt.ui.widgets.chat_display import ChatDisplayWidget

    chat = ChatDisplayWidget()
    qtbot.addWidget(chat)
    chat.append_user_message("I knock.", turn_id=1)
    chat.append_assistant_separator()
    chat.append_token("The door opens.")
    chat.flush_final_buffer()
    chat.append_variants_nav(1, 1, 2, is_latest=True)
    assert "regenerate:1" in chat._narrative_display.toHtml()
    chat.append_user_message("I go in.", turn_id=2)
    html = chat._narrative_display.toHtml()
    assert "regenerate:1" not in html and "variant:1:0" in html  # its other versions stay
    text = chat._narrative_display.toPlainText()
    assert text.index("I knock.") < text.index("The door opens.") < text.index("I go in.")

    from PySide6.QtWidgets import QMenu
    asked = []
    chat.edit_message_requested.connect(lambda kind, turn: asked.append((kind, turn)))
    menu = QMenu()
    qtbot.addWidget(menu)
    chat._add_edit_entry(text.index("The door opens.") + 3, menu)  # an older text is still corrected
    menu.actions()[0].trigger()
    assert asked == [("narrative_text", 1)]


def _view(qtbot):
    from mods.axiom.ui.qt.ui.tabletop_view import TabletopView

    view = TabletopView(main_window=SimpleNamespace(on_status_update=lambda *_: None))
    qtbot.addWidget(view)
    went = []
    view._db_worker = SimpleNamespace(execute_rewind=lambda save, turn: went.append(turn))
    view._session_ready, view._turn_id = True, 4
    view._history = [{"turn_id": 4, "event_type": "user_input", "payload": {"text": "I run."}}]
    return view, went


def test_undo_gives_the_action_back(qtbot, monkeypatch):
    view, went = _view(qtbot)
    monkeypatch.setattr(QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.No)
    view._on_undo_clicked()
    assert went == [] and not view._rewind_in_progress
    monkeypatch.setattr(QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Yes)
    view._on_undo_clicked()
    assert went == [3] and view._chat._input_box.toPlainText() == "I run."
    view._on_undo_clicked()  # still going back: nothing more
    assert went == [3]


def test_no_volume_to_set_while_nothing_plays(qtbot, no_first_launch):
    from mods.axiom.ui.qt.ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    assert window._volume_container.isHidden()
    window._ambiance_manager.update_ambiance = lambda tag: True
    window.update_audio_ambiance("combat")
    assert not window._volume_container.isHidden() and tr("ambiance")


def test_the_map_travels_and_says_why_not(world, qtbot, monkeypatch):
    """The place is told to the engine while the action names it; refused, it is an ordinary action."""
    from axiom.world_map import TravelError
    from workers.narrative_worker import NarrativeWorker

    view, _went = _view(qtbot)
    made = []

    class Worker(NarrativeWorker):
        def start(self):
            made.append(self)

    monkeypatch.setattr("workers.narrative_worker.NarrativeWorker", Worker)
    told = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a: told.append(a[-1]))
    view._write_travel("mill", "The Mill")
    view._chat._input_box.insertPlainText(" Slowly.")
    view._chat._on_send_clicked()
    assert made[-1]._travel_to == "mill"

    class Refusing:
        def take_turn(self, _text, travel_to="", **_k):
            raise TravelError("no_way", travel_to)

    made[-1]._make_session = Refusing
    made[-1].run()
    assert told == [tr("travel_no_way")] and "Slowly" in view._chat._input_box.toPlainText()
    view._chat._on_send_clicked()
    assert len(made) == 2 and made[-1]._travel_to == ""
    view._write_travel("mill", "The Mill")
    view._on_send_message("I sleep.")
    assert made[-1]._travel_to == ""


def test_a_draft_is_kept_and_naming_a_place_is_not_going_there(qtbot):
    view, _went = _view(qtbot)
    box = view._chat._input_box
    box.setPlainText("I greet Ann.")
    view._write_travel("mill", "The Mill")
    view._write_travel("inn", "The Inn")
    assert box.toPlainText() == "I greet Ann. " + tr("web_i_go_to", name="The Inn")
    assert view._travel[1].rstrip(".") not in "I ask Ann about The Inn, without moving"
