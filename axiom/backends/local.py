"""axiom/backends/local.py

AI servers of the player's computer (Ollama, LM Studio, llama.cpp, KoboldCpp...): what they
are, how much text they read at once, and how to make a request fit in it. Without this, a
long game is cut without a word: the server drops the beginning, which holds the rules.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from axiom.backends.base import LLMMessage
from axiom.backends.transport import is_local_server
from axiom.logger import logger

# Asked to Ollama, whose own default (4096 on most computers) cannot hold a game. A turn takes
# 8,000 to 18,000 tokens; the memory this costs is about 1 to 2 GB with a model of 3 to 8 billion.
DEFAULT_WINDOW: int = 16384

_CACHE_SECONDS: float = 60.0
_PROBE_TIMEOUT = httpx.Timeout(3.0, connect=1.5)


@dataclass
class ServerInfo:
    ollama_url: str = ""      # root of the Ollama API, "" for another server
    window: int = 0           # tokens read at once, 0 = unknown
    own_window: bool = True   # False: `window` must be asked with each request (Ollama)
    models: list[str] = field(default_factory=list)


_seen: dict[tuple[str, str, int], tuple[float, ServerInfo]] = {}


def forget() -> None:
    """Look at the servers again (one was restarted, or answered with an error)."""
    _seen.clear()


def server_root(base_url: str) -> str:
    return re.sub(r"/(v1|api)/?$", "", base_url.rstrip("/"))


def looks_local(base_url: str) -> bool:
    return is_local_server(base_url or "localhost") or ":11434" in base_url


def inspect(base_url: str, model: str, headers: dict[str, str] | None = None, wanted: int = 0) -> ServerInfo:
    """What is known of the server; empty when it is online, off or silent. Never raises.

    `wanted`: window chosen by the player, 0 = automatic (Ollama only, the others fix theirs).
    """
    if not looks_local(base_url):
        return ServerInfo()
    key = (base_url, model, wanted)
    known = _seen.get(key)
    if known is not None and known[0] > time.monotonic():
        return known[1]
    info = ServerInfo()
    root = server_root(base_url)
    try:
        with httpx.Client(timeout=_PROBE_TIMEOUT, headers=headers, trust_env=False) as http:
            if "ollama is running" in http.get(f"{root}/").text[:200].lower():
                info = _inspect_ollama(http, root, model, wanted)
            else:
                info.window = _known_window(http, root, base_url, model)
                info.models = _models(http, base_url)
    except httpx.TransportError:
        return info  # off: ask again next time
    except Exception as exc:
        logger.debug("AI server %s could not be inspected: %s", base_url, exc)
    _seen[key] = (time.monotonic() + _CACHE_SECONDS, info)
    return info


def _json(http: httpx.Client, method: str, url: str, **kwargs: Any) -> Any:
    """The JSON answer, or {}: a server may answer anything at an address it does not know."""
    try:
        response = http.request(method, url, **kwargs)
        return response.json() if response.status_code == 200 else {}
    except httpx.TransportError:
        raise
    except Exception:
        return {}


def _number(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def _models(http: httpx.Client, base_url: str) -> list[str]:
    data = _json(http, "GET", f"{base_url.rstrip('/')}/models")
    rows = data.get("data") if isinstance(data, dict) else None
    return [str(m["id"]) for m in rows or [] if isinstance(m, dict) and m.get("id")]


def _inspect_ollama(http: httpx.Client, root: str, model: str, wanted: int) -> ServerInfo:
    shown = _json(http, "POST", f"{root}/api/show", json={"model": model})
    details = shown.get("model_info") or {}
    most = max((_number(v) for k, v in details.items() if k.endswith(".context_length")), default=0)
    # Set by the player in Ollama itself: in the model file, or for the whole server.
    chosen = re.search(r"^num_ctx\s+(\d+)", str(shown.get("parameters") or ""), re.M)
    own = max(int(chosen.group(1)) if chosen else 0, _number(shown.get("serving_context_length")))
    window = wanted or DEFAULT_WINDOW
    keep = not wanted and own >= window
    window = own if keep else window
    tags = _json(http, "GET", f"{root}/api/tags")
    return ServerInfo(
        ollama_url=root,
        window=min(window, most) if most else window,
        own_window=keep,
        models=[str(m["name"]) for m in tags.get("models") or [] if isinstance(m, dict) and m.get("name")],
    )


def _known_window(http: httpx.Client, root: str, base_url: str, model: str) -> int:
    """Window of a server that fixes it when it starts or loads its model; 0 if it does not say."""
    props = _json(http, "GET", f"{root}/props")  # llama.cpp
    if isinstance(props, dict):
        found = _number((props.get("default_generation_settings") or {}).get("n_ctx"))
        if found:
            return found
    kobold = _json(http, "GET", f"{root}/api/extra/true_max_context_length")  # KoboldCpp
    if isinstance(kobold, dict) and _number(kobold.get("value")):
        return _number(kobold.get("value"))
    listed = _json(http, "GET", f"{root}/api/v0/models")  # LM Studio
    rows = listed.get("data") if isinstance(listed, dict) else None
    loaded = [m for m in rows or [] if isinstance(m, dict) and _number(m.get("loaded_context_length"))]
    for entry in loaded:
        if entry.get("id") == model or len(loaded) == 1:
            return _number(entry["loaded_context_length"])
    served = _json(http, "GET", f"{base_url.rstrip('/')}/models")  # vLLM
    rows = served.get("data") if isinstance(served, dict) else None
    for entry in rows or []:
        if isinstance(entry, dict) and (entry.get("id") == model or len(rows) == 1):
            return _number(entry.get("max_model_len"))
    return 0


def is_installed(model: str, models: list[str]) -> bool:
    return any(m == model or m.split(":")[0] == model for m in models)


def estimate_tokens(text: str) -> int:
    """Rather too much than too little: about 3.3 characters a token, one for a Chinese or
    Japanese character or a Korean syllable."""
    wide = sum(1 for c in text if c >= "\u2e80")
    return int((len(text) - wide) / 3.3 + wide) + 1


def count_tokens(messages: list[LLMMessage]) -> int:
    return sum(estimate_tokens(str(m.get("content") or "")) + 5 for m in messages)


def fit(messages: list[LLMMessage], window: int, answer: int) -> tuple[list[LLMMessage], bool]:
    """(messages, True if they fit) once the oldest exchanges are left out as needed.

    The instructions (system) and the last message of the player always stay.
    """
    messages = list(messages)
    if not window:
        return messages, True
    room = window - min(answer, window // 3)
    needed = count_tokens(messages)
    if needed <= room:
        return messages, True
    last = max((i for i, m in enumerate(messages) if m["role"] == "user"), default=len(messages) - 1)
    kept: list[LLMMessage] = []
    dropped = 0
    for i, message in enumerate(messages):
        if needed > room and message["role"] != "system" and i < last:
            needed -= count_tokens([message])
            dropped += 1
        else:
            kept.append(message)
    logger.debug("The AI reads %d tokens at once: %d old message(s) left out.", window, dropped)
    # The count is an estimate: only a clear excess is an error.
    return kept, needed * 0.75 <= room
