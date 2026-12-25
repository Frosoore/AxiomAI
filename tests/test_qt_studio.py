"""The Creator Studio of the desktop: a list and a form over each table."""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt

_STATS = [
    {"stat_id": "hp", "name": "Health", "value_type": "numeric", "description": "Life",
     "parameters": {"min": 0, "max": 100, "temporary": True}},
    {"stat_id": "mood", "name": "Mood", "value_type": "categorical", "description": "",
     "parameters": {"options": ["calm", "afraid"], "start": "calm"}},
]
_DEATH = {
    "rule_id": "player_death", "priority": 5, "target_entity": "player",
    "conditions": {"operator": "AND", "clauses": [{"stat": "Health", "comparator": "<=", "value": 0}]},
    "actions": [{"type": "trigger_event", "event": "Player_Death"}],
}


def _field(view, label):
    return next(widget for field, _label, widget in view._fields if field.label == label)


@pytest.fixture
def stats(qtbot):
    from mods.axiom.ui.qt.ui.widgets.stat_definition_editor import StatDefinitionEditorWidget
    editor = StatDefinitionEditorWidget()
    qtbot.addWidget(editor)
    editor.populate(_STATS)
    qtbot.waitUntil(lambda: editor._table.currentRow() == 0)
    return editor


def test_looking_at_every_record_changes_nothing(qtbot, stats):
    from mods.axiom.ui.qt.ui.widgets.rule_editor import RuleEditorWidget
    for row in (1, 0, 1):
        stats._table.setCurrentCell(row, 1)
    assert stats.collect_data() == _STATS
    rules = RuleEditorWidget()
    qtbot.addWidget(rules)
    rules.set_stat_definitions(_STATS)
    fix = {**_DEATH, "rule_id": "b", "actions": [{"type": "stat_change", "stat": "Health", "delta": -5}]}
    rules.populate([dict(_DEATH), dict(fix)])
    for row in (1, 0, 1):
        rules._table.setCurrentCell(row, 0)
    assert rules.collect_data() == [_DEATH, fix]  # the death of the player was lost, 0 became "0"


def test_the_form_writes_the_record(qtbot, stats):
    said = []
    stats.changed.connect(lambda: said.append(1))
    qtbot.keyClicks(_field(stats.view, "name"), "!")
    _field(stats.view, "web_cr_desc").setPlainText("Blood\nand bones")
    top = stats._bounds["max"][1]
    top.selectAll()
    qtbot.keyClicks(top, "50")
    qtbot.keyClicks(stats._bounds["start"][1], "20")
    first = stats.collect_data()[0]
    assert first == {"stat_id": "hp", "name": "Health!", "value_type": "numeric", "description": "Blood\nand bones",
                     "parameters": {"min": 0, "max": 50, "start": 20, "temporary": True}}
    assert stats.collect_data()[1] == _STATS[1] and said
    assert stats.view.title(0) == "Health!" and stats.view.side(0) == "0 to 50"


def test_a_number_becomes_words(qtbot, stats):
    choice = _field(stats.view, "studio_counted")
    choice.setCurrentIndex(choice.findData("categorical"))
    assert not stats._choices.isHidden() and stats._bounds["min"][1].isHidden()
    qtbot.keyClicks(stats._choices, "well, hurt")
    assert stats.collect_data()[0]["parameters"]["options"] == ["well", "hurt"]


def test_add_search_delete_and_table(qtbot, stats):
    view = stats.view
    view.search.setText("mood")
    assert view.list.isRowHidden(0) and not view.list.isRowHidden(1)
    view.add_btn.click()  # the search would hide it
    assert not view.search.text() and stats._table.currentRow() == 2 and not view.list.isRowHidden(0)
    view.delete_btn.click()
    assert [s["stat_id"] for s in stats.collect_data()] == ["hp", "mood"]
    view.table_btn.click()
    assert view._pages.currentWidget().isAncestorOf(stats._table)
    view.table_btn.click()
    assert view._pages.currentWidget() is view.list


def test_a_rule_reads_as_a_sentence(qtbot):
    from mods.axiom.ui.qt.ui.widgets.rule_editor import RuleEditorWidget
    rules = RuleEditorWidget()
    qtbot.addWidget(rules)
    rules.set_stat_definitions(_STATS)
    rules.populate([dict(_DEATH)])
    assert rules.view.about(0) == "IF Health ≤ 0, THEN Trigger Event Player_Death"
    rules._cond_table.item(0, 2).setText("10")
    assert "≤ 10" in rules.view.about(0)


def test_answers_are_lines_and_keywords_are_kept(qtbot):
    from mods.axiom.ui.qt.ui.widgets.lore_book_editor import LoreBookEditorWidget
    from mods.axiom.ui.qt.ui.widgets.story_setup_editor import StorySetupEditorWidget
    question = {"setup_id": "job", "question": "Your job?", "type": "single_choice", "options": ["Médecin", "Cook"],
                "max_selections": 1, "priority": 0}
    setup = StorySetupEditorWidget()
    qtbot.addWidget(setup)
    setup.populate([question])
    setup._table.setCurrentCell(0, 1)
    assert setup.collect_data() == [question]
    answers = _field(setup.view, "studio_answers")
    assert answers.toPlainText() == "Médecin\nCook"
    answers.setPlainText("Médecin\nCook\nThief\n")
    assert setup.collect_data()[0]["options"] == ["Médecin", "Cook", "Thief"]

    lore = LoreBookEditorWidget()
    qtbot.addWidget(lore)
    lore.populate([{"entry_id": "e", "category": "Places", "name": "Port", "content": "Rain.", "keywords": "sea, boats"}])
    lore._table.setCurrentCell(0, 1)
    qtbot.keyClicks(_field(lore.view, "web_cr_keywords"), ", fog")
    assert lore.collect_data()[0]["keywords"] == "sea, boats, fog"


def test_a_place_is_corrected_beside_the_map(qtbot):
    from mods.axiom.ui.qt.ui.widgets.map_editor import MapEditorWidget
    editor = MapEditorWidget()
    qtbot.addWidget(editor)
    editor.populate([{"location_id": "a", "name": "Port", "scale": "city", "parent_id": None, "description": "Wet",
                      "x": 0, "y": 0}], [])
    assert editor._place.isHidden()
    editor._tree.setCurrentIndex(editor._tree_model.index(0, 0))
    assert not editor._place.isHidden() and editor._place_text.toPlainText() == "Wet"
    qtbot.keyClicks(editor._place_name, "!")
    editor._place_text.setPlainText("Dry")
    place = editor.collect_data()[0][0]
    assert (place["name"], place["description"]) == ("Port!", "Dry")
    assert editor._tree_model.item(0, 0).text() == "Port!"


def test_every_page_is_in_the_list(qtbot):
    from mods.axiom.ui.qt.ui.creator_studio_view import CreatorStudioView
    view = CreatorStudioView()
    qtbot.addWidget(view)
    names = [view._nav.item(i).text() for i in range(view._nav.count())
             if view._nav.item(i).flags() & Qt.ItemFlag.ItemIsSelectable]
    assert names == [view._tabs.tabText(i) for i in range(view._tabs.count()) if view._tabs.isTabVisible(i)]
