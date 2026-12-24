"""
llm_engine/base.py

Abstract base class and shared data types for all Axiom AI LLM backends.

Both the Arbitrator (narrative agent) and the Chronicler (world simulation
agent) are decoupled from any concrete LLM provider through this interface.
Swapping between a local Ollama model and a remote Gemini model requires only
changing which concrete subclass is instantiated.

Tool Call Protocol: the LLM is instructed to wrap any structured
state-change JSON inside a fenced block delimited by ``~~~json`` / ``~~~``
markers.  This delimiter was chosen deliberately to avoid ambiguity with
standard markdown triple-backtick code fences that may appear legitimately
in narrative prose.

Example LLM output::

    The dragon breathes fire.  The knight loses his shield.

    ~~~json
    {
        "state_changes": [
            {"entity_id": "knight", "stat_key": "Shield", "delta": -1}
        ],
        "narrative_events": ["dragon_attack"]
    }
    ~~~
"""

import json
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Iterator, TypedDict, NotRequired

from axiom.errors import StepCancelled


# ---------------------------------------------------------------------------
# Shared types
# ---------------------------------------------------------------------------

class LLMMessage(TypedDict):
    """A single message in an LLM conversation.

    Attributes:
        role:    'system', 'user', or 'assistant'.
        content: The text payload.
        name:    Optional identifier for the speaker (e.g. entity_id).
    """
    role: str
    content: str
    name: NotRequired[str]


# End of a sentence, with what may close it: quotes, brackets, *action* or _emphasis_ marks.
_SENTENCE_END = re.compile(r"[.!?…。！？]+[\"'”’»›」』）\]\)*_\s]*")


def ends_with_sentence(text: str) -> bool:
    text = text.strip()
    return any(m.end() == len(text) for m in _SENTENCE_END.finditer(text))


@dataclass
class LLMResponse:
    """Parsed response from any LLM backend.

    Attributes:
        narrative_text: The prose portion of the response, with the
                        ~~~json … ~~~ block stripped out.
        tool_call:      The parsed JSON object or list from the fenced block, 
                        or None if the LLM produced no tool call.
        finish_reason:  One of "stop", "length", or "error".
    """
    narrative_text: str = ""
    tool_call: dict | list | None = None
    finish_reason: str = "stop"

    def __init__(
        self,
        narrative_text: str = "",
        tool_call: dict | list | None = None,
        finish_reason: str = "stop",
        *,
        content: str | None = None,
    ) -> None:
        self.narrative_text = content if content is not None else narrative_text
        self.tool_call = tool_call
        self.finish_reason = finish_reason

    @property
    def content(self) -> str:
        return self.narrative_text

    @content.setter
    def content(self, val: str) -> None:
        self.narrative_text = val

    @staticmethod
    def _trim_incomplete_sentence(text: str) -> str:
        text = text.strip()
        if not text:
            return text

        # Check if the text already ends with a sentence terminator (complete sentence)
        # We allow trailing quotes, parentheses, brackets, or whitespace after the terminator.
        if ends_with_sentence(text):
            return text

        matches = list(_SENTENCE_END.finditer(text))
        if not matches:
            return text
        last_match = matches[-1]
        end_pos = last_match.end()
        if end_pos < len(text):
            return text[:end_pos].strip()
        return text


# ---------------------------------------------------------------------------
# Custom exceptions
# ---------------------------------------------------------------------------

class LLMConnectionError(Exception):
    """Raised when the LLM backend is unreachable.

    This covers connection refused, DNS failures, timeouts, and HTTP 5xx
    responses that indicate the server is down.
    """


class LLMParseError(Exception):
    """Raised when the LLM response cannot be parsed into the expected structure.

    This covers malformed JSON inside the ~~~json block, missing required
    fields, or an entirely unexpected response format.
    """


class GenerationCancelled(StepCancelled):
    """Voluntary cancellation of a generation (TICKET-033).

    Raised when `LLMBackend.cancel_event` is set during a wait (429 retry,
    pacing) or at a cooperative boundary (between Populate chunks/targets).
    This is NOT an error: callers translate it into a "cancelled" signal,
    never into an error popup.
    """


# ---------------------------------------------------------------------------
# Regex patterns for the tool-call fence
# ---------------------------------------------------------------------------

_FENCE_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"~~~json\s*(.*?)\s*~~~", re.DOTALL),
    re.compile(r"```json\s*(.*?)\s*```", re.DOTALL),
    re.compile(r"~~~\s*(.*?)\s*~~~", re.DOTALL),
    re.compile(r"```\s*(.*?)\s*```", re.DOTALL),
]

# Fallback: find anything that looks like a JSON object at the end of the string
_JSON_OBJECT_PATTERN: re.Pattern[str] = re.compile(r"(\{.*\})", re.DOTALL)


def default_max_tokens(response_format: str | None) -> int:
    """Length allowed when the caller gives none. An answer in JSON (a whole list of
    characters, places...) is useless when it is cut; only what is written is billed."""
    return 8000 if response_format == "json" else 1024


