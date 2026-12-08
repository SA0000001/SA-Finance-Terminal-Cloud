"""Faz 1 — sır maskeleme (plan G2, P9)."""

from services.http_utils import redact_secrets

TOKEN = "123456789:AAHfakeTokenValue-xyz_0123456789abcdef"


def test_redact_telegram_bot_token():
    text = (
        "HTTPSConnectionPool(host='api.telegram.org', port=443): Max retries exceeded with url: "
        f"/bot{TOKEN}/sendMessage (Caused by NewConnectionError(...))"
    )
    redacted = redact_secrets(text)
    assert TOKEN not in redacted
    assert "AAHfakeTokenValue" not in redacted
    assert "/bot[redacted]/sendMessage" in redacted


def test_redact_telegram_bot_token_in_full_url():
    redacted = redact_secrets(f"https://api.telegram.org/bot{TOKEN}/deleteMessage")
    assert TOKEN not in redacted


def test_redact_query_secrets_still_works():
    redacted = redact_secrets("https://api.stlouisfed.org/fred?series_id=M2&api_key=SECRET123&file_type=json")
    assert "SECRET123" not in redacted
    assert "series_id=M2" in redacted


def test_redact_leaves_normal_text_alone():
    text = "TradingView Market Cap: HTTP 429 Too Many Requests"
    assert redact_secrets(text) == text


def test_redact_telegram_bot_token_at_url_end():
    for text in (
        f"https://api.telegram.org/bot{TOKEN}",
        f"url='https://api.telegram.org/bot{TOKEN}'",
        f"https://api.telegram.org/bot{TOKEN}?offset=1",
    ):
        assert TOKEN not in redact_secrets(text), text


def test_redact_does_not_touch_words_starting_with_bot():
    assert redact_secrets("see /robots/ and /botanik bahce") == "see /robots/ and /botanik bahce"
