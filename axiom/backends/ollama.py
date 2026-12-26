"""
llm_engine/ollama_client.py

LLM backend client for locally running Ollama instances.

This client targets the native /api/chat endpoint: the OpenAI-compatible one (/v1) gives no
way to choose how much text the model reads (num_ctx), and cuts what is too long without a
word. UniversalClient hands its requests over to this client when it finds an Ollama server.

Typical usage::

    from axiom.backends.ollama import OllamaClient

    llm = OllamaClient(base_url="http://localhost:11434", model_name="llama3.2")
    if llm.is_available():
        response = llm.complete(messages)
        print(response.narrative_text)
"""

import json
from typing import Any, Iterator

import httpx

from axiom.backends import failures, local
from axiom.backends.base import (
    default_max_tokens,
    LLMBackend,
    LLMMessage,
    LLMParseError,
    LLMResponse,
)
from axiom.logger import logger

_DEFAULT_BASE_URL: str = "http://localhost:11434"
_REQUEST_TIMEOUT: float = 600.0  # seconds

_NARRATIVE_STOPS: tuple[str, ...] = (
    "</s>", "<|im_end|>", "<|eot_id|>", "\nUser:", "\nPlayer:", "\n[User]", "\nAssistant:", "\n===",
)
# Room added for a model that thinks before it answers: its thoughts count in the limit.
_THINKING_RESERVE: int = 4096
_SEEN_THINKING: set[str] = set()
_LOW_MEMORY_WINDOW: int = 8192
_LOW_MEMORY: set[str] = set()


