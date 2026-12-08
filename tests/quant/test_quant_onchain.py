"""On-chain skoru metamorfik ailesi (Faz 4, P2/P3): eksik ya da bayat kolon skoru yükseltmez."""

from __future__ import annotations

import random

import numpy as np
import pytest

from domain import onchain_analytics as O
from tests.test_score_availability import _onchain_frame

LATEST_KEYS = (
    "NUPL_Est",
    "MVRV_Z_Est",
    "MayerMultiple",
    "PuellMultiple",
    "ExchangeNetFlow_Z",
    "ExchangeInflowStress",
    "ExchangeOutflowStress",
    "NetworkActivityComposite",
    "HashrateTrendProxy",
)
TREND_KEYS = ("ssr_30d_change", "exchange_reserve_ratio_30d_change", "miner_revenue_est_30d_change")
RANGES = {
    "NUPL_Est": (-0.3, 0.9),
    "MVRV_Z_Est": (-1.0, 9.0),
    "MayerMultiple": (0.5, 3.0),
    "PuellMultiple": (0.3, 4.0),
    "ExchangeNetFlow_Z": (-3.0, 3.0),
    "ExchangeInflowStress": (0.5, 3.0),
    "ExchangeOutflowStress": (0.5, 3.0),
    "NetworkActivityComposite": (-1.5, 1.5),
    "HashrateTrendProxy": (0.85, 1.15),
    "ssr_30d_change": (-15.0, 15.0),
    "exchange_reserve_ratio_30d_change": (-6.0, 6.0),
    "miner_revenue_est_30d_change": (-15.0, 15.0),
}


def _samples(count: int = 120):
    rng = random.Random(8)
    for _ in range(count):
        latest = {k: rng.uniform(*RANGES[k]) for k in LATEST_KEYS}
        trends = {k: rng.uniform(*RANGES[k]) for k in TREND_KEYS}
        yield latest, trends


@pytest.mark.parametrize("key", LATEST_KEYS + TREND_KEYS)
def test_deleting_onchain_input_does_not_raise_score(key):
    for latest, trends in _samples():
        base = O._score_from_metrics(latest, trends)
        latest2 = {k: v for k, v in latest.items() if k != key}
        trends2 = {k: v for k, v in trends.items() if k != key}
        assert O._score_from_metrics(latest2, trends2) <= base
        assert O.score_coverage_pct(latest2, trends2) <= O.score_coverage_pct(latest, trends)


def test_missing_component_points_are_band_minimums():
    """MISSING_COMPONENT_POINTS her bileşenin alabileceği en düşük puana eşittir (eşik kayması koruması)."""
    minimums: dict[str, float] = {}
    for latest, trends in _samples(600):
        for key, value in O._score_components(latest, trends).items():
            minimums[key] = min(minimums.get(key, value), value)
    assert minimums == pytest.approx(O.MISSING_COMPONENT_POINTS)


@pytest.mark.parametrize(
    "column",
    ["CapMVRVCur", "IssTotUSD", "HashRate", "FlowInExNtv", "FlowOutExNtv", "SplyExNtv", "AdrActCnt", "TxCnt"],
)
def test_stale_onchain_column_does_not_raise_score(column):
    df, _, n = _onchain_frame()
    fresh = O.build_onchain_analytics(df.copy())
    lag = O._MAX_COLUMN_LAG_DAYS + 1  # yaş sınırı + 1 gün
    df.loc[n - lag :, column] = np.nan
    stale = O.build_onchain_analytics(df)
    assert stale.coverage_pct <= fresh.coverage_pct
    assert stale.score is None or (fresh.score is not None and stale.score <= fresh.score)
