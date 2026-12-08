"""Faz 7 (O-17, O-18, P-1): birincil ve yedek kaynak aynı tanımı kullanır; bar tarihleri denetlenir."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

import services.market_data as md
from services.health import HealthRecorder

NOW = datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)  # Salı


def _ts(days_ago: int) -> int:
    day = (NOW - timedelta(days=days_ago)).replace(hour=0, minute=0, second=0, microsecond=0)
    return int(day.timestamp())


# ── NASDAQ: birincil NDX, yedek de NDX (O-17) ────────────────────────────────


def test_nasdaq_fallback_is_ndx():
    assert md.TV_SYMBOL_MAP["NASDAQ"][0] == "NASDAQ:NDX"
    assert md.YF_INDEX_FALLBACK["NASDAQ"] == "^NDX"
    assert "^IXIC" not in str(md.YF_INDEX_FALLBACK)


# ── TradingView bar tekrarı ve tarih denetimi (O-18) ─────────────────────────


def test_tv_bars_deduplicated(monkeypatch):
    """Aynı ``t`` değerli iki bar değişimi bozmaz (1.49% yerine 0.49% çıkmamalı)."""
    bars = [
        {"t": _ts(1), "o": 0, "h": 0, "l": 0, "c": 100.0},
        {"t": _ts(0), "o": 0, "h": 0, "l": 0, "c": 101.0},
        {"t": _ts(0), "o": 0, "h": 0, "l": 0, "c": 101.49},  # "du" güncellemesi: aynı bar, daha yeni değer
    ]
    monkeypatch.setattr(md, "_tv_fetch_daily_bars", lambda symbol, n_bars=3: list(bars))
    quote = md._tv_quote("NASDAQ:NDX", now=NOW)
    assert quote is not None
    assert quote["price"] == pytest.approx(101.49)
    assert quote["change_pct"] == pytest.approx(1.49, abs=1e-9)


def test_tv_stale_last_bar_is_rejected(monkeypatch):
    """Son bar 3 iş gününden eskiyse değer kullanılmaz (P3)."""
    bars = [
        {"t": _ts(12), "o": 0, "h": 0, "l": 0, "c": 100.0},
        {"t": _ts(11), "o": 0, "h": 0, "l": 0, "c": 101.0},
    ]
    monkeypatch.setattr(md, "_tv_fetch_daily_bars", lambda symbol, n_bars=3: list(bars))
    assert md._tv_quote("SP:SPX", now=NOW) is None


def test_tv_weekend_gap_is_not_stale(monkeypatch):
    friday = datetime(2026, 12, 4, tzinfo=timezone.utc)
    thursday = friday - timedelta(days=1)
    bars = [
        {"t": int(thursday.timestamp()), "o": 0, "h": 0, "l": 0, "c": 100.0},
        {"t": int(friday.timestamp()), "o": 0, "h": 0, "l": 0, "c": 102.0},
    ]
    monkeypatch.setattr(md, "_tv_fetch_daily_bars", lambda symbol, n_bars=3: list(bars))
    monday = datetime(2026, 12, 7, 12, tzinfo=timezone.utc)
    quote = md._tv_quote("SP:SPX", now=monday)
    assert quote is not None and quote["change_pct"] == pytest.approx(2.0)


# ── yfinance yedeği: tekrar ayıklama ve kapanıştan kapanışa (O-17, O-18) ─────


def _history(closes: list[float], index: list[str]) -> pd.DataFrame:
    return pd.DataFrame({"Close": closes}, index=pd.to_datetime(index))


def test_yfinance_duplicate_bars_removed(monkeypatch):
    frame = _history([100.0, 101.0, 101.49], ["2026-12-07", "2026-12-08", "2026-12-08"])
    monkeypatch.setattr(md, "_history_with_latency", lambda symbol, period: (frame, 1.0))
    target: dict = {}
    md._load_yfinance_change_group(
        target, HealthRecorder(), "t", {"SP500": "^GSPC"}, period="10d", value_template="{value:,.2f}"
    )
    assert target["SP500_C"] == "1.49%"


def test_commodity_fallback_is_close_to_close(monkeypatch):
    frame = _history([100.0, 102.0], ["2026-12-07", "2026-12-08"])
    monkeypatch.setattr(md, "_history_with_latency", lambda symbol, period: (frame, 1.0))

    def _intraday(*_args, **_kwargs):  # pragma: no cover - çağrılmamalı
        raise AssertionError("emtia yedeği gün içi değişim kullanmamalı")

    monkeypatch.setattr(md, "_fetch_futures_daily_change", _intraday, raising=False)
    target: dict = {}
    md._load_yfinance_change_group(
        target,
        HealthRecorder(),
        "t",
        {"GOLD": md.YF_COMMODITY_FALLBACK["GOLD"]},
        period="5d",
        value_template="${value:,.2f}",
    )
    assert target["GOLD_C"] == "2.00%"


# ── STABLE_C_D kaynağı gerçek kaynaktan gelir (O-17) ─────────────────────────


@pytest.mark.parametrize("total_source", ["TradingView", "CoinGecko fallback"])
def test_stable_c_d_source_reflects_total_cap_source(monkeypatch, total_source):
    monkeypatch.setattr(md, "veri_motoru", lambda fred_api_key="": {"Total_Stable_Num": 200e9, "_health": {}})
    monkeypatch.setattr(md, "turev_cek", lambda: {"_health": {}})
    monkeypatch.setattr(
        md,
        "fetch_live_market_cap_segments",
        lambda: {"TOTAL_CAP_NUM": 4e12, "TOTAL_CAP_SOURCE": total_source, "_health": {}},
    )
    data = md.load_terminal_data()
    assert data["STABLE_C_D"] == "%5.00"
    assert total_source in data["STABLE_C_D_SOURCE"]


# ── Hisse F&G yedeği yeterli geçmiş çeker (P-1) ──────────────────────────────


def test_stock_fng_fallback_requests_one_year(monkeypatch):
    seen = {}
    monkeypatch.setattr(md, "_fetch_cnn_fng", lambda: None)

    def _download(symbols, **kwargs):
        seen.update(kwargs)
        raise ValueError("ağ yok")

    monkeypatch.setattr(md.yf, "download", _download)
    md._compute_stock_fng()
    assert seen.get("period") == "1y"
