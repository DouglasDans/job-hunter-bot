from types import SimpleNamespace

import pytest

from src.llm.anthropic import AnthropicClient


def _block(type_: str, **fields) -> SimpleNamespace:
    return SimpleNamespace(type=type_, **fields)


class _StubMessages:
    def __init__(self, response: SimpleNamespace):
        self.response = response
        self.kwargs: dict = {}

    def create(self, **kwargs):
        self.kwargs = kwargs
        return self.response


def _client_returning(content: list, stop_reason: str = "end_turn") -> AnthropicClient:
    client = AnthropicClient(model="claude-haiku-5-5", api_key="test-key")
    client._client = SimpleNamespace(
        messages=_StubMessages(SimpleNamespace(content=content, stop_reason=stop_reason))
    )
    return client


def test_complete_returns_text_after_leading_thinking_block():
    client = _client_returning(
        [_block("thinking", thinking="", signature="sig"), _block("text", text="resposta")]
    )
    assert client.complete("sys", "user") == "resposta"


def test_complete_joins_multiple_text_blocks():
    client = _client_returning([_block("text", text="parte 1 "), _block("text", text="parte 2")])
    assert client.complete("sys", "user") == "parte 1 parte 2"


def test_complete_raises_on_refusal_so_fallback_can_take_over():
    client = _client_returning([], stop_reason="refusal")
    with pytest.raises(RuntimeError, match="refusal"):
        client.complete("sys", "user")


def test_complete_raises_when_response_has_no_text():
    client = _client_returning(
        [_block("thinking", thinking="", signature="sig")], stop_reason="max_tokens"
    )
    with pytest.raises(RuntimeError, match="max_tokens"):
        client.complete("sys", "user")


def test_complete_requests_low_effort_and_no_sampling_params():
    client = _client_returning([_block("text", text="ok")])
    client.complete("sys", "user")
    kwargs = client._client.messages.kwargs
    assert kwargs["model"] == "claude-haiku-5-5"
    assert kwargs["output_config"] == {"effort": "low"}
    assert not {"temperature", "top_p", "top_k"} & kwargs.keys()


def test_create_llm_client_defaults_to_haiku_5_5(monkeypatch):
    from src.llm import create_llm_client

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.delenv("ANTHROPIC_MODEL", raising=False)
    client = create_llm_client()
    assert client._primary.model == "claude-haiku-5-5"
