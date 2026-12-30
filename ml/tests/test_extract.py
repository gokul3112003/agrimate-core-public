"""The vision call is exercised with a fake client: no network, no cost."""
import asyncio
from types import SimpleNamespace

import anthropic
import pytest

from app.soil import extract as X
from app.soil.models import SoilReportExtraction
from app.soil.sample import SAMPLE_EXTRACTION


class FakeMessages:
    def __init__(self, response=None, error=None):
        self.response, self.error, self.calls = response, error, []

    async def parse(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.response


def fake_client(**kw):
    messages = FakeMessages(**kw)
    return SimpleNamespace(beta=SimpleNamespace(messages=messages)), messages


def ok_response():
    return SimpleNamespace(stop_reason="end_turn", parsed_output=SAMPLE_EXTRACTION)


def test_image_request_shape():
    client, messages = fake_client(response=ok_response())
    out = asyncio.run(X.extract_report(b"\x89PNG fake", "image/png", client=client))
    assert out == SAMPLE_EXTRACTION
    call = messages.calls[0]
    assert call["model"] == "claude-opus-5-5"
    assert call["output_format"] is SoilReportExtraction
    assert call["betas"] == ["server-side-fallback-2026-07-01"] and call["fallbacks"] == "default"
    assert call["output_config"] == {"effort": "medium"}
    assert "temperature" not in call
    block = call["messages"][0]["content"][0]
    assert block["type"] == "image" and block["source"]["media_type"] == "image/png"
    assert "Do not estimate" in call["system"]


def test_pdf_is_sent_as_a_document():
    client, messages = fake_client(response=ok_response())
    asyncio.run(X.extract_report(b"%PDF-1.7 fake", "application/pdf", client=client))
    assert messages.calls[0]["messages"][0]["content"][0]["type"] == "document"


def test_refusal_is_a_failure_not_data():
    client, _ = fake_client(response=SimpleNamespace(stop_reason="refusal", parsed_output=None))
    with pytest.raises(X.ExtractionFailed):
        asyncio.run(X.extract_report(b"x", "image/jpeg", client=client))


def test_truncated_output_is_a_failure():
    client, _ = fake_client(response=SimpleNamespace(stop_reason="max_tokens", parsed_output=None))
    with pytest.raises(X.ExtractionFailed):
        asyncio.run(X.extract_report(b"x", "image/jpeg", client=client))


def test_missing_credentials_means_unavailable_not_fake_data():
    client, _ = fake_client(error=anthropic.AnthropicError("Could not resolve authentication method"))
    with pytest.raises(X.ExtractionUnavailable):
        asyncio.run(X.extract_report(b"x", "image/jpeg", client=client))


def test_file_checks():
    with pytest.raises(X.FileTooLarge):
        X.media_block(b"0" * (X.MAX_IMAGE_BYTES + 1), "image/jpeg")
    with pytest.raises(X.UnsupportedFile):
        X.media_block(b"hello", "text/plain")


def test_no_key_at_all_means_unavailable_not_a_500(monkeypatch):
    """anthropic 2.x raises a bare TypeError ("Could not resolve authentication method") when no key or
    token exists; the cloud reader used to let that escape as an unhandled 500."""
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(X.ExtractionUnavailable, match="no API key"):
        asyncio.run(X.extract_report(b"\x89PNG fake", "image/png"))      # the real client, no network needed


def test_other_type_errors_are_not_swallowed():
    client, _ = fake_client(error=TypeError("a real bug"))
    with pytest.raises(TypeError, match="a real bug"):
        asyncio.run(X.extract_report(b"x", "image/jpeg", client=client))


def test_cloud_client_has_a_deadline_and_one_retry(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-not-real")
    c = X.default_client()
    assert c.timeout == X.TIMEOUT_S == 60.0 and c.max_retries == X.MAX_RETRIES == 1


def test_a_provider_timeout_is_unavailable_with_its_own_message():
    import httpx
    client, _ = fake_client(error=anthropic.APITimeoutError(request=httpx.Request("POST", "https://example.invalid")))
    with pytest.raises(X.ExtractionUnavailable, match="too long"):
        asyncio.run(X.extract_report(b"x", "image/jpeg", client=client))


def test_cloud_reader_makes_no_request_without_a_key(monkeypatch):
    """With no key the call fails before any socket is opened."""
    import socket

    def refuse(*a, **k):
        raise AssertionError("a socket was opened")

    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    with pytest.raises(X.ExtractionUnavailable):
        asyncio.run(X.extract_report(b"\x89PNG fake", "image/png"))
