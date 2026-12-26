"""
llm_engine/universal_client.py

Universal OpenAI-compatible API client for Axiom AI.
Supports any local/remote backend that implements the OpenAI /v1/chat/completions API
(e.g., LM Studio, KoboldCPP, Ollama, standard OpenAI, etc.).
"""

from __future__ import annotations

import json
import re
import time
from typing import Any, Callable, Iterator

import httpx

from axiom.backends import failures, local
from axiom.backends.base import (
    default_max_tokens, GenerationCancelled, LLMBackend, LLMConnectionError, LLMMessage, LLMResponse,
)
from axiom.backends.ollama import OllamaClient
from axiom.backends.transport import IPv4FirstTransport, system_proxy
from axiom.logger import logger

_DEFAULT_TIMEOUT: float = 600.0
# Per-address connect timeout: without it the scalar 600s also applied to the
# TCP connect phase, so a broken IPv6 route stalled for minutes (see
# axiom/backends/transport.py for the long story).
_CONNECT_TIMEOUT: float = 5.0
# Longest silence of an online service while it tells its answer: beyond, the connection is dead (the wifi was cut).
_ONLINE_TIMEOUT: float = 240.0

# Waits (seconds) before asking a busy service again; it may tell the time itself.
_RETRY_WAITS: tuple[float, ...] = (4.0, 10.0, 20.0)
_LONGEST_WAIT: float = 60.0
_BUSY_STATUSES: frozenset[int] = frozenset({429, 502, 503, 529})

# Settings a model may refuse, with a 400 that names them: they are then left out for it.
_OPTIONAL_PARAMS: tuple[str, ...] = (
    "temperature", "top_p", "stop", "response_format", "reasoning_effort", "min_p", "dry_multiplier",
    "dry_base", "dry_allowed_length", "dry_sequence_breakers", "trim_stop",
)
_REFUSED_PARAMS: dict[tuple[str, str], set[str]] = {}

# Statuses that mean "this key is dead or out of budget" — worth retrying the
# same request with the next key of the pool (TICKET-062: shared beta keys).
# 401 revoked, 402 payment required, 403 suspended, 412 suspended (Fireworks),
# 429 rate/quota exhausted.
_KEY_ROTATION_STATUSES: frozenset[int] = frozenset({401, 402, 403, 412, 429})

# Reasoning models (gpt-oss, OpenAI o-series, DeepSeek R/v4, QwQ, *-thinking)
# spend tokens on a hidden chain-of-thought (`reasoning_content`) BEFORE the
# answer lands in `content`. `max_tokens` caps the total, so a budget sized
# for plain models (150-600 in the arbitrator) gets eaten by the reasoning
# and `content` is never produced (TICKET-066). The cap is billed on actual
# usage, so flooring it higher is free when the model stops early — it only
# prevents that truncation. deepseek-v4-flash confirmed reasoning by live
# probe on Fireworks, 2026-06-12.
_REASONING_MODEL_HINTS: tuple[str, ...] = (
    "gpt-oss", "deepseek-r", "deepseek-v4", "qwq", "-thinking", "-reasoning",
    "claude-opus-5", "claude-sonnet-5", "claude-haiku-5", "claude-fable", "claude-mythos",
    "glm-5", "kimi-k3", "minimax-m", "qwen3",  # seen on Fireworks, 2026-12-24
)
_REASONING_TOKEN_FLOOR: int = 2048
# Online services have room: what the reasoning may use on top of the answer.
_REASONING_TOKEN_RESERVE: int = 4096
# Models seen reasoning by their own answers, whatever their name says.
_SEEN_REASONING: set[str] = set()

# The default temperature is high because min_p cuts the unlikely words. Online services do
# not get min_p: without it some models (Mistral) end up writing gibberish.
_DEFAULT_TEMPERATURE: float = 1.12
_DEFAULT_TEMPERATURE_WITHOUT_MIN_P: float = 0.9
_DEFAULT_TEMPERATURE_MISTRAL: float = 0.6  # still some gibberish at 0.9 in French; made to be used low


def _is_reasoning_model(model_name: str) -> bool:
    """Heuristic match on the model id (after the last '/')."""
    if model_name in _SEEN_REASONING:
        return True
    tail = model_name.lower().rsplit("/", 1)[-1]
    # OpenAI o-series ids start with the family name (o1-mini, o3, o4-mini…).
    if tail.startswith(("o1", "o3", "o4")) or re.match(r"gpt-([5-9]|\d\d)", tail):
        return True
    return any(hint in tail for hint in _REASONING_MODEL_HINTS)


