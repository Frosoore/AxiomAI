"""The web page for somebody who sees Axiom for the first time: what the server tells it,
and the few functions of app.js that decide what is shown."""

import json
import re
import shutil
import subprocess
import tomllib
import urllib.error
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
        tutorials = json.loads((ROOT / f"mods/axiom.help_system/locales/{path.stem}.json").read_text(encoding="utf-8"))
        assert not sorted(keys - set(texts) - set(tutorials)), path.name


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


def _node(code):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    return json.loads(subprocess.run([node, "-e", code], capture_output=True, text=True, check=True).stdout)


def _js(names, expr):
    """Run `expr` with these functions of app.js."""
    parts = [_function(n) for n in names]
    code = "const STATE = {}, tr = (k, v) => JSON.stringify(v || k);\n" + "\n".join(parts)
    return _node(code + f"\nconsole.log(JSON.stringify({expr}));")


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


@pytest.fixture
def play(web_server, tmp_path, monkeypatch):  # noqa: F811
    """A game open in the page, whose narrator sends the player to the mill when they take the road.
    One call, one turn: the answer of the server, or its error."""
    from axiom.compile import compile_universe
    from axiom.kernel import loader
    from axiom.savestore import create_save
    from axiom.session import Session
    from axiom.testing.golden_harness import ScriptedLLMBackend, ScriptedTurnResponse
    from mods.axiom.ui.web import server
    from tests.test_world_map import _world

    loader.bootstrap_all_mods()
    save = create_save(str(compile_universe(_world(tmp_path / "w"), tmp_path / "w.db", force=True)), "Hero", "Normal")
    llm = ScriptedLLMBackend([])
    monkeypatch.setattr(server, "ACTIVE_SESSION", Session(str(save["db_path"]), save["save_id"], llm=llm))

    def turn(body):
        moves = [{"entity_id": "player", "stat_key": "Location", "value": "mill"}] if "road" in body["player_input"] else []
        answer = ScriptedTurnResponse(["You walk."], {"state_changes": moves, "inventory_changes": [], "elapsed_minutes": 5})
        llm.responses[:] = [answer, answer]
        request = urllib.request.Request(web_server + "/api/session/turn/stream", json.dumps(body).encode(),
                                         {"Content-Type": "application/json"})
        with urllib.request.urlopen(request) as res:
            event, data = res.read().decode().strip().split("\n\n")[-1].split("\n", 1)
        data = json.loads(data.removeprefix("data: "))
        return data if event == "event: done" else data["error"]

    return turn


def test_a_change_is_corrected_from_the_page(web_server, play):  # noqa: F811
    """The page gets what the turn counted, and unticks one of them."""
    done = play({"player_input": "I take the road."})
    change = next(c for c in done["turn_changes"] if c["kind"] == "stat")
    assert change["counted"] and change["can_change"]
    after = _post(web_server + "/api/session/changes", {"id": change["id"], "counted": False})
    assert [c["counted"] for c in after["turn_changes"] if c["id"] == change["id"]] == [False]
    assert _get(web_server + "/api/session/map")["here"] == "inn"
    with pytest.raises(urllib.error.HTTPError) as refused:
        _post(web_server + "/api/session/changes", {"id": 999999, "counted": False})
    assert refused.value.code == 409 and json.loads(refused.value.read())["code"] == "unknown"


def test_the_map_and_a_journey_from_the_page(web_server, play):  # noqa: F811
    places = {p["id"]: p for p in _get(web_server + "/api/session/map")["places"]}
    assert places["inn"]["state"] == "here" and places["mill"]["minutes"] == 120 and "tower" not in places
    assert play({"player_input": "I go.", "travel_to": "inn"}) == "travel_already_here"
    play({"player_input": "I go to the mill.", "travel_to": "mill"})
    assert _get(web_server + "/api/session/map")["here"] == "mill"


