"""Faz 1 — uygulama parola kapısı ve LLM hız sınırı (plan D1, K2, G1)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import services.market_data as market_data_module
from services import auth

APP_PATH = str(Path(__file__).resolve().parents[1] / "app.py")
FULL_DATA = json.loads(
    (Path(__file__).parent / "fixtures" / "freeze" / "analytics_inputs.json").read_text(encoding="utf-8")
)["base_constructive"]


@pytest.fixture
def fetch_calls(monkeypatch):
    """Veri yükleyicisini sayaçlı bir taslakla değiştirir; ağa hiç çıkılmaz."""
    calls: list[str] = []

    def _fake_load(fred_api_key=""):
        calls.append("load_terminal_data")
        data = dict(FULL_DATA)
        data["_health"] = {}
        return data

    monkeypatch.setattr(market_data_module, "load_terminal_data", _fake_load)
    monkeypatch.delenv("APP_PASSWORD", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    return calls


def _app(secret: str | None) -> AppTest:
    at = AppTest.from_file(APP_PATH, default_timeout=30)
    if secret is not None:
        at.secrets["APP_PASSWORD"] = secret
    return at


def test_no_data_fetch_without_password(fetch_calls):
    at = _app("dogru-parola").run()
    assert not at.exception
    assert fetch_calls == []
    assert len(at.tabs) == 0
    assert len(at.text_input) == 1
    assert at.text_input[0].label == auth.PASSWORD_LABEL


def test_wrong_password_rejected(fetch_calls):
    at = _app("dogru-parola").run()
    at.text_input[0].input("yanlis").run()
    assert fetch_calls == []
    assert len(at.tabs) == 0
    assert any(auth.WRONG_PASSWORD_MESSAGE in e.value for e in at.error)


def test_correct_password_unlocks(fetch_calls):
    at = _app("dogru-parola").run()
    at.text_input[0].input("dogru-parola").run()
    assert not at.exception
    assert fetch_calls == ["load_terminal_data"]
    assert at.session_state[auth.SESSION_KEY] is True


def test_app_locked_when_secret_missing(fetch_calls):
    at = _app(None).run()
    assert not at.exception
    assert fetch_calls == []
    assert len(at.text_input) == 0
    assert any(auth.NOT_CONFIGURED_MESSAGE in e.value for e in at.error)


def test_empty_secret_counts_as_missing(fetch_calls):
    at = _app("   ").run()
    assert fetch_calls == []
    assert len(at.text_input) == 0


def test_check_password_uses_exact_match():
    assert auth.check_password("abc", "abc") is True
    assert auth.check_password("abc ", "abc") is False
    assert auth.check_password("", "abc") is False
    assert auth.check_password("abc", "") is False


def test_llm_hourly_limit():
    clock = {"t": 1_000.0}
    limiter = auth.RateLimiter(max_calls=6, window_seconds=3600, clock=lambda: clock["t"])
    calls: list[int] = []

    def _llm():
        calls.append(1)
        return "rapor"

    for _ in range(6):
        assert auth.run_rate_limited(limiter, _llm) == "rapor"
    with pytest.raises(auth.RateLimitExceeded):
        auth.run_rate_limited(limiter, _llm)
    assert len(calls) == 6

    clock["t"] += 3601
    assert auth.run_rate_limited(limiter, _llm) == "rapor"
    assert len(calls) == 7


def test_failed_llm_call_still_consumes_quota():
    """Hata veren çağrı da maliyet doğurmuş olabilir; kota iade edilmez."""
    limiter = auth.RateLimiter(max_calls=1, window_seconds=3600, clock=lambda: 0.0)

    def _boom():
        raise RuntimeError("api down")

    with pytest.raises(RuntimeError):
        auth.run_rate_limited(limiter, _boom)
    with pytest.raises(auth.RateLimitExceeded):
        auth.run_rate_limited(limiter, lambda: "x")
