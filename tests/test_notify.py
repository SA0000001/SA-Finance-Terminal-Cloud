from datetime import datetime

import pytest

import notify
from notify import (
    ISTANBUL_TZ,
    TELEGRAM_MESSAGE_LIMIT,
    build_failure_notification,
    build_telegram_summary,
    delete_telegram_message,
    format_terminal_report_for_telegram,
    send_daily_bulletin,
    send_telegram_text,
    split_telegram_message,
)


def test_build_telegram_summary_includes_core_market_fields():
    context = {
        "data": {
            "BTC_P": "$68,077",
            "BTC_C": "0.04%",
            "Sup_Wall": "$67,700",
            "Res_Wall": "$69,600",
        },
        "analytics": {
            "scores": {
                "overlay": "Constructive Risk-On",
                "overall": 64,
                "dominant_driver": "Liquidity",
                "invalidate_conditions": ["ETF akisi zayiflar"],
            }
        },
    }

    summary = build_telegram_summary(
        context,
        now=datetime(2026, 4, 1, 21, 0, tzinfo=ISTANBUL_TZ),
    )

    assert "SA Finance Alpha | Gunluk Makro Bulten" in summary
    assert "01.04.2026 21:00 TRT" in summary
    assert "Rejim: Constructive Risk-On (64/100)" in summary
    assert "BTC: $68,077 | 24s 0.04%" in summary
    assert "Ana surucu: Liquidity" in summary
    assert "Destek / Direnc: $67,700 / $69,600" in summary
    assert "Ana risk: ETF akisi zayiflar" in summary


def test_format_terminal_report_for_telegram_formats_headings_and_bullets():
    raw = "### Baslik\n\n- Ilk madde\n- Ikinci madde\n\nNormal satir"

    formatted = format_terminal_report_for_telegram(raw)

    assert "*Baslik*" in formatted
    assert "- Ilk madde" in formatted
    assert "- Ikinci madde" in formatted
    assert "Normal satir" in formatted


def test_split_telegram_message_respects_limit_with_reserved_budget():
    text = "A" * 20 + "\n\n" + "B" * 20 + "\n\n" + "C" * 20

    parts = split_telegram_message(text, limit=35, reserved=5)

    assert len(parts) == 3
    assert all(len(part) <= 30 for part in parts)


def test_send_telegram_text_falls_back_to_plain_text(monkeypatch):
    calls = []

    class FakeResponse:
        def __init__(self, ok, payload):
            self.ok = ok
            self._payload = payload
            self.text = str(payload)

        def json(self):
            return self._payload

    def fake_post(url, json, timeout):
        calls.append({"url": url, "json": json, "timeout": timeout})
        if len(calls) == 1:
            return FakeResponse(False, {"ok": False})
        return FakeResponse(True, {"ok": True, "result": {"message_id": 42}})

    monkeypatch.setattr(notify.requests, "post", fake_post)

    result = send_telegram_text("token", "chat", "Merhaba", prefer_markdown=True)

    assert result["message_id"] == 42
    assert calls[0]["json"]["parse_mode"] == "Markdown"
    assert "parse_mode" not in calls[1]["json"]


def test_delete_telegram_message_returns_boolean(monkeypatch):
    class FakeResponse:
        def __init__(self, ok):
            self.ok = ok

    monkeypatch.setattr(notify.requests, "post", lambda *args, **kwargs: FakeResponse(True))
    assert delete_telegram_message("token", "chat", 10) is True

    monkeypatch.setattr(notify.requests, "post", lambda *args, **kwargs: FakeResponse(False))
    assert delete_telegram_message("token", "chat", 10) is False


def test_send_daily_bulletin_sends_report_before_summary(monkeypatch):
    sent = []

    def fake_send(token, chat_id, text, prefer_markdown=True):
        sent.append({"text": text, "prefer_markdown": prefer_markdown})
        return {"message_id": len(sent)}

    monkeypatch.setattr(notify, "send_telegram_text", fake_send)

    send_daily_bulletin(
        "token",
        "chat",
        "*Ozet*",
        "### Baslik\n\n- Ilk madde\n\nNormal satir",
    )

    assert sent[0]["text"].startswith("*Makro Bulten*")
    assert sent[-1]["text"] == "*Ozet*"


