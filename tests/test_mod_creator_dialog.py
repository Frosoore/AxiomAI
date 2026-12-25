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
        self.asked = []

    def complete(self, messages, **_kwargs):
        self.asked.append(messages[-1]["content"])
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


def _broken_test(answer):
    data = json.loads(answer)
    name = next(f for f in data["files"] if f.startswith("tests/"))
    good = data["files"][name]
    data["files"][name] = "def test_it():\n    assert 'thirst' == 'hunger'\n"
    return json.dumps(data), name, good


def test_the_ai_corrects_its_own_mod(qtbot, tmp_path, ai, creator):
    ai.answer, name, good = _broken_test(_answer(tmp_path, "me.fixed", "hook"))
    dialog = _dialog(qtbot, creator)
    _generate(qtbot, dialog)
    assert not dialog._fix_btn.isVisible()
    dialog._install_btn.click()
    qtbot.waitUntil(lambda: dialog._task is None, timeout=60000)
    assert dialog._fix_btn.isVisible() and dialog.installed_id is None

    ai.answer = ConnectionError("no AI here")
    dialog._fix_btn.click()
    qtbot.waitUntil(lambda: dialog._task is None, timeout=20000)
    assert dialog._fix_btn.isVisible()  # one can try again

    ai.answer = json.dumps({"files": {name: good}})  # only what changes
    dialog._fix_btn.click()
    qtbot.waitUntil(lambda: dialog._task is None, timeout=20000)
    assert "'thirst' == 'hunger'" in ai.asked[-1] and "AssertionError" in ai.asked[-1]
    assert not dialog._fix_btn.isVisible() and not is_mod_active("me.fixed")  # waits for the user
    dialog._install_btn.click()
    qtbot.waitUntil(lambda: dialog._task is None, timeout=60000)
    assert dialog.installed_id == "me.fixed", dialog._status.text()


@pytest.mark.parametrize("answers, code", [(["y", "y", "y"], 0), (["y", "n"], 1), (["y", "y", "n"], 0)])
def test_the_command_line_offers_the_correction(tmp_path, ai, monkeypatch, capsys, answers, code):
    from types import SimpleNamespace

    from axiom.cli.mods_cmd import run_mod_generate

    ai.answer, name, good = _broken_test(_answer(tmp_path, "me.cli", "hook"))
    asked = iter(answers)

    def answer(_question):
        if len(ai.asked) == 1:
            ai.answer = json.dumps({"files": {name: good}})
        return next(asked)

    get_kernel_registry(AppConfig())
    monkeypatch.setattr("builtins.input", answer)
    assert run_mod_generate(SimpleNamespace(prompt="x", yes=False)) == code
    assert (get_user_mods_dir() / "me.cli").exists() == (answers == ["y", "y", "y"])


def test_mistakes_seen_without_running_go_back_to_the_ai(tmp_path, creator):
    """A wrong hook name, then an unreadable answer, then the file that changes only."""
    good = json.loads(_answer(tmp_path, "me.retry", "hook"))
    wrong = {**good, "files": {**good["files"], "main.py": "def init(ctx:\n"}}
    seen = []

    class AI:
        answers = [json.dumps(wrong), "Oops {", json.dumps({"files": {"main.py": good["files"]["main.py"]}})]

        def complete(self, messages, **_kwargs):
            seen.append(messages)
            return LLMResponse(content=self.answers[len(seen) - 1], finish_reason="stop")

    result = creator.generate_mod("x", llm_backend=AI(), staged_mods_base_dir=tmp_path / "staged")
    assert result.validation_passed, result.error_report
    assert len(seen) == 3 and "main.py" in seen[1][-1]["content"] and "JSON" in seen[2][-1]["content"]