class UniversalClient(LLMBackend):
    """OpenAI-compatible LLM client using httpx.

    Args:
        base_url:   The base URL (e.g., http://localhost:1234/v1).
        api_key:    Optional API key for authorization.
        model_name: The model identifier to request.
        extra_headers: Optional headers merged into every request. Lets a
                    provider use a non-Bearer auth scheme (e.g. Anthropic's
                    x-api-key + anthropic-version) — pass api_key="" then.
        max_stop_sequences: Optional cap on the number of stop sequences sent
                    (OpenAI rejects more than 4; most providers have no limit).
        fallback_api_keys: Optional pool of spare Bearer keys. When a request
                    fails with an auth/quota status (401/402/403/412/429), the
                    client switches to the next key — stickily — and retries,
                    until the pool is exhausted. Only meaningful with Bearer auth (`api_key`).
        service:    "openai" or "claude": services that refuse some of the usual settings.
        spare_model: Local servers only: model used when `model_name` is not installed.
        context_size: Ollama only: tokens the model reads at once (0 = automatic).
    """

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model_name: str,
        extra_headers: dict[str, str] | None = None,
        max_stop_sequences: int | None = None,
        fallback_api_keys: list[str] | None = None,
        min_p: float | None = None,
        temperature: float | None = None,
        top_p: float | None = None,
        dry_multiplier: float | None = None,
        dry_base: float | None = None,
        dry_allowed_length: int | None = None,
        dry_sequence_breakers: list[str] | None = None,
        trim_stop: bool | None = None,
        allow_local_samplers: bool = True,
        service: str = "",
        spare_model: str = "",
        context_size: int = 0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model_name = model_name
        self.extra_headers = dict(extra_headers) if extra_headers else {}
        self.max_stop_sequences = max_stop_sequences
        self.allow_local_samplers = bool(allow_local_samplers)
        self.min_p = min_p
        self.temperature = temperature
        self.top_p = top_p
        self.dry_multiplier = dry_multiplier
        self.dry_base = dry_base if dry_base is not None else 1.75
        self.dry_allowed_length = dry_allowed_length if dry_allowed_length is not None else 2
        self.dry_sequence_breakers = list(dry_sequence_breakers) if dry_sequence_breakers is not None else ["\n", ":", '"', "*"]
        self.trim_stop = trim_stop
        # Ordered, deduplicated key pool; index 0 is the active key.
        primary_key = api_key or self.extra_headers.get("x-api-key", "")
        pool = [primary_key] + [k for k in (fallback_api_keys or []) if k]
        self._api_keys = list(dict.fromkeys(k for k in pool if k)) or [primary_key]
        self._key_index = 0
        self._service = service
        self._spare_model = spare_model
        self._context_size = context_size
        self._local = local.looks_local(self.base_url)
        self._retry_waits = _RETRY_WAITS
        self._client = httpx.Client(
            base_url=self.base_url,
            headers=self._get_headers(),
            timeout=httpx.Timeout(_DEFAULT_TIMEOUT, connect=_CONNECT_TIMEOUT),
            # httpx ignores the proxy of the system as soon as it is given a transport.
            transport=None if system_proxy(self.base_url) else IPv4FirstTransport(),
        )

    def _rotate_key(self) -> bool:
        """Switch to the next key of the pool (sticky). False when exhausted."""
        if self._key_index + 1 >= len(self._api_keys):
            return False
        self._key_index += 1
        next_key = self._api_keys[self._key_index]
        if "x-api-key" in self.extra_headers:
            self.extra_headers["x-api-key"] = next_key
            self._client.headers["x-api-key"] = next_key
        else:
            self.api_key = next_key
            self._client.headers["Authorization"] = f"Bearer {self.api_key}"
        logger.warning(
            "LLM API key rejected/exhausted — switching to spare key %d/%d.",
            self._key_index + 1, len(self._api_keys),
        )
        return True

    def _send_with_rotation(self, send: "Callable[[], httpx.Response]") -> httpx.Response:
        """Run `send()`, retrying on the next key after an auth/quota status."""
        while True:
            response = send()
            if response.status_code in _KEY_ROTATION_STATUSES and self._rotate_key():
                continue
            return response

    def _get_headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        headers.update(self.extra_headers)
        return headers

    def _status_failure(self, response: httpx.Response) -> LLMConnectionError:
        """The failure told by an answer with an error status."""
        body = self._error_body(response)
        return failures.from_status(
            response.status_code, body, url=self.base_url, model=self.model_name, local=self._local
        )

    def _error_body(self, response: httpx.Response) -> str:
        """Message of the service (its JSON when it cannot be read), without the key."""
        try:
            response.read()  # streamed responses: body not read yet
            body = response.text
        except Exception:
            return ""
        for key in self._api_keys:
            if key:
                body = body.replace(key, "***")
        return self._error_message(body)

    @staticmethod
    def _error_message(body: Any) -> str:
        """The sentence inside the usual {"error": {"message": ..., "code": ...}}."""
        data = body
        if isinstance(body, str):
            try:
                data = json.loads(body)
            except ValueError:
                return body
        if isinstance(data, list) and data:
            data = data[0]
        error = data.get("error", data) if isinstance(data, dict) else data
        if isinstance(error, dict):
            parts = [str(error[k]) for k in ("message", "code", "type", "param") if error.get(k)]
            return " - ".join(parts) or json.dumps(error)
        return str(error)

    def _failure_in_answer(self, error: Any) -> LLMConnectionError:
        """An error sent with a status of success (OpenRouter, LM Studio, during a stream)."""
        code = error.get("code") if isinstance(error, dict) else None
        status = code if isinstance(code, int) and 400 <= code < 600 else 500
        return failures.from_status(
            status, self._error_message({"error": error}), url=self.base_url, model=self.model_name, local=self._local
        )

    def _wait(self, seconds: float) -> None:
        """Wait before asking again, with a countdown; the player can cancel."""
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            self._notify(failures.text("ai_retry_in", seconds=max(1, round(left))))
            if self.cancel_event is not None:
                if self.cancel_event.wait(min(left, 5.0)):
                    raise GenerationCancelled("Generation cancelled by user.")
            else:
                time.sleep(min(left, 5.0))

    def _ask_again(self, response: httpx.Response, payload: dict, tries: int) -> bool:
        """After an error status: True when the request deserves another try, changed or later."""
        status = response.status_code
        if status in _KEY_ROTATION_STATUSES and self._rotate_key():
            return True
        body = self._error_body(response)
        if failures.is_too_long(status, body):
            # The server knows its window better than us: leave out more of the past.
            messages, _ = local.fit(payload["messages"], int(local.count_tokens(payload["messages"]) * 0.75), 0)
            if self._local:
                local.forget()
            if len(messages) == len(payload["messages"]):
                return False
            payload["messages"] = messages
            return True
        if status in (400, 422):
            return self._leave_out_refused(payload, body)
        if status == 404 and self.model_name in failures.REPLACED_MODELS:
            logger.warning("Model '%s' is gone: using '%s'.", self.model_name, failures.REPLACED_MODELS[self.model_name])
            self.model_name = payload["model"] = failures.REPLACED_MODELS[self.model_name]
            return True
        if status in _BUSY_STATUSES and tries < len(self._retry_waits) and not failures.is_no_credit(body):
            try:
                told = float(response.headers.get("retry-after", ""))
            except ValueError:
                told = 0.0
            if told > _LONGEST_WAIT:
                return False
            self._wait(told + 0.5 if told > 0 else self._retry_waits[tries])
            return True
        return False

    def _leave_out_refused(self, payload: dict, body: str) -> bool:
        refused = _REFUSED_PARAMS.setdefault((self.base_url, self.model_name), set())
        if "max_completion_tokens" in body and "max_tokens" in payload:
            refused.add("max_tokens")
            payload["max_completion_tokens"] = payload.pop("max_tokens")
            return True
        named = [p for p in _OPTIONAL_PARAMS if p in payload and re.search(rf"(?<![A-Za-z_]){p}(?![A-Za-z_])", body)]
        if not named:
            return False
        logger.info("%s refuses %s: left out from now on.", self.model_name, ", ".join(named))
        refused.update(named)
        for name in named:
            del payload[name]
        return True

    def _post(self, payload: dict) -> httpx.Response:
        """A whole answer, asked again as long as `_ask_again` says so."""
        tries = 0
        while True:
            self._check_cancelled()
            response = self._client.post("/chat/completions", json=payload)
            self._check_cancelled()
            if response.status_code < 400:
                return response
            if not self._ask_again(response, payload, tries):
                raise self._status_failure(response)
            tries += 1

    def _prepare(self, payload: dict) -> OllamaClient | None:
        """Fit the request to what the local server can read. Returns the client to use
        instead when the server is Ollama."""
        info = local.inspect(self.base_url, self.model_name, self._get_headers(), self._context_size)
        if self._spare_model and info.models and not local.is_installed(self.model_name, info.models):
            logger.info("Model '%s' is not installed: using '%s'.", self.model_name, self._spare_model)
            self.model_name = payload["model"] = self._spare_model
            self._spare_model = ""
            return self._prepare(payload)
        if info.ollama_url:
            client = OllamaClient(
                self.model_name, info.ollama_url, window=info.window, own_window=info.own_window,
                headers=self._get_headers(),
            )
            client.on_status, client.cancel_event = self.on_status, self.cancel_event
            return client
        payload["messages"], fits = local.fit(payload["messages"], info.window, payload.get("max_tokens") or 0)
        if not fits:
            raise failures.failure("ai_too_long", f"{local.count_tokens(payload['messages'])} > {info.window} tokens")
        return None

    @staticmethod
    def _ollama_options(payload: dict, response_format: str | None) -> dict[str, Any]:
        return {
            "temperature": payload["temperature"], "top_p": payload["top_p"], "min_p": payload.get("min_p"),
            "stop_sequences": payload.get("stop"), "max_tokens": payload["max_tokens"],
            "response_format": response_format,
        }

    def _get_payload(
        self,
        messages: list[LLMMessage],
        stream: bool = False,
        temperature: float | None = None,
        top_p: float | None = None,
        response_format: str | None = None,
        stop_sequences: list[str] | None = None,
        max_tokens: int | None = None,
        min_p: float | None = None,
        dry_multiplier: float | None = None,
        dry_base: float | None = None,
        dry_allowed_length: int | None = None,
        dry_sequence_breakers: list[str] | None = None,
        trim_stop: bool | None = None,
    ) -> dict:
        budget = max_tokens or default_max_tokens(response_format)
        if _is_reasoning_model(self.model_name):
            # JSON / structured calls need room for CoT *and* the answer; the
            # plain narrative floor (2048) is often fully spent on `reasoning`,
            # leaving `content` empty or truncated mid-JSON (living memory).
            floor = _REASONING_TOKEN_FLOOR
            if response_format == "json":
                floor = max(floor, 4096)
            if not self.allow_local_samplers or self.model_name in _SEEN_REASONING:
                floor = max(floor, budget + _REASONING_TOKEN_RESERVE)
            budget = max(budget, floor)
        eff_temp = temperature
        if eff_temp is None:
            eff_temp = getattr(self, "temperature", None)
        if eff_temp is None:
            eff_temp = _DEFAULT_TEMPERATURE
        if eff_temp == _DEFAULT_TEMPERATURE and not self.allow_local_samplers:
            mistral = "mistral" in self.model_name.lower() or "ministral" in self.model_name.lower()
            eff_temp = _DEFAULT_TEMPERATURE_MISTRAL if mistral else _DEFAULT_TEMPERATURE_WITHOUT_MIN_P

        eff_top_p = top_p
        if getattr(self, "top_p", None) is not None and top_p is None:
            eff_top_p = self.top_p
        elif eff_top_p is None:
            eff_top_p = 1.0

        payload = {
            "model": self.model_name,
            "messages": messages,
            "stream": stream,
            "temperature": eff_temp,
            "top_p": eff_top_p,
            "max_tokens": budget,
        }
        if getattr(self, "allow_local_samplers", True):
            effective_min_p = min_p if min_p is not None else getattr(self, "min_p", None)
            if effective_min_p is not None and effective_min_p > 0:
                payload["min_p"] = effective_min_p

            effective_dry = dry_multiplier if dry_multiplier is not None else getattr(self, "dry_multiplier", None)
            if effective_dry is not None and effective_dry > 0:
                payload["dry_multiplier"] = effective_dry
                eff_dry_base = dry_base if dry_base is not None else getattr(self, "dry_base", None)
                payload["dry_base"] = eff_dry_base if eff_dry_base is not None else 1.75
                eff_dry_len = dry_allowed_length if dry_allowed_length is not None else getattr(self, "dry_allowed_length", None)
                payload["dry_allowed_length"] = eff_dry_len if eff_dry_len is not None else 2
                eff_dry_seq = dry_sequence_breakers if dry_sequence_breakers is not None else getattr(self, "dry_sequence_breakers", None)
                payload["dry_sequence_breakers"] = eff_dry_seq if eff_dry_seq is not None else ["\n", ":", '"', "*"]

            effective_trim_stop = trim_stop if trim_stop is not None else getattr(self, "trim_stop", None)
            if effective_trim_stop is not None:
                payload["trim_stop"] = effective_trim_stop

        if "gpt-oss" in self.model_name.lower():
            # Shorter chain-of-thought = lower latency for the same answers.
            # Fireworks accepts the parameter (probed live 2026-06-12).
            payload["reasoning_effort"] = "low"

        # Stop sequences are for narrative play. They break structured JSON
        # extraction (empty or truncated `content` on several cloud models).
        if response_format != "json":
            stops = ["<|eot_id|>", "</s>", "<|im_end|>", "\n===", "\n###", "\nUser:", "\nPlayer:", "\n[User]"]
            if stop_sequences:
                stops.extend(stop_sequences)
            stops = list(dict.fromkeys(stops))
            if self.max_stop_sequences is not None:
                stops = stops[: self.max_stop_sequences]
            payload["stop"] = stops
        elif stop_sequences:
            # Explicit caller stops only (no narrative defaults).
            stops = list(dict.fromkeys(stop_sequences))
            if self.max_stop_sequences is not None:
                stops = stops[: self.max_stop_sequences]
            if stops:
                payload["stop"] = stops

        if response_format == "json":
            payload["response_format"] = {"type": "json_object"}

        reasons = _is_reasoning_model(self.model_name)
        if self._service == "openai":
            payload["max_completion_tokens"] = payload.pop("max_tokens")
            if reasons:  # they refuse these settings, and thinking less is enough for a story
                for name in ("temperature", "top_p", "stop"):
                    payload.pop(name, None)
                payload["reasoning_effort"] = "low"
        elif self._service == "claude":
            for name in ("temperature", "top_p", "response_format"):  # refused by current models
                payload.pop(name, None)
            first = next((i for i, m in enumerate(messages) if m["role"] != "system"), None)
            if first is not None and messages[first]["role"] == "assistant":  # the opening of the story
                payload["messages"] = [*messages[:first], {"role": "user", "content": "(The story begins.)"}, *messages[first:]]
        for name in _REFUSED_PARAMS.get((self.base_url, self.model_name), ()):
            if name == "max_tokens" and name in payload:
                payload["max_completion_tokens"] = payload.pop(name)
            else:
                payload.pop(name, None)
        return payload

    def _spent_on_reasoning(self, message: dict, payload: dict) -> bool:
        """Note that the model reasons; True when it is worth asking again with more room:
        nothing was answered, and the limit had not foreseen it."""
        if not (message.get("reasoning_content") or message.get("reasoning")):
            return False
        known = _is_reasoning_model(self.model_name)
        _SEEN_REASONING.add(self.model_name)
        if known:
            return False
        payload["max_tokens" if "max_tokens" in payload else "max_completion_tokens"] += _REASONING_TOKEN_RESERVE
        return True

    def complete(
        self,
        messages: list[LLMMessage],
        stream: bool = False,
        temperature: float | None = None,
        top_p: float | None = None,
        response_format: str | None = None,
        stop_sequences: list[str] | None = None,
        max_tokens: int | None = None,
        min_p: float | None = None,
        **kwargs: Any,
    ) -> LLMResponse:
        """Send a list of messages and return a fully assembled LLMResponse."""
        payload = self._get_payload(
            messages,
            stream=False,
            temperature=temperature,
            top_p=top_p,
            response_format=response_format,
            stop_sequences=stop_sequences,
            max_tokens=max_tokens,
            min_p=min_p,
            dry_multiplier=kwargs.get("dry_multiplier"),
            dry_base=kwargs.get("dry_base"),
            dry_allowed_length=kwargs.get("dry_allowed_length"),
            dry_sequence_breakers=kwargs.get("dry_sequence_breakers"),
            trim_stop=kwargs.get("trim_stop"),
        )

        try:
            ollama = self._prepare(payload)
            if ollama is not None:
                try:
                    return ollama.complete(payload["messages"], **self._ollama_options(payload, response_format))
                finally:
                    self.last_finish_reason = ollama.last_finish_reason
            choice = self._first_choice(self._post(payload))
            # Reasoning models (gpt-oss, o-series, deepseek-v4…) put their
            # chain-of-thought in `reasoning` / `reasoning_content` and the
            # answer in `content`. When the token budget is spent on reasoning,
            # `content` is null or absent — that is an empty generation, NOT a
            # malformed response, so tolerate it instead of raising KeyError
            # (TICKET-066). Prefer `content`; fall back to reasoning only when
            # content is empty and the body looks like JSON (structured calls).
            msg = choice.get("message", {}) or {}
            if self._spent_on_reasoning(msg, payload) and not str(msg.get("content") or "").strip():
                choice = self._first_choice(self._post(payload))
                msg = choice.get("message", {}) or {}
            raw_text = msg.get("content") or ""
            if not str(raw_text).strip():
                for key in ("reasoning_content", "reasoning"):
                    alt = msg.get(key) or ""
                    if isinstance(alt, str) and alt.strip() and (
                        "{" in alt or "[" in alt
                    ):
                        # Last-ditch: some providers put the JSON answer only
                        # inside the reasoning blob when content was truncated.
                        raw_text = alt
                        break
            reason = choice.get("finish_reason", "stop")
            if reason in ("length", "max_tokens"):
                reason = "length"
            self.last_finish_reason = reason

            narrative, tool_call = self.parse_tool_call(raw_text)
            return LLMResponse(
                narrative_text=narrative,
                tool_call=tool_call,
                finish_reason=reason,
            )
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            raise failures.from_exception(exc, url=self.base_url, local=self._local) from exc

    def _not_an_ai(self, answer: str) -> LLMConnectionError:
        """A web page: wrong address, or the login page of a wifi in front of a known service."""
        return failures.failure("ai_no_network" if self._service else "ai_wrong_address", answer[:80], url=self.base_url)

    def _stray_failure(self, answer: str) -> LLMConnectionError:
        try:
            error = json.loads(answer).get("error")
        except (ValueError, AttributeError):
            return self._not_an_ai(answer)
        return self._failure_in_answer(error) if error else failures.failure("ai_empty", answer)

    def _first_choice(self, response: httpx.Response) -> dict:
        """The answer inside a response with a status of success."""
        try:
            data = response.json()
        except ValueError:  # a web page: not the address of an AI
            raise self._not_an_ai(response.text) from None
        if isinstance(data, dict) and data.get("error"):
            raise self._failure_in_answer(data["error"])
        choices = data.get("choices") if isinstance(data, dict) else None
        if not choices or not isinstance(choices[0], dict):
            raise failures.failure("ai_empty", str(data))
        return choices[0]

    def stream_tokens(
        self,
        messages: list[LLMMessage],
        temperature: float | None = None,
        top_p: float | None = None,
        response_format: str | None = None,
        stop_sequences: list[str] | None = None,
        max_tokens: int | None = None,
        min_p: float | None = None,
        **kwargs: Any,
    ) -> Iterator[str]:
        """Yield individual tokens as they arrive via SSE."""
        payload = self._get_payload(
            messages,
            stream=True,
            temperature=temperature,
            top_p=top_p,
            response_format=response_format,
            stop_sequences=stop_sequences,
            max_tokens=max_tokens,
            min_p=min_p,
            dry_multiplier=kwargs.get("dry_multiplier"),
            dry_base=kwargs.get("dry_base"),
            dry_allowed_length=kwargs.get("dry_allowed_length"),
            dry_sequence_breakers=kwargs.get("dry_sequence_breakers"),
            trim_stop=kwargs.get("trim_stop"),
        )

        started = False
        try:
            ollama = self._prepare(payload)
            if ollama is not None:
                try:
                    yield from ollama.stream_tokens(payload["messages"], **self._ollama_options(payload, response_format))
                finally:
                    self.last_finish_reason = ollama.last_finish_reason
                return
            patience = httpx.Timeout(
                _DEFAULT_TIMEOUT if self._local else _ONLINE_TIMEOUT, connect=_CONNECT_TIMEOUT
            )
            tries = 0
            thinking = False
            while True:
                self._check_cancelled()
                with self._client.stream("POST", "/chat/completions", json=payload, timeout=patience) as response:
                    # The status arrives before any token: asking again
                    # here can never drop already-yielded content.
                    if response.status_code >= 400:
                        if not self._ask_again(response, payload, tries):
                            raise self._status_failure(response)
                        tries += 1
                        continue
                    self.last_finish_reason = "stop"
                    finished = answered = ask_again = False
                    blank = ""  # held back: the answer may be only that
                    stray = ""  # lines that are no part of an answer: a web page, an error alone
                    for line in response.iter_lines():
                        self._check_cancelled()
                        if not line:
                            continue
                        if not line.startswith("data:"):
                            stray += line if len(stray) < 2000 else ""
                        else:
                            data_str = line[len("data:"):].strip()
                            if data_str == "[DONE]":
                                finished = True
                                break
                            try:
                                chunk = json.loads(data_str)
                                if isinstance(chunk, dict) and chunk.get("error"):
                                    raise self._failure_in_answer(chunk["error"])
                                choice = chunk["choices"][0]
                                if "finish_reason" in choice and choice["finish_reason"]:
                                    reason = choice["finish_reason"]
                                    finished = True
                                    if reason in ("length", "max_tokens"):
                                        self.last_finish_reason = "length"
                                    else:
                                        self.last_finish_reason = reason
                                delta = choice.get("delta") or {}
                                content = delta.get("content", "")
                                ask_again = self._spent_on_reasoning(delta, payload) or ask_again
                                if not thinking and (delta.get("reasoning_content") or delta.get("reasoning")):
                                    thinking = True
                                    self._notify(failures.text("ai_thinking"))
                                if content and not answered:
                                    content = blank + content
                                    answered = bool(content.strip())
                                    blank = "" if answered else content
                                if content and answered:
                                    started = True
                                    yield content
                            except (json.JSONDecodeError, KeyError, IndexError):
                                continue
                    if ask_again and not answered:
                        continue
                    if not finished and not answered and stray.lstrip().startswith(("{", "<")):
                        raise self._stray_failure(stray)
                    if not finished:  # cut before its end: the last sentence is not whole
                        self.last_finish_reason = "length"
                    return
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            raise failures.from_exception(exc, url=self.base_url, local=self._local, started=started) from exc

    def problem(self) -> str:
        """See LLMBackend. A local server is only asked for its models: loading one is slow."""
        waits, self._retry_waits = self._retry_waits, ()
        try:
            if not self._local:
                self.complete([{"role": "user", "content": "ping"}], max_tokens=16)
                return ""
            response = self._client.get("/models", timeout=10.0)
            local.forget()
            info = local.inspect(self.base_url, self.model_name, self._get_headers(), self._context_size)
            if response.status_code >= 400 and not info.ollama_url:
                return str(self._status_failure(response))
            # A server with a single model uses it whatever the name.
            if info.models and not local.is_installed(self.model_name, info.models) \
                    and (info.ollama_url or len(info.models) > 1):
                key = "ai_not_installed" if info.ollama_url else "ai_unknown_model"
                return str(failures.failure(key, ", ".join(info.models[:8]), model=self.model_name))
            if info.ollama_url and not info.models:
                return str(failures.failure("ai_not_installed", model=self.model_name))
            if not info.ollama_url:
                try:
                    response.json()
                except ValueError:
                    return str(failures.failure("ai_wrong_address", url=self.base_url))
            return ""
        except LLMConnectionError as exc:
            return "" if getattr(exc, "reason", "") == "ai_empty" else str(exc)
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            return str(failures.from_exception(exc, url=self.base_url, local=self._local))
        finally:
            self._retry_waits = waits

    def is_available(self) -> bool:
        """Check if the backend is reachable."""
        try:
            response = self._send_with_rotation(
                lambda: self._client.get("/models", timeout=5.0)
            )
            return response.status_code == 200
        except Exception:
            return False

    def list_models(self) -> list[str]:
        """Return the model ids exposed by the server's /models endpoint.

        Empty list on any error — callers use this as a best-effort check
        (e.g. the settings dialog verifying the configured model exists).
        """
        try:
            response = self._send_with_rotation(
                lambda: self._client.get("/models", timeout=10.0)
            )
            response.raise_for_status()
            data = response.json().get("data", [])
            return [m["id"] for m in data if isinstance(m, dict) and "id" in m]
        except Exception:
            return []
