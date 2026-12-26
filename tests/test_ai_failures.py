"""An AI that fails or reads too little: the player is told what to do and loses nothing.

Local servers and online services are small fakes written from their documentation.
"""

from __future__ import annotations

import io
import json
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest

from axiom.backends import local
from axiom.backends.base import LLMConnectionError
from axiom.backends.universal import UniversalClient
from axiom.config import OPENAI_COMPAT_PROVIDERS, AppConfig, build_llm_from_config

ROOT = Path(__file__).resolve().parent.parent
HELLO = [{"role": "system", "content": "rules"}, {"role": "user", "content": "I look around."}]


# --- a local Ollama ----------------------------------------------------------

@pytest.fixture
def ollama():
    """An Ollama with one model and its usual window of 4096 tokens. `.asked`: the chat requests."""
    asked: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def reply(self, code, body):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            pages = {"/": b"Ollama is running", "/api/tags": {"models": [{"name": "llama3.2:latest"}]},
                     "/v1/models": {"data": [{"id": "llama3.2:latest"}]}}
            self.reply(200, pages[self.path]) if self.path in pages else self.reply(404, b"404")

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if body["model"].removesuffix(":latest") != "llama3.2":
                return self.reply(404, {"error": f"model '{body['model']}' not found"})
            if self.path == "/api/show":
                return self.reply(200, {"model_info": {"general.architecture": "llama", "llama.context_length": 131072}})
            asked.append({"path": self.path, **body})
            done = {"message": {"role": "assistant", "content": "The wind rises."}, "done": True, "done_reason": "stop"}
            self.reply(200, json.dumps(done).encode() + b"\n")

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    local.forget()
    server.asked, server.url = asked, f"http://127.0.0.1:{server.server_port}/v1"
    yield server
    server.shutdown()
    server.server_close()
    local.forget()


def test_ollama_is_asked_for_a_window_that_holds_a_turn(ollama):
    llm = UniversalClient(ollama.url, "", "llama3.2")
    assert "".join(llm.stream_tokens(HELLO)) == "The wind rises."
    assert ollama.asked[-1]["path"] == "/api/chat"
    assert ollama.asked[-1]["options"]["num_ctx"] == local.DEFAULT_WINDOW


def test_the_chosen_window_is_used(ollama):
    cfg = AppConfig(llm_backend="universal", universal_base_url=ollama.url, local_context_size=32768)
    build_llm_from_config(cfg).complete(HELLO)
    assert ollama.asked[-1]["options"]["num_ctx"] == 32768


def test_a_game_too_long_loses_its_oldest_exchanges_only(ollama):
    history = [{"role": r, "content": f"{r} {n} " + "word " * 400} for n in range(60) for r in ("user", "assistant")]
    UniversalClient(ollama.url, "", "llama3.2").complete([HELLO[0], *history, HELLO[1]])
    sent = [m["content"] for m in ollama.asked[-1]["messages"]]
    assert sent[0] == "rules" and sent[-1] == "I look around."
    assert history[-1]["content"] in sent and history[0]["content"] not in sent


def test_a_missing_helper_model_is_replaced_by_the_main_one(ollama):
    cfg = AppConfig(llm_backend="universal", universal_base_url=ollama.url)
    build_llm_from_config(cfg, model_override="llama3.1:8b").complete(HELLO)
    assert ollama.asked[-1]["model"].startswith("llama3.2")


def test_a_missing_model_is_named(ollama):
    llm = UniversalClient(ollama.url, "", "mistral")
    assert "mistral" in llm.problem()
    with pytest.raises(LLMConnectionError) as caught:
        llm.complete(HELLO)
    assert caught.value.reason == "ai_not_installed"
    assert UniversalClient(ollama.url, "", "llama3.2").problem() == ""


def test_a_local_server_that_is_off():
    local.forget()
    assert "http://127.0.0.1:9/v1" in UniversalClient("http://127.0.0.1:9/v1", "", "llama3.2").problem()


# --- online services ---------------------------------------------------------

def _online(handler, service="venice"):
    _url, key_field, _model, _stops = OPENAI_COMPAT_PROVIDERS[service]
    llm = build_llm_from_config(AppConfig(llm_backend=service, **{key_field: "key"}))
    llm._retry_waits = (0.0,)
    llm._client = httpx.Client(
        base_url=llm.base_url, headers=llm._get_headers(), transport=httpx.MockTransport(handler))
    return llm


def _ok(text="ok"):
    return httpx.Response(200, json={"choices": [{"message": {"content": text}, "finish_reason": "stop"}]})


def _error(message, code=None):
    return {"error": {"message": message, "code": code}}


