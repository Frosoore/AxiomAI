"""The web page for somebody who sees Axiom for the first time: what the server tells it,
and the few functions of app.js that decide what is shown."""

import json
import re
import shutil
import subprocess
import tomllib
import urllib.request
from pathlib import Path

import pytest

from tests.test_web_server import web_server  # noqa: F401  (fixture)

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "mods" / "axiom.ui.web" / "static"
JS = (STATIC / "app.js").read_text(encoding="utf-8")
HTML = (STATIC / "index.html").read_text(encoding="utf-8")


def _get(url):
    with urllib.request.urlopen(url) as res:
        return json.loads(res.read())


def _post(url, data):
    req = urllib.request.Request(url, json.dumps(data).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req) as res:
        return json.loads(res.read())


def test_every_text_of_the_page_exists_in_every_language():
    keys = set(re.findall(r"""\btr\('(\w+)'""", JS)) | set(re.findall(r"'(web_\w+[a-z])'", JS))
    keys |= set(re.findall(r'data-tr(?:-placeholder|-label|-title)?="(\w+)"', HTML))
    for path in sorted((ROOT / "core" / "locales").glob("*.toml")):
        texts = tomllib.loads(path.read_text(encoding="utf-8"))
        assert not sorted(keys - set(texts)), path.name


def test_no_browser_dialog_left():
    assert not re.search(r"(?<![\w.])(alert|confirm|prompt)\(", JS)


def test_page_only_runs_its_own_script(web_server):  # noqa: F811
    with urllib.request.urlopen(web_server + "/") as res:
        policy = res.headers["Content-Security-Policy"]
    assert "script-src 'self';" in policy
    assert not re.search(r"\son\w+=", HTML)  # an inline handler would not run


def test_language_shown_before_anything_is_saved(web_server):  # noqa: F811
    assert _get(web_server + "/api/translations?lang=fr")["web_new_game"] == "Nouvelle partie"


def test_connection_test_uses_what_is_typed_and_asks_the_ai(web_server, monkeypatch):  # noqa: F811
    from mods.axiom.ui.web import server
    seen = []

    class Ai:
        def __init__(self, cfg):
            self.cfg = cfg

        def problem(self):
            seen.append(self.cfg.universal_model)
            return "model not found" if self.cfg.universal_model == "missing" else ""

    monkeypatch.setattr(server, "_narrator", Ai)
    url = web_server + "/api/settings/test-connection"
    assert _post(url, {"config": {"llm_backend": "universal", "universal_model": "typed"}})["ok"] is True
    bad = _post(url, {"config": {"llm_backend": "universal", "universal_model": "missing"}})
    assert bad["ok"] is False and "not found" in bad["error"]
    assert seen == ["typed", "missing"]


def test_ai_status_says_when_the_key_is_missing(web_server, monkeypatch):  # noqa: F811
    from axiom.config import AppConfig
    from mods.axiom.ui.web import server
    monkeypatch.setattr(server, "load_config", lambda: AppConfig(llm_backend="venice", venice_api_key=""))
    status = _get(web_server + "/api/ai/status")
    assert status["ready"] is False and "key" in status["error"].lower()


def test_broken_world_is_listed_with_its_error(web_server, monkeypatch, tmp_path):  # noqa: F811
    from mods.axiom.ui.web import server
    (tmp_path / "Broken").mkdir()
    (tmp_path / "Broken" / "universe.toml").write_text("name = ", encoding="utf-8")
    monkeypatch.setattr(server, "get_universes_dir", lambda: tmp_path)
    worlds = [w for w in _get(web_server + "/api/universes") if w["name"] == "Broken"]
    assert worlds and worlds[0]["error"]


def test_memory_shows_the_story_so_far(monkeypatch):
    from mods.axiom.ui.web import server

    class Memory:
        def story_so_far(self, db_path, save_id, turn_id):
            return f"{save_id} up to {turn_id}"

    class Session:
        _db_path, _save_id, _turn_id = "db", "s1", 7

        class kernel_registry:
            get_service = staticmethod(lambda name: Memory() if name == "living_memory" else None)

        def get_memory_snapshot(self):
            return {"facts": []}

    monkeypatch.setattr(server, "ACTIVE_SESSION", Session())
    snapshot = server.build_memory_snapshot()
    assert snapshot["story"] == "s1 up to 7" and "living" in snapshot


def _js(names, expr):
    """Run `expr` with these functions of app.js."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    parts = [re.search(rf"^function {n}\(.*?^}}\n", JS, re.S | re.M).group(0) for n in names]
    code = "const STATE = {}, tr = (k, v) => JSON.stringify(v || k);\n" + "\n".join(parts)
    code += f"\nconsole.log(JSON.stringify({expr}));"
    return json.loads(subprocess.run([node, "-e", code], capture_output=True, text=True, check=True).stdout)


def test_numbers_are_shown_short():
    shown = _js(["fmtNum"], "[85.00074405, 47.66667, 100, '3.14159', 'friendly', 0].map(fmtNum)")
    assert [str(x) for x in shown] == ["85", "47.7", "100", "3.1", "friendly", "0"]


def test_ids_are_made_from_names():
    made = _js(["newId"], "[newId('', 'La Reine Zoé', [], 'x'), newId('', 'Bob', ['bob'], 'x'), "
                          "newId('', '!!', [], 'place'), newId('mine', 'Bob', [], 'x'), newId('', '東京', [], 'x')]")
    assert made == ["la_reine_zoe", "bob_2", "place", "mine", "東京"]


def test_ai_text_cannot_add_markup():
    html = _js(["escapeHtml", "safeUrl", "formatMarkdown"], json.dumps(None) + " || formatMarkdown("
               + json.dumps('# T\n<script>x</script> [a](javascript:y) ![b](z" onerror="w) **ok**') + ")")
    assert "<script" not in html and "javascript:" not in html and 'onerror="' not in html
    assert "<b>T</b>" in html and "<b>ok</b>" in html
