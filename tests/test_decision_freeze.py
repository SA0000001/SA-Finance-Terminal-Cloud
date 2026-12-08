"""Karar mantığı donma testi (plan D4 / K16).

Tam ve güncel veriyle (her faktör %100 kapsam, bayat veya tahmini girdi yok) skorlar,
faktörler, MQS/EWS/fragility, karar ve Risk On/Off çıktısı kayıtlı değerlerle birebir
aynı kalmalıdır. Eksik/bayat veri düzeltmeleri bu testte iz bırakmamalıdır.

Kayıtlı değerler yalnızca kullanıcı onayıyla (Faz 8 kalibrasyonu) yeniden yazılır:
    SA_RECORD_FREEZE=1 python -m pytest tests/test_decision_freeze.py
"""

from __future__ import annotations

import json
import math
import os
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import domain.analytics as analytics_module
from domain.analytics import build_analytics_payload
from domain.onchain_analytics import build_onchain_analytics

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "freeze"
INPUTS_PATH = FIXTURE_DIR / "analytics_inputs.json"
EXPECTED_PATH = FIXTURE_DIR / "expected.json"
RECORD = os.getenv("SA_RECORD_FREEZE") == "1"

# ETF akış yaşı hesabı "bugün"e bağlı; fikstürdeki 03 Dec 2026 akışı bu saatte taze (T+1).
FROZEN_NOW = datetime(2026, 12, 4, 15, 0, tzinfo=timezone.utc)

ONCHAIN_LATEST_KEYS = (
    "CapMVRVCur",
    "NUPL_Est",
    "MVRV_Z_Est",
    "MayerMultiple",
    "PuellMultiple",
    "StablecoinSupplyRatio",
    "ExchangeNetFlow_Z",
    "ExchangeReserveRatio",
    "ExchangeInflowStress",
    "ExchangeOutflowStress",
    "NetworkActivityComposite",
    "HashrateTrendProxy",
)


class _FrozenDateTime(datetime):
    @classmethod
    def now(cls, tz=None):
        return FROZEN_NOW if tz is None else FROZEN_NOW.astimezone(tz)


@pytest.fixture(autouse=True)
def _frozen_clock(monkeypatch):
    monkeypatch.setattr(analytics_module, "datetime", _FrozenDateTime)


def _r(value):
    """Platformlar arası kararlı karşılaştırma için float'ları yuvarlar."""
    if isinstance(value, float):
        if math.isnan(value):
            return "nan"
        return round(value, 6)
    return value


def _analytics_snapshot(payload: dict) -> dict:
    scores = payload["scores"]
    decision = payload["decision"]
    risk = payload["risk_on_off"]
    return {
        "overall": scores["overall"],
        "available": scores["available"],
        "base_score": _r(scores["base_score"]),
        "penalty": _r(scores["penalty"]),
        "regime_band": scores["regime_band"],
        "overlay": scores["overlay"],
        "bias": scores["bias"],
        "dominant_driver": scores["dominant_driver"],
        "weakest_driver": scores["weakest_driver"],
        "fragility": scores["fragility"]["score"],
        "factors": [
            {
                "key": factor["key"],
                "score": factor["score"],
                "available": factor["available"],
                "coverage": _r(factor["coverage"]),
                "contribution_raw": _r(factor["contribution_raw"]),
            }
            for factor in scores["factors"]
        ],
        "participation_subfactors": {name: sub["score"] for name, sub in scores["participation"]["subfactors"].items()},
        "verdict": decision["verdict"]["verdict_en"],
        "mqs": decision["mqs"]["score"],
        "mqs_components": [(c["key"], c["score"]) for c in decision["mqs"]["components"]],
        "ews": decision["ews"]["score"],
        "ews_components": [(c["key"], c["score"]) for c in decision["ews"]["components"]],
        "risk_on_off": {
            "global_score": _r(risk["global_score"]),
            "global_signal": risk["global_signal"],
            "strict_score": _r(risk["strict_score"]),
            "strict_signal": risk["strict_signal"],
            "live_score": _r(risk["live_score"]),
            "phase": risk["phase"],
            "side_bias": risk["side_bias"],
            "confidence_score": _r(risk["confidence_score"]),
            "regions": [(reg["name"], _r(reg["score"]), reg["signal"]) for reg in risk["regions"]],
        },
        "data_quality": payload["data_quality"]["level"],
    }


