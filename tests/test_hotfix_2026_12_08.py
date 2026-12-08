"""Canlı ekran düzeltmeleri (2026-12-08): rejim şeridi, TOTAL türetimi, sahte FX FAIL, tablo başlığı hizası."""

from __future__ import annotations

import json
from datetime import date

import pytest

from services import market_data as md
from services import reports
from services.http_utils import FetchError, FetchResponse
from ui.components import build_data_table_card_html as data_card_html
from ui.overview import sparkline_svg
from ui.theme import TERMINAL_CSS

PH = md.PLACEHOLDER

# ── Rejim şeridi ─────────────────────────────────────────────────────────────


def _archive(tmp_path, days: dict[str, str]):
    archive = tmp_path / "archive"
    archive.mkdir()
    for day, score in days.items():
        (archive / f"{day}_2245.json").write_text(json.dumps({"regime": {"score": score}}), encoding="utf-8")


def test_history_window_ends_yesterday_until_today_is_archived(tmp_path):
    _archive(tmp_path, {"2026-12-06": "30", "2026-12-07": "38"})
    history = reports.load_regime_history(days=3, today=date(2026, 12, 8), reports_dir=tmp_path)
    # Akşam bülteni henüz koşmadı: bugün "eksik gün" sayılmaz.
    assert history == [("2026-12-05", None), ("2026-12-06", 30), ("2026-12-07", 38)]


def test_history_window_includes_today_once_archived(tmp_path):
    _archive(tmp_path, {"2026-12-07": "38", "2026-12-08": "40"})
    history = reports.load_regime_history(days=2, today=date(2026, 12, 8), reports_dir=tmp_path)
    assert history == [("2026-12-07", 38), ("2026-12-08", 40)]


def test_sparkline_marks_gaps_without_inventing_points():
    history = [
        ("2026-11-29", 29),
        ("2026-11-30", 30),
        ("2026-12-01", None),
        ("2026-12-02", None),
        ("2026-12-03", 32),
        ("2026-12-04", 28),
    ]
    html = sparkline_svg(history)
    assert html.count("<polyline") == 2  # gerçek veri iki parça; boşluğa nokta eklenmez
    assert html.count("stroke-dasharray") == 1  # boşluk kesikli, soluk bir köprüyle gösterilir
    assert "Eksik gün: 2026-12-01, 2026-12-02" in html


def test_sparkline_without_gaps_has_no_missing_note():
    html = sparkline_svg([("2026-12-01", 10), ("2026-12-02", 20), ("2026-12-03", 15)])
    assert "stroke-dasharray" not in html and "Eksik gün" not in html


# ── TOTAL türetimi ───────────────────────────────────────────────────────────


def _mcap_env(monkeypatch, tv: dict, json_routes: dict | None = None):
    """TradingView URL'si → değer (yoksa FetchError); ayrıştırıcılar değeri olduğu gibi döndürür."""

    def fake_text(source, url, **kwargs):
        for marker, value in tv.items():
            if f"/symbols/{marker}/" in url:
                return FetchResponse(payload=value, latency_ms=1.0)
        raise FetchError(source, f"{url} down", 1.0)

    def fake_json(source, url, **kwargs):
        routes = json_routes or {}
        if source in routes:
            return FetchResponse(payload=routes[source], latency_ms=1.0)
        raise FetchError(source, f"{source} down", 1.0)

    monkeypatch.setattr(md, "safe_fetch_text", fake_text)
    monkeypatch.setattr(md, "safe_fetch_json", fake_json)
    monkeypatch.setattr(md, "parse_tradingview_market_cap", float)
    monkeypatch.setattr(md, "parse_tradingview_dominance", float)


def test_total2_total3_derived_from_tradingview_dominance(monkeypatch):
    _mcap_env(monkeypatch, {"TOTAL": 3.0e12, "BTC.D": 60.0, "ETH.D": 10.0})
    result = md.fetch_live_market_cap_segments()
    assert result["TOTAL_CAP_NUM"] == pytest.approx(3.0e12)
    assert result["TOTAL2_CAP_NUM"] == pytest.approx(1.2e12)  # TOTAL × (1 − BTC.D)
    assert result["TOTAL3_CAP_NUM"] == pytest.approx(0.9e12)  # TOTAL × (1 − BTC.D − ETH.D)
    assert result["TOTAL_CAP_SOURCE"] == "TradingView"
    entry = result["_health"]["TradingView Market Cap"]
    assert entry["ok"] is True and entry.get("partial") is True  # türetim tam başarı sayılmaz (P4)


GLOBAL = {"data": {"total_market_cap": {"usd": 2.8e12}, "market_cap_percentage": {"btc": 58.0, "eth": 11.0}}}
TOP10 = [{"market_cap": 2.0e11}] * 10


