"""AI mod creator in the desktop app (TICKET-155): describe, read, install, play at once."""

import json

import pytest

from axiom.backends.base import LLMResponse
from axiom.config import AppConfig, load_config
from axiom.kernel.loader import get_kernel_registry, get_user_mods_dir, is_mod_active
from axiom.kernel.scaffold import scaffold_mod
from core.localization import tr


class _FakeAI:
    def __init__(self, answer):
        self.answer = answer

    def complete(self, _messages, **_kwargs):
        if isinstance(self.answer, Exception):
            raise self.answer
        return LLMResponse(content=self.answer, finish_reason="stop")


@pytest.fixture
def ai(monkeypatch):
    fake = _FakeAI("")
    monkeypatch.setattr("axiom.session.resolve_llm_backend", lambda *a, **k: fake)
    return fake


@pytest.fixture
def creator():
    return get_kernel_registry(AppConfig()).get_service("mod_creator")


def _answer(tmp_path, mod_id, mod_type):
    folder = scaffold_mod(mod_id, mod_type=mod_type, target_dir=tmp_path / mod_id)
    files = {
        p.relative_to(folder).as_posix(): p.read_text(encoding="utf-8")
        for p in folder.rglob("*") if p.is_file()
    }
    return json.dumps({"mod_id": mod_id, "files": files})


def _dialog(qtbot, creator, **kwargs):
    from mods.axiom.ui.qt.ui.mod_creator_dialog import ModCreatorDialog

    dialog = ModCreatorDialog(creator, **kwargs)
    qtbot.addWidget(dialog)
    dialog.show()
    return dialog


def _generate(qtbot, dialog, text="A thirst gauge"):
    dialog._prompt.setPlainText(text)
    dialog._generate_btn.click()
    assert not dialog._generate_btn.isEnabled()
    qtbot.waitUntil(lambda: dialog._task is None, timeout=20000)


@pytest.mark.parametrize("mod_type, notice", [("content", "mod_creator_no_code"), ("hook", "mod_creator_has_code")])
def test_create_read_install_and_play_without_restart(qtbot, tmp_path, ai, creator, mod_type, notice):
    mod_id = f"me.thirst_{mod_type}"
    ai.answer = _answer(tmp_path, mod_id, mod_type)
    dialog = _dialog(qtbot, creator)
    assert not dialog._generate_btn.isEnabled() and not dialog._install_btn.isVisible()

    _generate(qtbot, dialog)
    assert tr(notice) in dialog._summary.text() and mod_id in dialog._summary.text()
    assert dialog._install_btn.isVisible() and not dialog._files.isVisible()
    dialog._show_files.setChecked(True)
    assert "mod.toml" in dialog._files.toPlainText() and dialog._files.isVisible()
    assert not (get_user_mods_dir() / mod_id).exists() and not is_mod_active(mod_id)

    dialog._install_btn.click()
    dialog.reject()  # refused while installing
    assert dialog.isVisible()
    qtbot.waitUntil(lambda: dialog._task is None, timeout=60000)
    assert dialog.installed_id == mod_id, dialog._status.text()
    assert is_mod_active(mod_id) and load_config().mod_settings[mod_id]["enabled"] is True
    assert "me.thirst" in dialog._status.text() or "hirst" in dialog._status.text()
    assert not dialog._install_btn.isVisible()

    # Same mod written again: the running version stays until the next launch, and we say so.
    _generate(qtbot, dialog)
    dialog._install_btn.click()
    qtbot.waitUntil(lambda: dialog._task is None, timeout=60000)
    assert dialog._status.text() != "" and creator.start_applied_mod(mod_id) == ("next_launch", "")


def test_errors_are_shown_and_nothing_is_installed(qtbot, tmp_path, ai, creator):
    dialog = _dialog(qtbot, creator)
    for answer in (ConnectionError("no AI here"), "Sorry, I cannot do that. " * 200):
        ai.answer = answer
        _generate(qtbot, dialog)
        assert not dialog._install_btn.isVisible() and 0 < len(dialog._status.text()) < 1200

    broken = json.loads(_answer(tmp_path, "me.broken", "hook"))
    broken["files"]["main.py"] = "def init(ctx:\n"
    ai.answer = json.dumps(broken)
    _generate(qtbot, dialog)
    assert dialog._status.text().startswith(tr("mod_creator_invalid"))
    assert not dialog._install_btn.isVisible() and dialog.installed_id is None


def test_no_installation_during_a_turn(qtbot, tmp_path, ai, creator):
    ai.answer = _answer(tmp_path, "me.busy", "content")
    dialog = _dialog(qtbot, creator, turn_running=lambda: True)
    _generate(qtbot, dialog)
    dialog._install_btn.click()
    assert dialog._task is None and dialog._status.text() == tr("mod_creator_turn_running")
    assert not (get_user_mods_dir() / "me.busy").exists()


def test_mods_manager_offers_it_and_lists_the_new_mod(qtbot, tmp_path, ai, creator, monkeypatch):
    from axiom.kernel.loader import disable_mod_hot
    from mods.axiom.ui.qt.ui import mod_creator_dialog
    from mods.axiom.ui.qt.ui.mods_dialog import ModsDialog

    ai.answer = _answer(tmp_path, "me.listed", "content")
    manager = ModsDialog()
    qtbot.addWidget(manager)
    manager.show()
    assert manager._create_btn.isVisible()

    def play(dialog):
        dialog.show()
        _generate(qtbot, dialog)
        dialog._install_btn.click()
        qtbot.waitUntil(lambda: dialog._task is None, timeout=60000)

    monkeypatch.setattr(mod_creator_dialog.ModCreatorDialog, "exec", play)
    manager._create_btn.click()
    assert manager._current_manifest.id == "me.listed"
    assert manager._cfg.mod_settings["me.listed"]["enabled"] is True

    disable_mod_hot("axiom.mod_creator")
    manager._apply_filter()
    assert not manager._create_btn.isVisible()
