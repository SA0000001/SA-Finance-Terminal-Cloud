"""Faz 5 (KN-2, K10): sunum katmanında eksik veri tek yer tutucuyla ("—") gösterilir.

Kullanılamaz bir skor hiçbir çıktıda sayı (0/100, 50/100) ya da sahte nötr ("NEUTRAL") olarak
görünmez. Tam veride çıktılar değişmez (tests/test_decision_freeze.py).
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from streamlit.testing.v1 import AppTest

import services.market_data as market_data_module
from domain import formatting
from domain.analytics import build_analytics_payload, build_risk_on_off
from domain.formatting import PLACEHOLDER, UNAVAILABLE_LABEL, fmt_score, fmt_value, is_missing
from domain.market_brief import _why
from notify import build_telegram_summary
from prompts.strategy_report import _format_stock_fng, build_strategy_report_prompt
from services.ai_service import _fallback_terminal_report, _fallback_x_thread
from services.health import data_freshness
from tests.test_audit_regressions import BASE

APP_PATH = str(Path(__file__).resolve().parents[1] / "app.py")
FAKE_SCORE = re.compile(r"(?<![\d.])(0|50)/100")
NOW = datetime(2026, 12, 8, 19, 45, tzinfo=ZoneInfo("Europe/Istanbul"))


def _empty_context() -> dict:
    return {"data": {}, "analytics": build_analytics_payload({})}


# ── Biçimlendirici (K10) ─────────────────────────────────────────────────────


def test_single_placeholder_constant():
    """Tek yer tutucu "—"; eski "-" yalnızca eksik değer olarak tanınır, negatif sayıyı yutmaz."""
    assert PLACEHOLDER == "—"
    items = ["BTC −3.20%", "BTC -3.20%", f"ETF {PLACEHOLDER}", "ETF -", "VIX 18"]
    assert _why(*items) == ["BTC −3.20%", "BTC -3.20%", "VIX 18"]
    # Bütün modüller aynı sabiti kullanır.
    import domain.analytics
    import domain.market_brief
    import domain.signals
    import services.market_data
    import ui.components

    for module in (domain.analytics, domain.market_brief, domain.signals, services.market_data, ui.components):
        assert module.PLACEHOLDER is formatting.PLACEHOLDER, module.__name__


@pytest.mark.parametrize("value", [None, "", "-", "—", "N/A", float("nan"), "  - "])
def test_is_missing(value):
    assert is_missing(value)
    assert fmt_value(value) == PLACEHOLDER


@pytest.mark.parametrize("value", [0, 0.0, -3.2, "-3.20%", "0", False])
def test_zero_and_negative_are_not_missing(value):
    assert not is_missing(value)


def test_fmt_score():
    assert fmt_score(57) == "57/100"
    assert fmt_score(57.4) == "57/100"
    assert fmt_score(0) == "0/100"
    assert fmt_score(57, available=False) == PLACEHOLDER
    assert fmt_score(None) == PLACEHOLDER
    assert fmt_score(57, suffix="") == "57"


# ── Alan düzeyi: kullanılamazken sahte sürücü / nötr üretilmez ───────────────


def test_unavailable_regime_has_no_drivers():
    scores = build_analytics_payload({})["scores"]
    assert scores["available"] is False
    assert scores["dominant_driver"] is None
    assert scores["weakest_driver"] is None
    full = build_analytics_payload(dict(BASE))["scores"]
    assert full["dominant_driver"] and full["weakest_driver"]


def test_risk_on_off_unknown_when_no_data():
    roo = build_risk_on_off({})
    assert roo["available"] is False
    assert roo["global_signal"] == "UNKNOWN"
    assert roo["strict_signal"] == "UNKNOWN"
    assert roo["global_score"] is None and roo["strict_score"] is None and roo["live_score"] is None
    for region in roo["regions"]:
        assert region["available"] is False
        assert region["score"] is None


def test_mqs_ews_unavailable_flags():
    decision = build_analytics_payload({})["decision"]
    for key in ("mqs", "ews"):
        assert decision[key]["available"] is False
        assert decision[key]["strongest"] is None and decision[key]["weakest"] is None
    full = build_analytics_payload(dict(BASE))["decision"]
    assert full["mqs"]["available"] is True and full["ews"]["available"] is True


# ── Metin çıktıları ──────────────────────────────────────────────────────────


def test_telegram_summary_no_fake_numbers():
    text = build_telegram_summary(_empty_context(), now=NOW)
    assert "50/100" not in text and "0/100" not in text
    assert "Ana surucu: Liquidity" not in text
    assert "NEUTRAL" not in text
    assert PLACEHOLDER in text


def test_fallback_report_no_fake_driver():
    ctx = _empty_context()
    report = _fallback_terminal_report(ctx["data"], {}, ctx["analytics"])
    thread = _fallback_x_thread(ctx["data"], ctx["analytics"])
    for text in (report, thread):
        assert not FAKE_SCORE.search(text), FAKE_SCORE.search(text)
    # Sürücü cümleleri sahte bir faktör adı taşımaz (kullanılamayan faktör listesi serbesttir).
    assert "ana surucusu Liquidity" not in report
    assert "zayif halka ise Liquidity" not in report
    assert "Short yalnizca Liquidity" not in report
    assert f"ana surucusu {PLACEHOLDER}" in report


def test_prompt_has_no_fake_scores_when_unavailable():
    ctx = _empty_context()
    prompt = build_strategy_report_prompt(ctx["data"], {}, ctx["analytics"])
    assert not FAKE_SCORE.search(prompt), FAKE_SCORE.search(prompt)
    assert "Dominant driver: Liquidity" not in prompt


def test_prompt_stock_fng_components_omitted_when_unknown():
    cnn = {
        "STOCK_FNG_NUM": 62,
        "STOCK_FNG": "62 (Açgözlülük)",
        "STOCK_FNG_VIX": None,
        "STOCK_FNG_MOM": None,
        "STOCK_FNG_BRD": None,
        "STOCK_FNG_SOURCE": "CNN",
    }
    text = _format_stock_fng(cnn)
    assert "62 (Açgözlülük)" in text
    assert "0/100" not in text and "None" not in text
    assert "VIX bileşeni" not in text
    # yfinance yolunda bileşenler bilinir ve basılır.
    yf = dict(cnn, STOCK_FNG_VIX=40, STOCK_FNG_MOM=70, STOCK_FNG_BRD=55, STOCK_FNG_SOURCE="yfinance")
    assert "VIX bileşeni: 40/100" in _format_stock_fng(yf)
    # Hiç veri yoksa ("—") "veri yok".
    assert "veri yok" in _format_stock_fng({"STOCK_FNG": PLACEHOLDER})


def test_stock_fng_cnn_components_are_none(monkeypatch):
    """CNN yolu bileşen döndürmez: VIX/MOM/BRD 0 değil None (P1)."""

    monkeypatch.setattr(market_data_module, "_fetch_cnn_fng", lambda: 62)
    result = market_data_module._compute_stock_fng()
    assert result["STOCK_FNG_SOURCE"] == "CNN"
    assert result["STOCK_FNG_NUM"] == 62
    assert result["STOCK_FNG_VIX"] is None
    assert result["STOCK_FNG_MOM"] is None
    assert result["STOCK_FNG_BRD"] is None


# ── Veri yaşı ────────────────────────────────────────────────────────────────


def test_data_freshness_from_health():
    now = datetime(2026, 12, 8, 16, 0, tzinfo=timezone.utc)
    fresh = {"A": {"ok": True, "last_success_at": (now - timedelta(minutes=3)).isoformat()}}
    old = {"A": {"ok": True, "last_success_at": (now - timedelta(minutes=95)).isoformat()}}
    failed = {"A": {"ok": False, "last_success_at": None}}
    assert data_freshness(fresh, now)["live"] is True
    assert data_freshness(fresh, now)["label"] == "LIVE"
    assert data_freshness(old, now)["live"] is False
    assert "95" in data_freshness(old, now)["label"]
    assert data_freshness(failed, now)["live"] is False
    assert data_freshness(failed, now)["updated"] == PLACEHOLDER
    assert data_freshness(fresh, now)["updated"] == "08.12.2026 18:57"


# ── UI (uçtan uca, ağ yok) ───────────────────────────────────────────────────


@pytest.fixture
def empty_app(monkeypatch):
    def _fake_load(fred_api_key=""):
        return {"_health": {}}

    def _no_onchain(force_refresh: bool = False):
        raise RuntimeError("on-chain test taslağı: veri yok")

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


def _rendered_html(at) -> str:
    return "\n".join(str(m.value) for m in at.markdown)


def test_ui_panels_render_placeholder_for_unavailable(empty_app):
    html = _rendered_html(empty_app)
    assert len(empty_app.tabs) >= 5
    assert "width:50%" not in html and "width: 50%" not in html
    # Rapor klasörü test sandığında boş: ekranda hiçbir skor sayısı olmamalı (fragility 100/100 dahil).
    plain = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))
    match = re.search(r"\d+\s*/\s*100", plain)
    assert match is None, plain[max(0, match.start() - 200) : match.end() + 50]
    assert f"{PLACEHOLDER} /100" not in plain
    assert "Trend 0" not in plain
    assert PLACEHOLDER in html
    assert UNAVAILABLE_LABEL in html
    assert ">NEUTRAL<" not in html
    assert ">LIVE<" not in html  # veri yok → canlı değil
    assert "Liquidity rejimi" not in html and "Dominant sürücü Liquidity" not in html


def test_ui_risk_panel_marks_eth_proxy_estimated():
    from domain.analytics import build_risk_on_off as roo_fn

    data = dict(BASE)
    data.pop("ETH_C", None)
    roo = roo_fn(data)
    changes = [a["change"] for r in roo["regions"] for a in r["assets"] if a.get("estimated")]
    assert changes and all("≈" in c and "tahmini" in c for c in changes)


def test_full_data_panels_still_show_numbers():
    payload = build_analytics_payload(json.loads(json.dumps(BASE)))
    assert fmt_score(payload["scores"]["overall"], payload["scores"]["available"]).endswith("/100")


def test_stock_fng_error_path_is_none(monkeypatch):
    """CNN ve yfinance ikisi de düşerse sayısal alanlar 0 değil None; metin "—" (P1)."""
    monkeypatch.setattr(market_data_module, "_fetch_cnn_fng", lambda: None)

    def _boom(*args, **kwargs):
        raise RuntimeError("yfinance yok")

    monkeypatch.setattr(market_data_module.yf, "download", _boom)
    result = market_data_module._compute_stock_fng()
    assert result["STOCK_FNG"] == PLACEHOLDER
    for key in ("STOCK_FNG_NUM", "STOCK_FNG_VIX", "STOCK_FNG_MOM", "STOCK_FNG_BRD"):
        assert result[key] is None, key


def test_ui_full_data_shows_live_and_scores(monkeypatch):
    """Tam ve taze veride panel sayıları ve LIVE pill'i görünür (gerileme koruması)."""
    full = json.loads(
        (Path(__file__).parent / "fixtures" / "freeze" / "analytics_inputs.json").read_text(encoding="utf-8")
    )["base_constructive"]
    fresh = datetime.now(timezone.utc).isoformat()

    def _fake_load(fred_api_key=""):
        data = dict(full)
        data["_health"] = {"Binance": {"source": "Binance", "ok": True, "fetched_at": fresh, "last_success_at": fresh}}
        return data

    def _no_onchain(force_refresh: bool = False):
        raise RuntimeError("on-chain test taslağı: veri yok")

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
    html = _rendered_html(at)
    assert ">LIVE<" in html
    assert re.search(r"\d+/100", html)
    assert "Dominant sürücü" in html
