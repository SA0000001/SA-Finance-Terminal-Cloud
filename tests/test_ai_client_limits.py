"""Faz 1 — AI istemcisi zaman aşımı ve yeniden deneme sınırı (plan P13)."""

from services.ai_service import LLM_MAX_RETRIES, LLM_TIMEOUT_SECONDS, build_openrouter_client


def test_openrouter_client_has_bounded_timeout_and_retries():
    client = build_openrouter_client("test-key")
    assert LLM_TIMEOUT_SECONDS == 60
    assert LLM_MAX_RETRIES == 1
    assert client.timeout == LLM_TIMEOUT_SECONDS
    assert client.max_retries == LLM_MAX_RETRIES
