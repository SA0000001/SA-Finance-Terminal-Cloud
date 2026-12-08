"""Faz 6 (KN-6, K11, Y-10): AI rapor bayrakları korunur ve kullanıcıya görünür.

- Tek normalize fonksiyonu (``services.ai_service.normalize_report_payload``); UI ve notify onu kullanır.
- Şablon (fallback) metin ve doğrulama uyarıları hem canlı hem önbellekteki panelde görünür.
- ``TypeError`` ikinci bir (ücretli) LLM çağrısına yol açmaz.
- 24 saatten eski önbellek raporu uyarı taşır.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import notify
import services.market_data as market_data_module
from domain.analytics import build_analytics_payload
from prompts.strategy_report import build_strategy_report_prompt
from services import ai_service
from services.ai_service import FALLBACK_HEADER, normalize_report_payload
from tests.test_audit_regressions import BASE
from ui.report_flags import (
    STALE_REPORT_HOURS,
    TEMPLATE_BADGE,
    report_flag_notices,
    report_flags_html,
)

APP_PATH = str(Path(__file__).resolve().parents[1] / "app.py")
NOW = datetime(2026, 12, 8, 20, 0, tzinfo=timezone.utc)


def _ctx() -> dict:
    data = dict(BASE)
    return {"data": data, "brief": {}, "analytics": build_analytics_payload(dict(data))}


# ── Tek normalize fonksiyonu ─────────────────────────────────────────────────


def test_normalize_keeps_flags():
    ctx = _ctx()
    raw = {
        "terminal_report": "Gercek AI metni.",
        "x_lead": "",
        "x_thread": "1/5 ...",
        "raw": "<terminal_report>Gercek AI metni.</terminal_report>",
        "fallback_used": True,
        "fallback_reason": "missing_tag",
        "missing_tags": ["x_lead"],
        "validation_warnings": ["AI raporu ETF akisini pozitif anlatiyor, veri negatif."],
    }
    out = normalize_report_payload(raw, data=ctx["data"], brief=ctx["brief"], analytics=ctx["analytics"])
    assert out["fallback_used"] is True
    assert out["fallback_reason"] == "missing_tag"
    assert out["missing_tags"] == ["x_lead"]
    assert out["validation_warnings"] == raw["validation_warnings"]
    # Eksik bölüm şablonla doldurulur; gerçek AI metnine şablon başlığı eklenmez.
    assert out["x_lead"]
    assert out["terminal_report"] == "Gercek AI metni."


def test_normalize_non_dict_is_template_with_header():
    ctx = _ctx()
    out = normalize_report_payload(None, data=ctx["data"], brief=ctx["brief"], analytics=ctx["analytics"])
    assert out["fallback_used"] is True
    assert out["fallback_reason"] == "ai_error"
    assert out["terminal_report"].startswith(FALLBACK_HEADER)
    assert out["x_lead"] and out["x_thread"]
    assert out["validation_warnings"] == []


def test_normalize_clean_report_has_no_flags():
    ctx = _ctx()
    raw = {"terminal_report": "a", "x_lead": "b", "x_thread": "c", "fallback_used": False}
    out = normalize_report_payload(raw, data=ctx["data"], brief=ctx["brief"], analytics=ctx["analytics"])
    assert out["fallback_used"] is False and out["fallback_reason"] is None
    assert FALLBACK_HEADER not in out["terminal_report"]


def test_notify_uses_single_normalizer():
    assert notify.normalize_report_payload is normalize_report_payload


def test_app_has_no_private_normalizer():
    source = Path(APP_PATH).read_text(encoding="utf-8")
    assert "_normalize_bulten_result" not in source
    assert "_fallback_bulten_payload" not in source
    assert "normalize_report_payload" in source


# ── TypeError ikinci çağrı yapmaz ────────────────────────────────────────────


class _CountingClient:
    def __init__(self, exc: Exception):
        self.calls = 0
        self._exc = exc
        self.chat = self
        self.completions = self

    def create(self, **kwargs):
        self.calls += 1
        raise self._exc


def test_no_second_llm_call_on_typeerror():
    """UI'deki TypeError → eski imzayla yeniden deneme yolu kaldırıldı (ikinci ücretli çağrı yok)."""
    source = Path(APP_PATH).read_text(encoding="utf-8")
    assert "_call_strategy_report" not in source
    assert "except TypeError" not in source
    ctx = _ctx()
    client = _CountingClient(TypeError("beklenmeyen sözleşme"))
    with pytest.raises(TypeError):
        ai_service.generate_strategy_report(
            client, ctx["data"], brief={}, analytics=ctx["analytics"], alerts=[], health_summary={}, depth="Orta"
        )
    assert client.calls == 1


