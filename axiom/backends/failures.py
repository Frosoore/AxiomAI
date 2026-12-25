"""axiom/backends/failures.py

What to tell the player when the AI does not answer: one sentence in plain words that says
what to do, then the technical detail. The engine speaks English; an interface gives its
translations through `set_translator`.
"""

from __future__ import annotations

import re
from typing import Any, Callable

import httpx

from axiom.backends.base import LLMConnectionError

TEXTS: dict[str, str] = {
    "ai_no_key": "There is no API key for {service} yet. Paste yours in the settings, or choose another AI.",
    "ai_bad_key": "The AI service refused the key. Check it in the settings: it may be mistyped, expired or deleted.",
    "ai_no_credit": "The account of this key has no credit left. Add some on the site of the AI service, "
                    "or choose another AI in the settings.",
    "ai_rate_limit": "Too many requests for this AI, or its free allowance is used up for now. Wait a little and "
                     "try again, or choose another model in the settings.",
    "ai_no_free_quota": "The model \"{model}\" is not part of the free offer of your key. Choose another model in "
                        "the settings, or turn on billing for this key.",
    "ai_unknown_model": "The AI service has no model named \"{model}\". Choose another one in the settings.",
    "ai_not_installed": "The model \"{model}\" is not installed in Ollama. Install it by typing this in a terminal: "
                        "ollama pull {model}. Or choose another model in the settings.",
    "ai_wrong_address": "Something answers at {url}, but it is not an AI. Check the address in the settings "
                        "(it often ends with /v1).",
    "ai_local_off": "No AI answers at {url}. Start the program that runs it (Ollama, LM Studio...), then try again.",
    "ai_no_network": "The AI service cannot be reached. Check your internet connection, then try again.",
    "ai_too_slow": "The AI took too long to answer. Try again, or choose a faster model in the settings.",
    "ai_cut": "The connection with the AI was lost during its answer. Try again.",
    "ai_service_down": "The AI service is having a problem. There is nothing to fix on your side: "
                       "try again in a few minutes.",
    "ai_local_crash": "The program that runs the AI failed, often because the model is too big for the memory of "
                      "this computer. Restart it, or choose a smaller model.",
    "ai_too_long": "The story no longer fits in what this model can read at once. Raise the context length in the "
                   "program that runs the AI (16384 is comfortable), or choose a model that can read more.",
    "ai_local_memory": "This computer lacks the memory for this model to read a story of this length. Close other "
                       "programs and restart the one that runs the AI, or choose a smaller model.",
    "ai_empty": "The AI answered nothing. Try again; if it happens often, choose another model in the settings.",
    "ai_refused": "The AI service refused the request.",
    "ai_retry_in": "The AI service is busy: trying again in {seconds} s",
    "ai_thinking": "The AI is thinking...",
    "ai_ready": "The AI answers: you can play.",
}

# Models that were a default of the application and that their service removes: used in
# their place once the service answers that they are gone.
REPLACED_MODELS: dict[str, str] = {
    "gemini-2.0-flash": "gemini-flash-latest",
    "gpt-4.1-mini": "gpt-5.4-mini",
    "accounts/fireworks/models/gpt-oss-120b": "accounts/fireworks/models/deepseek-v4p1-flash",
}

_translator: Callable[..., str] | None = None


def set_translator(translate: Callable[..., str] | None) -> None:
    """`translate(key, default, **names)` gives the sentence in the language of the player."""
    global _translator
    _translator = translate


def text(key: str, **names: Any) -> str:
    if _translator is not None:
        try:
            return _translator(key, TEXTS[key], **names)
        except Exception:
            pass
    return TEXTS[key].format(**names)


def failure(key: str, detail: Any = "", **names: Any) -> LLMConnectionError:
    detail = " ".join(str(detail).split())[:300]
    error = LLMConnectionError(text(key, **names) + (f"\n\n({detail})" if detail else ""))
    error.reason = key
    return error


_NO_CREDIT = re.compile(r"insufficient[_ ](quota|balance|credit|funds)|credit balance|out of credits?|billing|"
                        r"exceeded your current quota|payment required|spending limit", re.I)
_TOO_LONG = re.compile(r"context[_ ](length|size|window)|maximum context|prompt is too long|too many (input )?tokens|"
                       r"exceeds? the (available )?context", re.I)
_BAD_KEY = re.compile(r"api[ _-]?key|unauthori[sz]ed|authentication", re.I)
_MODEL = re.compile(r"model", re.I)


def is_no_credit(body: str) -> bool:
    return bool(_NO_CREDIT.search(body))


def is_too_long(status: int, body: str) -> bool:
    return status in (400, 413, 422, 500) and bool(_TOO_LONG.search(body))


def from_status(status: int, body: str, *, url: str, model: str, local: bool, ollama: bool = False) -> LLMConnectionError:
    """The failure of a request that was answered with an error status."""
    if is_too_long(status, body):
        key = "ai_too_long"
    elif status == 402 or (status in (400, 403, 412, 429) and is_no_credit(body)):
        key = "ai_no_credit"
    elif status in (401, 403, 407) or (status == 400 and _BAD_KEY.search(body)):
        key = "ai_bad_key"
    elif status == 404 or (status == 400 and re.search(r"model.{0,80}(not found|not exist|not a valid|invalid)|"
                                                      r"(invalid|unknown) model", body, re.I)):
        if ollama:
            key = "ai_not_installed"
        else:
            key = "ai_unknown_model" if _MODEL.search(body) or not local else "ai_wrong_address"
    elif status == 405:
        key = "ai_wrong_address"
    elif status == 429:
        key = "ai_rate_limit"
    elif status in (408, 504):
        key = "ai_too_slow"
    elif status >= 500:
        key = "ai_local_crash" if local else "ai_service_down"
    else:
        key = "ai_refused"
    return failure(key, f"HTTP {status}: {body}" if body.strip() else f"HTTP {status}", url=url, model=model)


def from_exception(exc: Exception, *, url: str, local: bool, started: bool = False) -> LLMConnectionError:
    """The failure of a request that got no answer, or (`started`) lost it on the way."""
    if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout, httpx.UnsupportedProtocol, httpx.InvalidURL)):
        key = "ai_local_off" if local else "ai_no_network"
    elif isinstance(exc, httpx.TimeoutException):
        key = "ai_too_slow"
    elif isinstance(exc, httpx.ProxyError):
        key = "ai_no_network"
    else:
        key = "ai_cut" if started or not local else "ai_local_crash"
    return failure(key, f"{type(exc).__name__}: {exc}", url=url)