# ---------------------------------------------------------------------------
# Abstract base class
# ---------------------------------------------------------------------------

class LLMBackend(ABC):
    """Abstract interface for all Axiom AI LLM provider clients.

    Concrete subclasses must implement complete(), stream_tokens(), and
    is_available(). The parse_tool_call() helper is provided here and is
    shared by all subclasses.

    Optional hooks, set by the caller after construction — zero Qt, a backend
    that never consults them stays valid:

    - `on_status`: progress callback(str) (e.g. retry countdown);
    - `cancel_event`: a `threading.Event` set to request a stop — cooperative
      backends/callers then raise `GenerationCancelled`.
    """

    on_status = None        # Callable[[str], None] | None
    cancel_event = None     # threading.Event | None
    last_finish_reason: str = "stop"

    def _notify(self, message: str) -> None:
        if self.on_status is not None:
            self.on_status(message)

    def _check_cancelled(self) -> None:
        if self.cancel_event is not None and self.cancel_event.is_set():
            raise GenerationCancelled("Generation cancelled by user.")

    @abstractmethod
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
        dry_multiplier: float | None = None,
        **kwargs: Any,
    ) -> LLMResponse:
        """Send a list of messages and return a fully assembled LLMResponse.

        Args:
            messages:    Conversation history including the system prompt.
            stream:      If True, the implementation may still return a complete
                         LLMResponse (assembled from the stream internally);
                         for token-by-token streaming use stream_tokens().
            temperature: Sampling temperature (0.0 to 1.0).
            top_p:       Nucleus sampling parameter (0.0 to 1.0).
            response_format: Optional format constraint (e.g. "json").
            stop_sequences:  Optional list of strings that trigger generation stop.
            max_tokens:      Optional limit on the number of tokens to generate.
            min_p:           Optional Min-P sampling threshold.
            dry_multiplier:  Optional DRY anti-repetition penalty multiplier.

        Returns:
            Parsed LLMResponse with narrative_text, optional tool_call, and
            finish_reason.

        Raises:
            LLMConnectionError: If the backend is unreachable.
            LLMParseError: If the response structure is unrecognisable.
        """

    @abstractmethod
    def stream_tokens(
        self,
        messages: list[LLMMessage],
        temperature: float = 0.7,
        top_p: float = 1.0,
        response_format: str | None = None,
        stop_sequences: list[str] | None = None,
        max_tokens: int | None = None,
        min_p: float | None = None,
        dry_multiplier: float | None = None,
        **kwargs: Any,
    ) -> Iterator[str]:
        """Yield individual tokens as they arrive from the LLM backend.

        Intended for the PySide6 typewriter UI effect (Phase 3).  The caller
        is responsible for accumulating tokens and calling parse_tool_call()
        on the assembled string when the stream ends.

        Args:
            messages:    Conversation history including the system prompt.
            temperature: Sampling temperature (0.0 to 1.0).
            top_p:       Nucleus sampling parameter (0.0 to 1.0).
            response_format: Optional format constraint (e.g. "json").
            stop_sequences:  Optional list of strings that trigger generation stop.
            max_tokens:      Optional limit on the number of tokens to generate.

        Yields:
            Individual token strings in the order they are produced.

        Raises:
            LLMConnectionError: If the backend becomes unreachable mid-stream.
        """

    @abstractmethod
    def is_available(self) -> bool:
        """Perform a lightweight health check against the backend.

        Must never raise; any failure must be caught and returned as False.

        Returns:
            True if the backend is reachable and ready, False otherwise.
        """

    def problem(self) -> str:
        """Why this AI cannot be used now, in plain words for the player; "" when it can.

        Asks it a tiny question: a wrong key or model only shows then. Never raises."""
        from axiom.backends.failures import text
        if not self.is_available():
            return text("ai_no_network")
        try:
            self.complete([{"role": "user", "content": "ping"}], max_tokens=16)
            return ""
        except LLMConnectionError as exc:
            return "" if getattr(exc, "reason", "") == "ai_empty" else str(exc)
        except Exception as exc:
            return str(exc)

    # ------------------------------------------------------------------
    # Shared parsing logic (concrete, inherited by all subclasses)
    # ------------------------------------------------------------------

    @classmethod
    def parse_tool_call(cls, raw_response: str) -> tuple[str, dict | list | None]:
        """Extract narrative text and tool-call JSON from a raw LLM response.

        Resilient parsing:

        1. Checks for common markdown fences (``~~~json``, triple-backtick
           json, etc).
        2. Fallback: heuristic search for JSON objects or arrays.
        3. Normalizes minor schema deviations (e.g., missing 'stats' key or
           flat params).

        Args:
            raw_response: The complete raw string returned by the LLM.

        Returns:
            A (narrative_text, tool_call) tuple — narrative_text is the
            response with the JSON block removed, and tool_call is the
            parsed dict/list, or None if no valid JSON was found.
        """
        # Helper to repair and parse JSON
        def try_repair_and_parse(s: str) -> dict | list | None:
            s_clean = s.strip()
            # 1. Try parsing directly
            try:
                data = json.loads(s_clean)
                return cls._normalize_json(data)
            except json.JSONDecodeError:
                pass

            # 2. Try repairing
            try:
                repaired = cls._repair_json_string(s_clean)
                data = json.loads(repaired)
                return cls._normalize_json(data)
            except json.JSONDecodeError:
                pass
            return None

        def is_call(data: Any) -> bool:
            return (isinstance(data, dict) and bool(data)) or (
                isinstance(data, list) and any(isinstance(item, dict) for item in data)
            )

        # A. Try closed fenced blocks first (prioritize ~~~json as per spec). An unlabelled
        # block that holds no JSON is prose (a letter, a sign): it stays in the text.
        for pattern in _FENCE_PATTERNS:
            for match in pattern.finditer(raw_response):
                data = try_repair_and_parse(match.group(1).strip())
                if data is None and "json" not in pattern.pattern:
                    continue
                narrative = (raw_response[:match.start()] + raw_response[match.end():]).strip()
                return narrative, data

        # B. Try finding an unclosed/malformed fence opener
        # Search from the end for any known fence openers
        fence_openers = ["~~~json", "```json", "~~~", "```"]
        last_opener_idx = -1
        opener_len = 0
        for opener in fence_openers:
            idx = raw_response.rfind(opener)
            if idx > last_opener_idx:
                last_opener_idx = idx
                opener_len = len(opener)

        if last_opener_idx != -1 and re.match(
            r"(~~~|```)(json|\s*[{\[])", raw_response[last_opener_idx:]
        ):
            narrative = raw_response[:last_opener_idx].strip()
            json_str = raw_response[last_opener_idx + opener_len:].strip()
            # If the json_str ends with closer, strip it (though if closed, pattern above should have matched)
            for closer in ["~~~", "```"]:
                if json_str.endswith(closer):
                    json_str = json_str[:-len(closer)].strip()
            data = try_repair_and_parse(json_str)
            return narrative, data

        # C. A bare JSON structure in the text. Brackets of the prose ("[He bows]", "{sic}")
        # are not JSON, and a bare list of words or numbers is prose too.
        decoder = json.JSONDecoder()
        for match in re.finditer(r"[{\[]", raw_response):
            try:
                data, end = decoder.raw_decode(raw_response, match.start())
            except json.JSONDecodeError:
                continue
            if is_call(data):
                narrative = (raw_response[:match.start()] + raw_response[end:]).strip()
                return narrative, cls._normalize_json(data)

        # D. A malformed or unclosed one, up to the end of the text
        match = re.search(r'[{\[]\s*(?:{\s*)?"[^"\n]*"\s*:', raw_response)
        if match:
            return raw_response[:match.start()].strip(), try_repair_and_parse(raw_response[match.start():])

        return raw_response.strip(), None

    @classmethod
    def _repair_json_string(cls, s: str) -> str:
        """Attempt to repair common JSON syntax errors (like missing closing brackets)."""
        s = s.strip()
        if not s:
            return s
        in_string = False
        escaped = False
        stack = []
        
        repaired_chars = []
        for char in s:
            if escaped:
                escaped = False
                repaired_chars.append(char)
                continue
            if char == '\\':
                escaped = True
                repaired_chars.append(char)
                continue
            if char == '"':
                in_string = not in_string
                repaired_chars.append(char)
                continue
            
            if not in_string:
                if char in ('{', '['):
                    stack.append(char)
                elif char == '}':
                    if stack and stack[-1] == '{':
                        stack.pop()
                elif char == ']':
                    if stack and stack[-1] == '[':
                        stack.pop()
            repaired_chars.append(char)
        
        if in_string:
            repaired_chars.append('"')
            
        while stack:
            open_char = stack.pop()
            if open_char == '{':
                repaired_chars.append('}')
            elif open_char == '[':
                repaired_chars.append(']')
                
        return "".join(repaired_chars)

    @classmethod
    def _normalize_json(cls, data: Any) -> dict | list | None:
        """Heuristically fix common LLM deviations from requested schemas."""
        if isinstance(data, list):
            # If they gave a list directly (common in 'populate stats'), we normalize items
            return [cls._normalize_item(i) for i in data]
        
        if isinstance(data, dict):
            # If they wrapped it in 'stats', 'entities', etc., normalize the contents
            for key in ["stats", "entities", "rules", "lore_book", "scheduled_events"]:
                if key in data and isinstance(data[key], list):
                    data[key] = [cls._normalize_item(i) for i in data[key]]
            return data
            
        return data

    @classmethod
    def _normalize_item(cls, item: Any) -> Any:
        """Fix a single stat/entity/rule item."""
        if not isinstance(item, dict):
            return item
            
        # Fix categorical stats where parameters is a list instead of {"options": [...]}
        # Log showed: "parameters": ["Villager", "Adventurer", ...]
        if item.get("value_type") == "categorical":
            params = item.get("parameters")
            if isinstance(params, list):
                item["parameters"] = {"options": params}
        
        return item