def test_send_daily_bulletin_rolls_back_and_sends_failure_note(monkeypatch):
    sent = []
    deleted = []
    summary_text = "*Ozet*"

    def fake_send(token, chat_id, text, prefer_markdown=True):
        sent.append({"text": text, "prefer_markdown": prefer_markdown})
        if len(sent) == 1:
            return {"message_id": 101}
        if len(sent) == 2:
            raise RuntimeError(
                'Telegram sendMessage failed: {"ok":false,"error_code":400,"description":"Bad Request: message is too long"}'
            )
        return {"message_id": 999}

    monkeypatch.setattr(notify, "send_telegram_text", fake_send)
    monkeypatch.setattr(
        notify, "delete_telegram_message", lambda token, chat_id, message_id: deleted.append(message_id) or True
    )

    with pytest.raises(RuntimeError, match="message is too long"):
        send_daily_bulletin(
            "token",
            "chat",
            summary_text,
            "A" * 6000,
        )

    assert deleted == [101]
    assert all(entry["text"] != summary_text for entry in sent)
    assert any("Gunluk Makro Bulten gonderilemedi." in entry["text"] for entry in sent)


def test_build_failure_notification_maps_long_message_error():
    note = build_failure_notification("Telegram sendMessage failed: message is too long")

    assert "Gunluk Makro Bulten gonderilemedi." in note
    assert "Telegram mesaj limiti asildi." in note


def test_send_daily_bulletin_keeps_each_payload_under_telegram_limit(monkeypatch):
    sent = []

    def fake_send(token, chat_id, text, prefer_markdown=True):
        sent.append(text)
        return {"message_id": len(sent)}

    monkeypatch.setattr(notify, "send_telegram_text", fake_send)

    send_daily_bulletin("token", "chat", "*Ozet*", "A" * 9000)

    assert sent[-1] == "*Ozet*"
    assert all(len(text) <= TELEGRAM_MESSAGE_LIMIT for text in sent[:-1])


FAKE_TOKEN = "123456789:AAHfakeTokenValue-xyz_0123456789abcdef"


def test_failure_notification_has_no_token():
    error_text = (
        "HTTPSConnectionPool(host='api.telegram.org', port=443): Max retries exceeded with url: "
        f"/bot{FAKE_TOKEN}/sendMessage (Caused by NewConnectionError('Failed to establish a new connection'))"
    )
    note = build_failure_notification(error_text)

    assert FAKE_TOKEN not in note
    assert "AAHfakeTokenValue" not in note
    assert "Gunluk Makro Bulten gonderilemedi." in note


def test_send_daily_bulletin_failure_note_masks_token(monkeypatch):
    sent = []

    def fake_send(token, chat_id, text, prefer_markdown=True):
        sent.append(text)
        if len(sent) == 1:
            raise ConnectionError(f"Max retries exceeded with url: /bot{token}/sendMessage")
        return {"message_id": 1}

    monkeypatch.setattr(notify, "send_telegram_text", fake_send)
    monkeypatch.setattr(notify, "delete_telegram_message", lambda *args, **kwargs: True)

    with pytest.raises(ConnectionError):
        send_daily_bulletin(FAKE_TOKEN, "chat", "*Ozet*", "Rapor govdesi")

    failure_notes = [text for text in sent if "gonderilemedi" in text]
    assert failure_notes, sent
    assert all(FAKE_TOKEN not in text for text in failure_notes)
    assert "ConnectionError" in failure_notes[-1]


# --- Faz 2: slot, rapor şeması, üst seviye hata bildirimi ---


def _set_bulletin_env(monkeypatch, **extra):
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-key")
    monkeypatch.setenv("TELEGRAM_TOKEN", FAKE_TOKEN)
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "chat")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    monkeypatch.setenv("BULLETIN_SLOT", "2245")
    monkeypatch.delenv("BULLETIN_SCHEDULE", raising=False)
    for key, value in extra.items():
        monkeypatch.setenv(key, value)


def test_runtime_config_slot_from_schedule(monkeypatch):
    _set_bulletin_env(monkeypatch, GITHUB_EVENT_NAME="schedule", BULLETIN_SCHEDULE="15 12 * * *")
    assert notify.load_runtime_config().slot == "1630"


def test_main_sends_failure_notification_on_any_exception(monkeypatch, tmp_path):
    _set_bulletin_env(monkeypatch, SA_REPORTS_DIR=str(tmp_path))
    sent = []

    def fake_send(token, chat_id, text, prefer_markdown=True):
        sent.append(text)
        return {"message_id": 1}

    def broken_context(_config):
        raise RuntimeError(f"veri yuklenemedi /bot{FAKE_TOKEN}/x")

    monkeypatch.setattr(notify, "send_telegram_text", fake_send)
    monkeypatch.setattr(notify, "build_bulletin_context", broken_context)

    with pytest.raises(RuntimeError):
        notify.main()
    assert len(sent) == 1
    assert "gonderilemedi" in sent[0]
    assert "veri yuklenemedi" in sent[0]
    assert FAKE_TOKEN not in sent[0]
    assert list(tmp_path.iterdir()) == []