def test_the_web_page_can_ask_for_a_correction(tmp_path, ai, creator):
    from mods.axiom.ui.web.server import AxiomWebHandler

    ai.answer, name, good = _broken_test(_answer(tmp_path, "me.web", "hook"))
    sent = {}
    page = AxiomWebHandler.__new__(AxiomWebHandler)
    page.send_json = lambda data, status=200: sent.update(status=status, **{"data": data})
    page.send_error_json = lambda status, error: sent.update(status=status, data=error)
    page._reject_if_turn_busy = lambda: False
    page.handle_api_post("/api/mods/generate", {"prompt": "x"})
    staged = sent["data"]["staged_dir"]
    page.handle_api_post("/api/mods/apply", {"staged_dir": staged})
    assert sent["status"] == 422
    problem = sent["data"]
    for folder in ("", str(tmp_path), "/etc"):
        page.handle_api_post("/api/mods/fix", {"staged_dir": folder, "problem": problem})
        assert sent["status"] == 403
    ai.answer = json.dumps({"files": {name: good}})
    page.handle_api_post("/api/mods/fix", {"staged_dir": staged, "problem": problem})
    assert sent["status"] == 200 and sent["data"]["tests_passed"]
    page.handle_api_post("/api/mods/apply", {"staged_dir": staged})
    assert sent["status"] == 200, sent


def _installed_mod(tmp_path):
    from axiom.kernel.store import install_mod_from_file
    from axiom.kernel.archive import pack_mod

    folder = scaffold_mod("me.old", mod_type="content", target_dir=tmp_path / "me.old")
    (folder / "picture.png").write_bytes(b"\x89PNG\xff")
    install_mod_from_file(pack_mod(folder, output_path=tmp_path / "me.old.axmod"))
    return get_user_mods_dir() / "me.old"


def test_the_ai_changes_an_installed_mod_and_the_player_decides(qtbot, tmp_path, ai, creator):
    folder = _installed_mod(tmp_path)
    toml = (folder / "mod.toml").read_text(encoding="utf-8")
    ai.answer = json.dumps({"mod_id": "me.stolen", "files": {"mod.toml": toml.replace("0.1.0", "0.2.0"), "data/prompts/new.md": "Rain."}})
    dialog = _dialog(qtbot, creator, change=("me.old", "Old"))
    assert "Old" in dialog.windowTitle()
    _generate(qtbot, dialog, "It must rain")
    assert "It must rain" in ai.asked[0] and "0.1.0" in ai.asked[0]
    shown = dialog._files.toPlainText()
    assert "0.2.0" in shown and "Rain." in shown and "picture.png" not in shown
    assert (folder / "mod.toml").read_text(encoding="utf-8") == toml  # nothing before the click
    dialog._install_btn.click()
    qtbot.waitUntil(lambda: dialog._task is None, timeout=60000)
    assert dialog.installed_id == "me.old", dialog._status.text()
    assert "0.2.0" in (folder / "mod.toml").read_text(encoding="utf-8")
    assert (folder / "picture.png").read_bytes() == b"\x89PNG\xff"
    assert (folder.parent / ".me.old.replaced" / "mod.toml").read_text(encoding="utf-8") == toml


def test_an_example_is_changed_as_a_copy_that_takes_its_place(tmp_path, ai, creator):
    from axiom.kernel.loader import disable_mod_hot, enable_mod_hot, set_mod_enabled
    from axiom.config import save_config

    ai.answer = json.dumps({"files": {}})
    result = creator.change_mod("community.survival", "Nothing", staged_mods_base_dir=tmp_path / "staged")
    assert result.validation_passed, result.error_report
    assert result.mod_id == "my.survival" and result.manifest.ordering.conflicts == ["community.survival"]
    assert "/dev/null" not in result.file_diffs["main.py"]
    cfg = load_config()
    set_mod_enabled(cfg, "community.survival", True)
    save_config(cfg)
    enable_mod_hot("community.survival", config=cfg)
    creator.apply_generated_mod(result.staged_dir, run_tests=False)
    assert creator.start_applied_mod("my.survival") == ("now", "")
    assert is_mod_active("my.survival") and not is_mod_active("community.survival")
    disable_mod_hot("my.survival")