def test_options_are_chosen_then_saved(web_server):  # noqa: F811
    from axiom.config import load_config

    url = web_server + "/api/options"
    table = _get(url)
    light = _post(url, {"action": "set_profile", "args": ["light"], "chosen": table["chosen"]})
    assert light["profile"] == "light" and _get(url)["profile"] == table["profile"]  # not saved yet
    option = next(o for o in light["options"] if o["type"] == "bool")
    changed = _post(url, {"action": "set_value", "args": [option["id"], not option["value"]], "chosen": light["chosen"]})
    assert changed["changed"]
    _post(url, {"action": "save", "chosen": changed["chosen"]})
    kept = _get(url)
    assert kept["profile"] == "light" and kept["changed"]
    assert load_config().mod_settings["axiom.options"]["profile"] == "light"
    with pytest.raises(urllib.error.HTTPError):
        _post(url, {"action": "set_profile", "args": ["nothing"], "chosen": {}})
    with pytest.raises(urllib.error.HTTPError):
        _post(url, {"action": "entries", "args": []})


def test_mods_are_listed_by_group(web_server):  # noqa: F811
    groups = {m["id"]: m["group"] for m in _get(web_server + "/api/mods/overview")["mods"]}
    assert groups["axiom.inventory"] == "game" and groups["axiom.turn"] == "technical"
    for group in set(groups.values()):
        assert f"mods_group_{group}" in JS


def _function(name: str) -> str:
    found = re.search(rf"^function {name}\(.*?^}}", JS, re.S | re.M)
    assert found, name
    return found.group(0)


def test_a_rule_is_told_as_a_sentence() -> None:
    rule = {
        "conditions": {"operator": "OR", "clauses": [
            {"stat": "Health", "comparator": "<=", "value": 0},
            {"operator": "AND", "clauses": [{"stat": "Air", "comparator": "==", "value": 0}, {"stat": "Cold", "comparator": ">", "value": 5}]},
        ]},
        "actions": [{"type": "trigger_event", "event": "Player_Death"}, {"type": "stat_change", "stat": "Luck", "delta": -2}],
    }
    signs = re.search(r"^const RULE_SIGNS = .*$", JS, re.M).group(0)
    code = "\n".join([signs, *map(_function, ("conditionText", "effectText", "ruleSentence"))])
    said = _node(f"const tr = k => k;\n{code}\nconsole.log(JSON.stringify(ruleSentence({json.dumps(rule)})))")
    assert said == "web_cr_if Health ≤ 0 or (Air = 0 and Cold > 5), web_cr_then rule_player_dies, Luck −2"


def test_the_back_button_closes_the_window_then_goes_home_without_leaving_the_page() -> None:
    """A small browser: a stack of entries, a window that may be open, a screen."""
    code = _function("setupBackButton") + """
    let modal = false, screen = 'hub', onpop, onchange;
    const STATE = {}, stack = [null]; let at = 0;
    const history = { get state() { return stack[at]; }, pushState(s) { stack.length = ++at; stack.push(s); }, back() { at--; setTimeout(onpop); } };
    const window = { addEventListener: (n, f) => { onpop = f; } };
    const MutationObserver = class { constructor(f) { onchange = f; } observe() {} };
    const document = {
      querySelector: q => (modal || (q.includes('screen-view') && screen !== 'hub')) ? {} : null,
      querySelectorAll: () => [{}], getElementById: () => ({ classList: { contains: () => false } }),
    };
    const leaveModal = async () => { modal = false; onchange(); }, goHome = async () => { screen = 'hub'; onchange(); };
    const wait = () => new Promise(r => setTimeout(r, 5));
    (async () => {
      const seen = [], note = () => seen.push([modal, screen, at]);
      setupBackButton();
      screen = 'game'; onchange(); modal = true; onchange(); note();
      history.back(); await wait(); note();
      history.back(); await wait(); note();
      modal = true; onchange(); modal = false; onchange(); await wait(); note();
      console.log(JSON.stringify(seen));
    })();"""
    assert _node(code) == [[True, "game", 1], [False, "game", 1], [False, "hub", 0], [False, "hub", 0]]
