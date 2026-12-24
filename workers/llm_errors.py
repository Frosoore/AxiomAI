"""Turns a provider's error into what the player can do about it."""

from __future__ import annotations

import re

from core.localization import tr

# First match wins: an HTTP status says more than the words around it.
_CAUSES: tuple[tuple[str, str], ...] = (
    (r"\b(401|403)\b|api key|unauthorized", "err_bad_key"),
    (r"\b(402|429)\b|quota|insufficient|rate limit", "err_no_credit"),
    (r"\b404\b|model.{0,60}not (found|exist)|unknown model", "err_no_model"),
    (r"unreachable|connection|connect|timed? ?out|getaddrinfo|name resolution", "err_unreachable"),
)


def friendly_llm_error(message: str) -> str | None:
    """The plain-language cause of an LLM failure, or None when it is not recognised."""
    text = str(message).lower()
    return next((tr(key) for pattern, key in _CAUSES if re.search(pattern, text)), None)