def test_the_ai_reads_neither_hidden_files_nor_links(tmp_path, ai, creator):
    folder = _installed_mod(tmp_path)
    (folder / ".env").write_text("KEY=very-secret", encoding="utf-8")
    (tmp_path / "outside.txt").write_text("very-secret", encoding="utf-8")
    (folder / "link.txt").symlink_to(tmp_path / "outside.txt")
    (folder / "venv").mkdir()
    (folder / "venv" / "pyvenv.cfg").write_text("very-secret", encoding="utf-8")
    (folder / "notes.md").write_bytes(b"one\r\ntwo\r\n")
    ai.answer = json.dumps({"files": {}})
    result = creator.change_mod("me.old", "Nothing", staged_mods_base_dir=tmp_path / "staged")
    assert "very-secret" not in str(ai.asked) and "one\\ntwo" in str(ai.asked).replace("\\\\", "\\")
    assert not any("/dev/null" in diff for diff in result.file_diffs.values())


def test_an_example_changed_twice_keeps_both_changes(tmp_path, ai, creator):
    for n, name in enumerate(("first", "second")):
        ai.answer = json.dumps({"files": {f"data/prompts/{name}.md": "Rain."}})
        result = creator.change_mod("community.survival", "More", staged_mods_base_dir=tmp_path / "staged")
        folder, _ = creator.apply_generated_mod(result.staged_dir, run_tests=False)
        assert folder.name == "my.survival"
    assert {p.name for p in (folder / "data/prompts").iterdir()} >= {"first.md", "second.md"}


def test_a_new_mod_does_not_take_the_name_of_an_official_one(tmp_path, creator):
    with pytest.raises(ValueError, match="shipped with Axiom"):
        creator._stage({"mod_id": "axiom.time", "files": {"mod.toml": "x"}}, tmp_path, None)


def test_an_official_mod_is_not_rewritten(creator):
    with pytest.raises(ValueError, match="official"):
        creator.change_mod("axiom.time", "x")


def test_the_ai_may_refuse_with_its_reason_or_lose_its_way_once(tmp_path):
    """A refusal is told as it is and not asked again; an answer cut once is asked again."""
    from axiom.backends.base import LLMResponse
    from mods.axiom.mod_creator import creator

    class Llm:
        def __init__(self, *answers):
            self.answers, self.asked = list(answers), []

        def complete(self, messages, **_kwargs):
            self.asked.append(messages)
            return self.answers.pop(0)

    refusal = LLMResponse('{"refused": "Un mod ne touche pas à Internet."}', None, "stop")
    llm = Llm(LLMResponse("", None, "length"), refusal)
    with pytest.raises(creator.ModRefusedError, match="^Un mod ne touche pas à Internet.$"):
        creator.generate_mod("Envoie mon nom", llm_backend=llm, staged_mods_base_dir=tmp_path / "staged")
    assert len(llm.asked) == 2 and not (tmp_path / "staged").exists()
    assert "in the language of the request" in creator.build_system_prompt() and "language of the request" in llm.asked[0][-1]["content"]


def test_a_forgotten_last_brace_does_not_lose_the_mod(tmp_path):
    """Seen with a real AI: the answer lacks its last brace, so only the inner object could be read."""
    from axiom.backends.base import LLMResponse
    from axiom.backends.universal import UniversalClient
    from mods.axiom.mod_creator import creator

    toml = '[mod]\nid = "community.steps"\nversion = "0.1.0"\naxiom_api = 1\nname = "Pas"\ndescription = "Compte les pas."\n'
    main, test = "def init(ctx):\n    pass\n", "def test_ok():\n    assert True\n"
    whole = json.dumps({"mod_id": "community.steps", "files": {"mod.toml": toml, "main.py": main, "tests/test_a.py": test}})
    text, call = UniversalClient.parse_tool_call(whole[:-1])
    llm = type("Llm", (), {"complete": lambda *_a, **_k: LLMResponse(text, call, "stop")})()
    made = creator.generate_mod("Compte mes pas", llm_backend=llm, staged_mods_base_dir=tmp_path / "staged")
    assert made.mod_id == "community.steps" and made.validation_passed, made.error_report