def test_partial_tradingview_without_dominance_uses_coingecko_path(monkeypatch):
    _mcap_env(monkeypatch, {"TOTAL": 3.0e12}, {"CoinGecko Global (mcap)": GLOBAL, "CoinGecko Top10": TOP10})
    result = md.fetch_live_market_cap_segments()
    # Kaynaklar karıştırılmaz (P5): dört değer de aynı yedek kaynaktan gelir.
    assert result["TOTAL_CAP_SOURCE"] == "CoinGecko fallback"
    assert result["TOTAL_CAP_NUM"] == pytest.approx(2.8e12)
    assert result["TOTAL2_CAP_NUM"] == pytest.approx(2.8e12 * 0.42)
    assert result["_health"]["CoinGecko Global (mcap)"]["ok"] is True


def test_partial_tradingview_keeps_total_when_backup_also_fails(monkeypatch):
    _mcap_env(monkeypatch, {"TOTAL": 3.0e12})
    result = md.fetch_live_market_cap_segments()
    assert result["TOTAL_CAP_NUM"] == pytest.approx(3.0e12)
    assert result["TOTAL2_CAP_NUM"] is None and result["TOTAL2_CAP"] == PH  # sahte değer yok (P1)
    assert result["_health"]["TradingView Market Cap"].get("partial") is True


# ── Yedek yalnızca eksik sembol varsa çağrılır (sahte FAIL yok, P4) ──────────


def test_fallback_not_called_when_primary_complete(monkeypatch):
    monkeypatch.setattr(md, "_tv_quote", lambda sym, now=None: {"price": 1.1, "change_pct": 0.1})
    called = []
    monkeypatch.setattr(
        md, "_history_with_latency", lambda *a, **k: called.append(a) or (_ for _ in ()).throw(RuntimeError)
    )
    data, recorder = {}, md.HealthRecorder()
    md._load_tv_with_fallback(
        data,
        recorder,
        "TradingView FX",
        list(md.YF_FX_FALLBACK),
        "yFinance FX (fallback)",
        md.YF_FX_FALLBACK,
        period="5d",
        value_template="{value:.4f}",
    )
    health = recorder.export()
    assert called == []
    assert "yFinance FX (fallback)" not in health
    assert health["TradingView FX"]["ok"] is True


def test_fallback_fetches_only_missing_symbols(monkeypatch):
    monkeypatch.setattr(
        md, "_tv_quote", lambda sym, now=None: None if "EUR" in sym else {"price": 104.0, "change_pct": 0.1}
    )
    requested = []

    def fake_group(target, recorder, source, symbols, **kwargs):
        requested.append((source, dict(symbols)))

    monkeypatch.setattr(md, "_load_yfinance_change_group", fake_group)
    data, recorder = {}, md.HealthRecorder()
    md._load_tv_with_fallback(
        data,
        recorder,
        "TradingView FX",
        list(md.YF_FX_FALLBACK),
        "yFinance FX (fallback)",
        md.YF_FX_FALLBACK,
        period="5d",
        value_template="{value:.4f}",
    )
    assert requested == [("yFinance FX (fallback)", {"EURUSD": md.YF_FX_FALLBACK["EURUSD"]})]


# ── Tablo başlığı hizası ─────────────────────────────────────────────────────


def test_value_header_aligned_with_values():
    html = data_card_html("Majors FX", [("EUR/USD", "1.0856", "-0.14%", "EURUSD")], show_delta=True)
    assert "<span>Değer</span>" in html
    css = TERMINAL_CSS
    assert ".dc-grid-head span:not(:first-child)" in css
    rule = css.split(".dc-grid-head span:not(:first-child)", 1)[1].split("}", 1)[0]
    assert "text-align: right" in rule


def test_index_extras_still_loaded_from_yfinance(monkeypatch):
    """DOW/FTSE/VIX TradingView grubunda yok; TV tam gelse de yFinance'ten istenmeye devam eder."""
    monkeypatch.setattr(md, "_tv_quote", lambda sym, now=None: {"price": 100.0, "change_pct": 0.1})
    requested = []
    monkeypatch.setattr(
        md,
        "_load_yfinance_change_group",
        lambda target, recorder, source, symbols, **kw: requested.append(set(symbols)),
    )
    md._load_tv_with_fallback(
        {},
        md.HealthRecorder(),
        "TradingView Indices",
        ["SP500", "NASDAQ", "DAX", "NIKKEI", "HSI", "SHCOMP", "BIST100"],
        "yFinance Indices (fallback)",
        md.YF_INDEX_FALLBACK,
        period="10d",
        value_template="{value:,.2f}",
    )
    assert requested == [{"DOW", "FTSE", "VIX"}]