class OllamaClient(LLMBackend):
    """LLM backend targeting a locally running Ollama server.

    Args:
        model_name: Name of the Ollama model to use (e.g. "llama3.2").
        base_url:   Base URL of the Ollama HTTP API.
                    Defaults to "http://localhost:11434".
        window:     Tokens the model reads at once.
        own_window: True when the server already uses that window by itself: it is not
                    asked again, which would load the model a second time.
        headers:    Sent with each request (key of a server behind a proxy).
    """

    def __init__(
        self,
        model_name: str,
        base_url: str = _DEFAULT_BASE_URL,
        window: int = local.DEFAULT_WINDOW,
        own_window: bool = False,
        headers: dict[str, str] | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._model_name = model_name
        self._window = window
        self._own_window = own_window
        self._http: dict[str, Any] = {"headers": headers, "timeout": _REQUEST_TIMEOUT, "trust_env": False}

    # ------------------------------------------------------------------
    # LLMBackend interface
    # ------------------------------------------------------------------

    def is_available(self) -> bool:
        """True if the Ollama server answers. Never raises."""
        try:
            return httpx.get(f"{self._base_url}/api/tags", **{**self._http, "timeout": 5.0}).status_code == 200
        except Exception:
            return False

    def _payload(
        self,
        messages: list[LLMMessage],
        stream: bool,
        temperature: float,
        top_p: float,
        min_p: float | None,
        response_format: str | None,
        stop_sequences: list[str] | None,
        max_tokens: int | None,
    ) -> dict[str, Any]:
        budget = max_tokens or default_max_tokens(response_format)
        if self._model_name in _SEEN_THINKING:
            budget += _THINKING_RESERVE
        window, own = self._window, self._own_window
        if self._model_name in _LOW_MEMORY:
            window, own = min(window, _LOW_MEMORY_WINDOW), False
        messages, fits = local.fit(messages, window, budget)
        if not fits:
            raise failures.failure("ai_too_long" if window == self._window else "ai_local_memory", f"{local.count_tokens(messages)} > {window} tokens")
        # Stop words are for the story: they would cut a JSON answer.
        stops = list(dict.fromkeys([*(() if response_format == "json" else _NARRATIVE_STOPS), *(stop_sequences or [])]))
        options: dict[str, Any] = {
            "stop": stops,
            "temperature": temperature,
            "top_p": top_p,
            "num_predict": budget,
        }
        if not own:
            options["num_ctx"] = window
        if min_p:
            options["min_p"] = min_p
        payload: dict[str, Any] = {
            "model": self._model_name,
            "messages": messages,
            "stream": stream,
            # Thinking takes minutes on a home computer. Models that cannot stop do it anyway.
            "think": False,
            "options": options,
        }
        if response_format == "json":
            payload["format"] = "json"
        return payload

    def _error(self, status: int, body: str) -> Exception:
        try:
            body = str(json.loads(body).get("error") or body)
        except (ValueError, AttributeError):
            pass
        return failures.from_status(status, body, url=self._base_url, model=self._model_name, local=True, ollama=True)

    def _lacks_memory(self, status: int, body: str) -> bool:
        """True when it is worth asking again with a smaller window (needs less memory)."""
        if status < 500 or "memory" not in body.lower() or self._model_name in _LOW_MEMORY \
                or self._window <= _LOW_MEMORY_WINDOW:
            return False
        logger.warning("Ollama lacks memory for %d tokens: trying with %d.", self._window, _LOW_MEMORY_WINDOW)
        _LOW_MEMORY.add(self._model_name)
        return True

    def _thought_only(self, message: dict[str, Any], text: str) -> bool:
        """True when the whole limit went into thoughts, and more room was not given yet."""
        if not message.get("thinking"):
            return False
        known = self._model_name in _SEEN_THINKING
        _SEEN_THINKING.add(self._model_name)
        return not known and not text.strip()

    def complete(
        self,
        messages: list[LLMMessage],
        stream: bool = False,
        temperature: float = 0.7,
        top_p: float = 1.0,
        response_format: str | None = None,
        stop_sequences: list[str] | None = None,
        max_tokens: int | None = None,
        min_p: float | None = None,
        **kwargs: Any,
    ) -> LLMResponse:
        """Send messages to /api/chat and return the parsed answer (`stream` is ignored).

        Raises:
            LLMConnectionError: server off, too slow, or answering with an error.
            LLMParseError: On malformed response JSON.
        """
        while True:
            self._check_cancelled()
            payload = self._payload(
                messages, False, temperature, top_p, min_p, response_format, stop_sequences, max_tokens
            )
            try:
                response = httpx.post(f"{self._base_url}/api/chat", json=payload, **self._http)
            except httpx.HTTPError as exc:
                raise failures.from_exception(exc, url=self._base_url, local=True) from exc
            self._check_cancelled()
            if response.status_code >= 400:
                if self._lacks_memory(response.status_code, str(response.text)):
                    continue
                raise self._error(response.status_code, str(response.text))
            try:
                body = response.json()
            except Exception as exc:
                raise LLMParseError(f"Ollama response is not valid JSON: {exc}") from exc
            try:
                message = body["message"]
                raw_content = str(message["content"] or "")
            except (KeyError, TypeError) as exc:
                raise LLMParseError(f"Unexpected Ollama response structure: {exc}\nBody: {body}") from exc
            if self._thought_only(message, raw_content):
                continue
            break

        cut = body.get("done_reason") == "length" or not body.get("done", True)
        self.last_finish_reason = "length" if cut else "stop"
        narrative, tool_call = self.parse_tool_call(raw_content)
        return LLMResponse(narrative_text=narrative, tool_call=tool_call, finish_reason=self.last_finish_reason)

    def stream_tokens(
        self,
        messages: list[LLMMessage],
        temperature: float = 0.7,
        top_p: float = 1.0,
        response_format: str | None = None,
        stop_sequences: list[str] | None = None,
        max_tokens: int | None = None,
        min_p: float | None = None,
        **kwargs: Any,
    ) -> Iterator[str]:
        """Yield the tokens of /api/chat (one JSON object per line) as they arrive.

        Raises:
            LLMConnectionError: server off, too slow, or answering with an error.
        """
        while True:
            payload = self._payload(
                messages, True, temperature, top_p, min_p, response_format, stop_sequences, max_tokens
            )
            started = again = False
            try:
                with httpx.stream("POST", f"{self._base_url}/api/chat", json=payload, **self._http) as response:
                    if response.status_code >= 400:
                        response.read()
                        if self._lacks_memory(response.status_code, str(response.text)):
                            continue
                        raise self._error(response.status_code, str(response.text))
                    self.last_finish_reason = "length"  # unless its end is seen
                    thinking = False
                    for line in response.iter_lines():
                        self._check_cancelled()
                        try:
                            chunk = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if chunk.get("error"):
                            raise self._error(500, str(chunk["error"]))
                        message = chunk.get("message") or {}
                        if message.get("thinking") and not thinking:
                            thinking = True
                            self._notify(failures.text("ai_thinking"))
                        token = message.get("content") or ""
                        again = self._thought_only(message, token) or again
                        if token:
                            started = started or bool(token.strip())
                            yield token
                        if chunk.get("done", False):
                            if chunk.get("done_reason") != "length":
                                self.last_finish_reason = "stop"
                            break
            except httpx.HTTPError as exc:
                raise failures.from_exception(exc, url=self._base_url, local=True, started=started) from exc
            if not again or started:
                return