def test_generate_strategy_report_single_call_on_error():
    ctx = _ctx()
    client = _CountingClient(TypeError("x"))
    with pytest.raises(TypeError):
        ai_service.generate_strategy_report(client, ctx["data"], {}, ctx["analytics"], [], {})
    assert client.calls == 1


# ── Bayrak bildirimleri ──────────────────────────────────────────────────────


def test_template_badge_and_warnings_rendered():
    report = {
        "fallback_used": True,
        "fallback_reason": "ai_error",
        "validation_warnings": ["Uyari A", "Uyari B"],
        "generated_at": NOW.isoformat(),
    }
    html = report_flags_html(report, now=NOW)
    assert TEMPLATE_BADGE in html
    assert "Uyari A" in html and "Uyari B" in html


def test_clean_report_has_no_notices():
    report = {"fallback_used": False, "validation_warnings": [], "generated_at": NOW.isoformat()}
    assert report_flag_notices(report, now=NOW) == []


def test_stale_cached_report_warning():
    old = NOW - timedelta(hours=STALE_REPORT_HOURS + 1)
    report = {"fallback_used": False, "validation_warnings": [], "generated_at": old.isoformat()}
    notices = report_flag_notices(report, now=NOW, check_age=True)
    assert any("saat önce" in text for _, text in notices)
    # Arşiv görünümünde yaş uyarısı verilmez (geçmiş rapor doğası gereği eski).
    assert report_flag_notices(report, now=NOW, check_age=False) == []
    fresh = dict(report, generated_at=(NOW - timedelta(hours=2)).isoformat())
    assert report_flag_notices(fresh, now=NOW, check_age=True) == []


def test_legacy_report_timestamp_field():
    old = NOW - timedelta(hours=30)
    report = {"timestamp": old.isoformat()}  # şema 2: generated_at yok
    assert report_flag_notices(report, now=NOW, check_age=True)


# ── Önbellekteki panel (uçtan uca, ağ yok) ───────────────────────────────────


def _write_latest(reports_dir: Path, **flags) -> None:
    now = datetime.now(timezone.utc)
    payload = {
        "slot": "2245",
        "scheduled_date": now.date().isoformat(),
        "generated_at": now.isoformat(),
        "timestamp": now.isoformat(),
        "date": now.date().isoformat(),
        "time_label": "22:45",
        "schema_version": 3,
        "regime": {"overlay": "Defensive", "score": "33"},
        "market": {"btc_price": "$1", "btc_change": "+1%"},
        "report": {"terminal_report": "### Baslik\nMetin", "x_lead": "lead", "x_thread": "1/5"},
        "fallback_used": False,
        "fallback_reason": None,
        "validation_warnings": [],
    }
    payload.update(flags)
    for slot in ("1630", "2245"):
        (reports_dir / f"latest_{slot}.json").write_text(json.dumps(dict(payload, slot=slot)), encoding="utf-8")