@pytest.mark.parametrize("status, body, reason", [
    (401, _error("Incorrect API key provided"), "ai_bad_key"),
    (402, {"error": "Insufficient balance"}, "ai_no_credit"),
    (429, _error("You exceeded your current quota", "insufficient_quota"), "ai_no_credit"),
    (429, _error("Rate limit reached"), "ai_rate_limit"),
    (404, _error("The model does not exist", "model_not_found"), "ai_unknown_model"),
    (503, _error("Service unavailable"), "ai_service_down"),
])
def test_each_failure_of_a_service_has_its_message(status, body, reason):
    with pytest.raises(LLMConnectionError) as caught:
        _online(lambda _rq: httpx.Response(status, json=body)).complete(HELLO)
    assert caught.value.reason == reason


def test_a_busy_service_is_asked_again():
    answers = [httpx.Response(429, json=_error("Rate limit reached")), _ok()]
    assert _online(lambda _rq: answers.pop(0)).complete(HELLO).narrative_text == "ok"


def test_a_refused_setting_is_dropped():
    def handler(request):
        if "temperature" in json.loads(request.content):
            return httpx.Response(400, json=_error("Unsupported value: 'temperature' does not support 0.9"))
        return _ok()

    assert _online(handler).complete(HELLO, temperature=0.9).narrative_text == "ok"


def test_claude_and_openai_get_only_what_they_accept():
    sent: list[dict] = []

    def handler(request):
        sent.append(json.loads(request.content))
        return _ok("{}")

    opening = [HELLO[0], {"role": "assistant", "content": "Once upon a time."}, HELLO[1]]
    _online(handler, "claude").complete(opening, response_format="json")
    assert "response_format" not in sent[-1]
    assert next(m for m in sent[-1]["messages"] if m["role"] != "system")["role"] == "user"
    _online(handler, "openai").complete(opening, max_tokens=500)
    assert "max_completion_tokens" in sent[-1] and not {"max_tokens", "stop"} & set(sent[-1])


# --- the terminal ------------------------------------------------------------

class _Game:
    """A session whose AI fails the first time."""

    turn_id = 0
    _db_path = ""

    def __init__(self):
        self.played: list[str] = []

    def take_turn(self, text, **_kwargs):
        self.played.append(text)
        if len(self.played) == 1:
            raise LLMConnectionError("The AI is off.")
        self.turn_id += 1

    def replace_player_message(self, turn, text, **_kwargs):
        self.played.append(f"{turn}: {text}")


def test_retry_plays_the_action_again_then_replaces_its_turn():
    from axiom.cli.play import play_loop

    lines = iter(["/retry", "I look.", "/retry", "/retry", "/quit"])
    game, err = _Game(), io.StringIO()
    play_loop(game, read=lambda _prompt: next(lines), out=io.StringIO(), err=err)
    assert game.played == ["I look.", "I look.", "1: I look."]
    assert "The AI is off." in err.getvalue()


def test_setup_saves_only_an_ai_that_answers(ollama):
    from axiom.cli.setup_cmd import choose_ai
    from axiom.config import load_config, save_config

    save_config(AppConfig())
    answers = iter(["9999", "1", "http://127.0.0.1:9/v1", "", "n"])
    assert not choose_ai(ask=lambda _q: next(answers), say=lambda _t: None)
    assert load_config().universal_base_url == AppConfig().universal_base_url
    answers = iter(["1", ollama.url, ""])
    assert choose_ai(ask=lambda _q: next(answers), say=lambda _t: None)
    assert load_config().universal_base_url == ollama.url


# --- launching ---------------------------------------------------------------

def test_the_browser_needs_no_window_library(monkeypatch):
    from debug import startup_check

    def desktop_only():
        raise AssertionError("checked for the browser")

    for name in dir(startup_check):
        if name.startswith("check_") and name not in ("check_schema", "check_imports"):
            monkeypatch.setattr(startup_check, name, desktop_only)
    startup_check.run_checks(desktop=False)


def test_a_port_already_taken_is_explained(capsys, monkeypatch):
    import main_web

    class Web:
        def run(self, _port):
            raise OSError(98, "Address already in use")

    class Registry:
        def get_service(self, _name):
            return Web()

    monkeypatch.setattr("axiom.kernel.loader.get_kernel_registry", lambda _cfg: Registry())
    monkeypatch.setattr("axiom.kernel.loader.interface_unavailable_message", lambda _mod: None)
    assert main_web.run_server(8000) == 1
    assert "8010" in capsys.readouterr().err


@pytest.mark.skipif(sys.platform == "win32", reason="shell script")
def test_the_launch_script_is_valid():
    assert subprocess.run(["bash", "-n", str(ROOT / "run.sh")], check=False).returncode == 0