def test_main_failure_notification_without_config(monkeypatch, tmp_path):
    _set_bulletin_env(monkeypatch, SA_REPORTS_DIR=str(tmp_path))
    monkeypatch.delenv("OPENROUTER_API_KEY")
    sent = []
    monkeypatch.setattr(notify, "send_telegram_text", lambda t, c, text, prefer_markdown=True: sent.append(text))
    with pytest.raises(RuntimeError):
        notify.main()
    assert len(sent) == 1 and "OPENROUTER_API_KEY" in sent[0]


def test_main_does_not_double_notify_after_send_failure(monkeypatch, tmp_path):
    _set_bulletin_env(monkeypatch, SA_REPORTS_DIR=str(tmp_path))
    sent = []

    def fake_send(token, chat_id, text, prefer_markdown=True):
        sent.append(text)
        if "gonderilemedi" not in text:
            raise ConnectionError("telegram kapali")
        return {"message_id": 1}

    context = {"data": {}, "analytics": {"scores": {}, "data_quality": {}}}
    monkeypatch.setattr(notify, "send_telegram_text", fake_send)
    monkeypatch.setattr(notify, "delete_telegram_message", lambda *a, **k: True)
    monkeypatch.setattr(notify, "build_bulletin_context", lambda _c: context)
    monkeypatch.setattr(notify, "build_openrouter_client", lambda _k: None)
    monkeypatch.setattr(notify, "generate_bulletin_report", lambda *a: ({"terminal_report": "Rapor"}, False))
    monkeypatch.setattr(notify, "export_production_artifacts", lambda *a, **k: {"warnings": []})
    monkeypatch.setattr(notify, "build_telegram_summary", lambda *a, **k: "*Ozet*")

    with pytest.raises(ConnectionError):
        notify.main()
    assert len([t for t in sent if "gonderilemedi" in t]) == 1


def test_report_payload_schema_v4(monkeypatch, tmp_path):
    _set_bulletin_env(monkeypatch, SA_REPORTS_DIR=str(tmp_path))
    config = notify.load_runtime_config()
    context = {"data": {"BTC_P": "$1"}, "analytics": {"scores": {"overall": 40}, "data_quality": {}}}
    now = datetime(2026, 12, 5, 2, 56, tzinfo=ISTANBUL_TZ)
    payload = notify.build_report_payload({"terminal_report": "x"}, context, config, now)
    assert payload["schema_version"] == 4
    # Faz 8: walk-forward için tam model çıktısı arşive yazılır; eksik değer None (P1).
    assert payload["model"]["overall"] == 40
    assert payload["model"]["inputs"]["BTC_P"] == 1.0
    assert payload["model"]["verdict"] is None
    assert payload["slot"] == "2245"
    assert payload["scheduled_date"] == "2026-12-04"
    assert payload["date"] == "2026-12-04"
    assert payload["generated_at"] == now.isoformat()
    assert payload["time_label"] == "02:56"
    notify.save_report_to_disk({"terminal_report": "x"}, context, config, now)
    assert (tmp_path / "archive" / "2026-12-04_2245.json").exists()


def test_save_report_writes_github_output(monkeypatch, tmp_path):
    out = tmp_path / "gh_output"
    _set_bulletin_env(monkeypatch, SA_REPORTS_DIR=str(tmp_path / "reports"), GITHUB_OUTPUT=str(out))
    config = notify.load_runtime_config()
    context = {"data": {}, "analytics": {"scores": {}, "data_quality": {}}}
    notify.save_report_to_disk({}, context, config, datetime(2026, 12, 5, 2, 56, tzinfo=ISTANBUL_TZ))
    assert out.read_text(encoding="utf-8").splitlines() == ["slot=2245", "scheduled_date=2026-12-04"]


def test_empty_bulletin_is_notified_once(monkeypatch):
    sent = []
    monkeypatch.setattr(notify, "send_telegram_text", lambda t, c, text, prefer_markdown=True: sent.append(text))
    with pytest.raises(RuntimeError) as info:
        notify.send_daily_bulletin(FAKE_TOKEN, "chat", "*Ozet*", "")
    _set_bulletin_env(monkeypatch)
    notify.notify_failure(info.value)
    assert len(sent) == 1


def test_list_archive_reports_includes_model(tmp_path):
    from services.reports import clear_read_cache, list_archive_reports

    archive = tmp_path / "archive"
    archive.mkdir()
    record = {"generated_at": "2026-12-07T22:45:00+03:00", "model": {"overall": 55, "verdict": "SELECTIVE"}}
    (archive / "2026-12-07_2245.json").write_text(__import__("json").dumps(record), encoding="utf-8")
    clear_read_cache()
    rows = list_archive_reports(reports_dir=tmp_path)
    assert rows[0]["model"] == {"overall": 55, "verdict": "SELECTIVE"}