def _run_app(monkeypatch) -> AppTest:
    def _fake_load(fred_api_key=""):
        data = dict(BASE)
        data["_health"] = {}
        return data

    def _no_onchain(force_refresh: bool = False):
        raise RuntimeError("on-chain test taslağı")

    import ui.onchain_tab

    monkeypatch.setattr(market_data_module, "load_terminal_data", _fake_load)
    monkeypatch.setattr(ui.onchain_tab, "_load_and_compute", _no_onchain)
    monkeypatch.delenv("APP_PASSWORD", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    at = AppTest.from_file(APP_PATH, default_timeout=60)
    at.secrets["APP_PASSWORD"] = "parola"
    at.run()
    at.text_input[0].input("parola").run()
    at.session_state["onboarding_done"] = True
    at.run()
    assert not at.exception, at.exception
    return at


def _page_text(at) -> str:
    parts = [str(m.value) for m in at.markdown]
    parts += [str(w.value) for w in at.warning] + [str(i.value) for i in at.info]
    return "\n".join(parts)


def test_cached_panel_shows_template_badge(monkeypatch):
    import os

    reports_dir = Path(os.environ["SA_REPORTS_DIR"])
    _write_latest(
        reports_dir,
        fallback_used=True,
        fallback_reason="missing_tag",
        validation_warnings=["AI raporu ETF akisini pozitif anlatiyor, veri negatif."],
    )
    text = _page_text(_run_app(monkeypatch))
    assert TEMPLATE_BADGE in text
    assert "AI raporu ETF akisini pozitif anlatiyor" in text


def test_cached_panel_clean_report_has_no_badge(monkeypatch):
    import os

    _write_latest(Path(os.environ["SA_REPORTS_DIR"]))
    assert TEMPLATE_BADGE not in _page_text(_run_app(monkeypatch))


# ── Prompt etiketi (O-14) ────────────────────────────────────────────────────


def test_prompt_has_no_delta7g_label():
    ctx = _ctx()
    prompt = build_strategy_report_prompt(ctx["data"], {}, ctx["analytics"])
    assert "delta7g" not in prompt
    assert "günlük trend" in prompt


def test_onboarding_tip_is_not_advice():
    source = Path(APP_PATH).read_text(encoding="utf-8")
    assert "skor seni yönlendirir" not in source
    assert "yatırım tavsiyesi değildir" in source


def test_ui_typeerror_single_call_and_visible_error(monkeypatch):
    """Butona basıldığında TypeError tek çağrıda kalır, sayfa çökmez, hata görünür."""
    client = _CountingClient(TypeError("beklenmeyen sözleşme"))

    def _fake_load(fred_api_key=""):
        data = dict(BASE)
        data["_health"] = {}
        return data

    def _no_onchain(force_refresh: bool = False):
        raise RuntimeError("on-chain test taslağı")

    import ui.onchain_tab

    monkeypatch.setattr(market_data_module, "load_terminal_data", _fake_load)
    monkeypatch.setattr(ui.onchain_tab, "_load_and_compute", _no_onchain)
    monkeypatch.setattr(ai_service, "build_openrouter_client", lambda api_key: client)
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-anahtari")
    monkeypatch.delenv("APP_PASSWORD", raising=False)
    at = AppTest.from_file(APP_PATH, default_timeout=60)
    at.secrets["APP_PASSWORD"] = "parola"
    at.run()
    at.text_input[0].input("parola").run()
    at.session_state["onboarding_done"] = True
    at.run()
    button = next(b for b in at.button if b.label == "Makro Bülten Oluştur")
    button.click().run()
    assert not at.exception, at.exception
    assert client.calls == 1
    assert any("TypeError" in str(e.value) and "Yeniden deneme yapılmadı" in str(e.value) for e in at.error)


def test_notify_ai_error_is_logged_not_printed(monkeypatch, caplog):
    """Faz 6 denetimi D-1 (Faz 7): istisna stdout'a basılıp yutulmaz; maskelenmiş olarak loglanır (P12)."""
    import logging

    ctx = _ctx()
    ctx.update(alerts=[], health_summary={})

    def _boom(*args, **kwargs):
        raise RuntimeError("upstream down: https://api.example.com/v1?api_key=SECRET123")

    monkeypatch.setattr(notify, "generate_strategy_report", _boom)
    config = notify.RuntimeConfig(
        openrouter_api_key="k",
        telegram_token="t",
        telegram_chat_id="c",
        fred_api_key="",
        report_depth="Orta",
        openrouter_model="m",
        slot="2245",
    )
    with caplog.at_level(logging.WARNING, logger="sa_finance_terminal.notify"):
        report, fallback = notify.generate_bulletin_report(object(), ctx, config)
    assert fallback is True and report["fallback_reason"] == "ai_error"
    messages = " ".join(record.getMessage() for record in caplog.records)
    assert "RuntimeError" in messages
    assert "SECRET123" not in messages
    assert report.get("ai_error_type") == "RuntimeError"
