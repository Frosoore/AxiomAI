"""
llm_engine/universal_client.py

Universal OpenAI-compatible API client for Axiom AI.
Supports any local/remote backend that implements the OpenAI /v1/chat/completions API
(e.g., LM Studio, KoboldCPP, Ollama, standard OpenAI, etc.).
"""

from __future__ import annotations

import json
from typing import Callable, Iterator

import httpx

from axiom.backends.base import default_max_tokens, LLMBackend, LLMConnectionError, LLMMessage, LLMResponse
from axiom.backends.transport import IPv4FirstTransport, system_proxy
from axiom.logger import logger

_DEFAULT_TIMEOUT: float = 600.0
# Per-address connect timeout: without it the scalar 600s also applied to the
# TCP connect phase, so a broken IPv6 route stalled for minutes (see
# axiom/backends/transport.py for the long story).
_CONNECT_TIMEOUT: float = 5.0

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


def _is_reasoning_model(model_name: str) -> bool:
    """Heuristic match on the model id (after the last '/')."""
    if model_name in _SEEN_REASONING:
        return True
    tail = model_name.lower().rsplit("/", 1)[-1]
    # OpenAI o-series ids start with the family name (o1-mini, o3, o4-mini…).
    if tail.startswith(("o1", "o3", "o4")):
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

    @staticmethod
    def _format_status_error(exc: httpx.HTTPStatusError) -> str:
        """Build an error message that includes the provider's response body.

        A bare "400 Bad Request" hides the actionable cause (unknown model,
        rejected parameter…) — cloud providers put it in the JSON body.
        """
        try:
            exc.response.read()  # streamed responses: body not read yet
        except Exception:
            pass
        try:
            body = " ".join(exc.response.text.split())[:300]
        except Exception:
            body = ""
        message = (
            f"LLM API error {exc.response.status_code} from "
            f"{exc.request.url}: {body or exc}"
        )
        if exc.response.status_code == 404 and "chat/completions" in str(exc.request.url):
            # Cloud providers answer 404 on generation when the model id is
            # unknown/retired (the server itself is fine).
            message += (
                " — a 404 here usually means the configured model does not "
                "exist on this provider. Check the Model field in Settings."
            )
        return message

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
            eff_temp = _DEFAULT_TEMPERATURE_WITHOUT_MIN_P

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
        payload["max_tokens"] += _REASONING_TOKEN_RESERVE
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
            self._check_cancelled()
            response = self._send_with_rotation(
                lambda: self._client.post("/chat/completions", json=payload)
            )
            self._check_cancelled()
            response.raise_for_status()
            data = response.json()

            choice = data["choices"][0]
            # Reasoning models (gpt-oss, o-series, deepseek-v4…) put their
            # chain-of-thought in `reasoning` / `reasoning_content` and the
            # answer in `content`. When the token budget is spent on reasoning,
            # `content` is null or absent — that is an empty generation, NOT a
            # malformed response, so tolerate it instead of raising KeyError
            # (TICKET-066). Prefer `content`; fall back to reasoning only when
            # content is empty and the body looks like JSON (structured calls).
            msg = choice.get("message", {}) or {}
            if self._spent_on_reasoning(msg, payload) and not str(msg.get("content") or "").strip():
                response = self._send_with_rotation(
                    lambda: self._client.post("/chat/completions", json=payload)
                )
                self._check_cancelled()
                response.raise_for_status()
                choice = response.json()["choices"][0]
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
        except httpx.HTTPStatusError as exc:
            raise LLMConnectionError(self._format_status_error(exc)) from exc
        except httpx.HTTPError as exc:
            raise LLMConnectionError(f"Universal API unreachable: {exc}") from exc
        except (KeyError, json.JSONDecodeError) as exc:
            raise LLMConnectionError(f"Unexpected response format: {exc}") from exc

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

        try:
            while True:
                with self._client.stream("POST", "/chat/completions", json=payload) as response:
                    # The status arrives before any token: rotating the key
                    # here can never drop already-yielded content.
                    if (response.status_code in _KEY_ROTATION_STATUSES
                            and self._rotate_key()):
                        continue
                    response.raise_for_status()
                    self.last_finish_reason = "stop"
                    finished = answered = ask_again = False
                    blank = ""  # held back: the answer may be only that
                    for line in response.iter_lines():
                        self._check_cancelled()
                        if not line:
                            continue
                        if line.startswith("data: "):
                            data_str = line[len("data: "):]
                            if data_str == "[DONE]":
                                finished = True
                                break
                            try:
                                chunk = json.loads(data_str)
                                if isinstance(chunk, dict) and chunk.get("error"):
                                    err = chunk["error"]
                                    raise LLMConnectionError(
                                        "LLM API error during the answer: "
                                        + str(err.get("message", err) if isinstance(err, dict) else err)
                                    )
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
                                if content and not answered:
                                    content = blank + content
                                    answered = bool(content.strip())
                                    blank = "" if answered else content
                                if content and answered:
                                    yield content
                            except (json.JSONDecodeError, KeyError, IndexError):
                                continue
                    if ask_again and not answered:
                        continue
                    if not finished:  # cut before its end: the last sentence is not whole
                        self.last_finish_reason = "length"
                    return
        except httpx.HTTPStatusError as exc:
            raise LLMConnectionError(self._format_status_error(exc)) from exc
        except httpx.HTTPError as exc:
            raise LLMConnectionError(f"Universal API streaming error: {exc}") from exc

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