def _onchain_frame(n: int = 400) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Belirlenimci, tam kolonlu ve güncel (son gün 2026-12-03) BTC + stablecoin verisi."""
    dates = pd.date_range(end="2026-12-03", periods=n, freq="D").strftime("%Y-%m-%d")
    price = 30_000 + np.linspace(0, 20_000, n)
    btc = pd.DataFrame(
        {
            "time": dates,
            "PriceUSD": price,
            "CapMrktCurUSD": price * 19_000_000,
            "CapMVRVCur": 1.5 + np.sin(np.linspace(0, 2 * math.pi, n)) * 0.3,
            "SplyCur": np.full(n, 19_000_000.0),
            "IssTotUSD": np.full(n, 9_000_000.0),
            "FeeTotNtv": np.full(n, 50.0),
            "FlowInExNtv": np.random.default_rng(42).uniform(500, 2000, n),
            "FlowOutExNtv": np.random.default_rng(43).uniform(500, 2000, n),
            "SplyExNtv": np.full(n, 2_500_000.0),
            "AdrActCnt": np.random.default_rng(44).integers(800_000, 1_200_000, n).astype(float),
            "TxCnt": np.random.default_rng(45).integers(200_000, 400_000, n).astype(float),
            "TxTfrCnt": np.random.default_rng(46).integers(100_000, 300_000, n).astype(float),
            "HashRate": np.linspace(100e18, 500e18, n),
            "AdrBalCnt": np.full(n, 50_000_000.0),
            "ROI30d": np.full(n, 0.05),
            "ROI1yr": np.full(n, 0.80),
            "volume_reported_spot_usd_1d": np.full(n, 20e9),
        }
    )
    usdt = pd.DataFrame({"time": dates, "CapMrktCurUSD": np.linspace(80e9, 120e9, n)})
    usdc = pd.DataFrame({"time": dates, "CapMrktCurUSD": np.linspace(30e9, 45e9, n)})
    return btc, usdt, usdc


def _onchain_snapshot() -> dict:
    result = build_onchain_analytics(*_onchain_frame())
    return {
        "score": result.score,
        "regime": result.regime,
        "coverage_pct": _r(result.coverage_pct),
        "as_of_date": result.as_of_date,
        "latest": {key: _r(result.latest.get(key)) for key in ONCHAIN_LATEST_KEYS},
    }


def _current_snapshot() -> dict:
    inputs = json.loads(INPUTS_PATH.read_text(encoding="utf-8"))
    return {
        "analytics": {name: _analytics_snapshot(build_analytics_payload(dict(data))) for name, data in inputs.items()},
        "onchain": _onchain_snapshot(),
    }


def _normalize(obj):
    """JSON gidiş-dönüşünde tuple → list dönüşümünü eşitler."""
    return json.loads(json.dumps(obj, ensure_ascii=False))


def test_freeze_inputs_are_full_and_fresh():
    """Fikstürler gerçekten tam veri olmalı; aksi halde eksik-veri düzeltmeleri donmayı yanlışlıkla bozar."""
    inputs = json.loads(INPUTS_PATH.read_text(encoding="utf-8"))
    for name, data in inputs.items():
        payload = build_analytics_payload(dict(data))
        for factor in payload["scores"]["factors"]:
            assert factor["available"], (name, factor["key"])
            assert factor["coverage"] == 1.0, (name, factor["key"], factor["coverage"])
        assert payload["risk_on_off"]["coverage"] == "14/14", name
        assert not any("stale" in w.lower() or "excluded" in w.lower() for w in payload["validation_warnings"]), (
            name,
            payload["validation_warnings"],
        )
    onchain = build_onchain_analytics(*_onchain_frame())
    assert onchain.coverage_pct == 100.0, onchain.coverage_pct


def test_freeze_covers_every_verdict_class():
    expected = json.loads(EXPECTED_PATH.read_text(encoding="utf-8"))
    verdicts = {snap["verdict"] for snap in expected["analytics"].values()}
    assert {"GO", "SELECTIVE", "NO TRADE"} <= verdicts


def test_decision_logic_is_frozen_on_full_data():
    current = _normalize(_current_snapshot())
    if RECORD:
        EXPECTED_PATH.write_text(json.dumps(current, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        pytest.skip("Altın değerler yeniden kaydedildi (SA_RECORD_FREEZE=1).")
    expected = json.loads(EXPECTED_PATH.read_text(encoding="utf-8"))
    for name in expected["analytics"]:
        assert current["analytics"].get(name) == expected["analytics"][name], f"Donma ihlali: {name}"
    assert set(current["analytics"]) == set(expected["analytics"])
    assert current["onchain"] == expected["onchain"], "Donma ihlali: on-chain"
