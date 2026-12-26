"""
tests/test_builtin_keys.py

No API key ships with the app (the shared beta keys were removed, TICKET-099);
key rotation of UniversalClient; Fireworks model picker.
"""

from __future__ import annotations

import httpx
import pytest

from axiom.backends.universal import UniversalClient
from axiom.backends.base import LLMConnectionError
from axiom.config import CLOUD_BACKENDS, AppConfig, build_llm_from_config


@pytest.mark.parametrize("backend", CLOUD_BACKENDS)
def test_a_cloud_provider_needs_the_key_of_the_player(backend) -> None:
    with pytest.raises(ValueError, match="no API key"):
        build_llm_from_config(AppConfig(llm_backend=backend))


def test_the_key_of_the_player_is_the_only_one_used() -> None:
    llm = build_llm_from_config(AppConfig(llm_backend="fireworks", fireworks_api_key="mine"))
    assert llm._api_keys == ["mine"]


# ---------------------------------------------------------------------------
# Key rotation in UniversalClient
# ---------------------------------------------------------------------------

def _mock_llm(handler, keys: list[str]) -> UniversalClient:
    """UniversalClient whose httpx client routes to a MockTransport."""
    llm = UniversalClient(
        base_url="https://fw.test/v1",
        api_key=keys[0],
        model_name="m",
        fallback_api_keys=keys[1:],
    )
    llm._client = httpx.Client(
        base_url="https://fw.test/v1",
        headers=llm._get_headers(),
        transport=httpx.MockTransport(handler),
    )
    return llm


def _completion_body(text: str = "ok") -> dict:
    return {"choices": [{"message": {"content": text}, "finish_reason": "stop"}]}


class TestKeyRotation:
    def test_complete_rotates_to_next_key_on_429(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.headers["Authorization"] == "Bearer dead":
                return httpx.Response(429, json={"error": "quota"})
            return httpx.Response(200, json=_completion_body("hello"))

        llm = _mock_llm(handler, ["dead", "alive"])
        result = llm.complete([{"role": "user", "content": "hi"}])
        assert result.narrative_text == "hello"
        assert llm.api_key == "alive"  # sticky switch

    def test_rotation_is_sticky_across_calls(self) -> None:
        calls: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(request.headers["Authorization"])
            if request.headers["Authorization"] == "Bearer dead":
                return httpx.Response(401, json={"error": "revoked"})
            return httpx.Response(200, json=_completion_body())

        llm = _mock_llm(handler, ["dead", "alive"])
        llm.complete([{"role": "user", "content": "1"}])
        llm.complete([{"role": "user", "content": "2"}])
        assert calls == ["Bearer dead", "Bearer alive", "Bearer alive"]

    def test_exhausted_pool_raises_with_provider_error(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(402, json={"error": "payment required"})

        llm = _mock_llm(handler, ["k1", "k2"])
        with pytest.raises(LLMConnectionError, match="402"):
            llm.complete([{"role": "user", "content": "hi"}])
        assert llm.api_key == "k2"  # both were tried

    def test_no_rotation_on_server_error(self) -> None:
        calls: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(request.headers["Authorization"])
            return httpx.Response(500, json={"error": "boom"})

        llm = _mock_llm(handler, ["k1", "k2"])
        with pytest.raises(LLMConnectionError):
            llm.complete([{"role": "user", "content": "hi"}])
        assert calls == ["Bearer k1"]

    def test_stream_rotates_before_first_token(self) -> None:
        sse = (
            b'data: {"choices": [{"delta": {"content": "tok"}}]}\n\n'
            b"data: [DONE]\n\n"
        )

        def handler(request: httpx.Request) -> httpx.Response:
            if request.headers["Authorization"] == "Bearer dead":
                return httpx.Response(429, json={"error": "quota"})
            return httpx.Response(200, content=sse)

        llm = _mock_llm(handler, ["dead", "alive"])
        tokens = list(llm.stream_tokens([{"role": "user", "content": "hi"}]))
        assert tokens == ["tok"]
        assert llm.api_key == "alive"

    def test_list_models_rotates(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.headers["Authorization"] == "Bearer dead":
                return httpx.Response(403, json={"error": "suspended"})
            return httpx.Response(200, json={"data": [{"id": "m1"}]})

        llm = _mock_llm(handler, ["dead", "alive"])
        assert llm.list_models() == ["m1"]


# ---------------------------------------------------------------------------
# Model picker entries (settings dialog helper, no Qt needed)
# ---------------------------------------------------------------------------

class TestFireworksModelEntries:
    def test_merges_listing_with_price_table(self) -> None:
        from mods.axiom.providers.ui.providers_settings_tabs import _fireworks_model_entries

        listed_only = "accounts/fireworks/models/not-in-price-table"
        entries = _fireworks_model_entries([listed_only])
        ids = [mid for mid, _ in entries]
        assert listed_only in ids
        assert "accounts/fireworks/models/gpt-oss-20b" in ids  # from the table

    def test_prices_shown_when_known(self) -> None:
        from mods.axiom.providers.ui.providers_settings_tabs import _fireworks_model_entries

        entries = dict(_fireworks_model_entries([]))
        label = entries["accounts/fireworks/models/gpt-oss-120b"]
        assert "$0.15" in label and "$0.60" in label
