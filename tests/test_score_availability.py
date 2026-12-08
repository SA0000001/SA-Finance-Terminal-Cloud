"""Faz 4 — skor motoru kullanılabilirlik kapısı (KN-1, K8, K9, O-15, O-16).

Senaryolar denetimdeki T1/T2/T3/T6 ile aynıdır (audit/AUDIT-2026-12-07.md).
"""

import copy
from datetime import date

import numpy as np
import pandas as pd

from domain import analytics as A
from domain import onchain_analytics as O
from domain.market_brief import build_market_brief
from services.ai_service import _etf_flow_tone, _validate_report_against_data
from services.onchain_data import ONCHAIN_MAX_DATA_AGE_DAYS, score_as_of_stale
from tests.test_audit_regressions import BASE


def _factor(scores, key):
    return next(f for f in scores["factors"] if f["key"] == key)


def test_participation_unavailable_below_min_coverage():
    data = copy.deepcopy(BASE)
    for key in ["TOTAL_CAP", "TOTAL2_CAP", "TOTAL3_CAP", "OTHERS_CAP", "Total_Stable_Num", "STABLE_C_D"] + [
        f"{s}_C" for s in A.ALT_BREADTH_SYMBOLS
    ]:
        data.pop(key, None)
    participation = _factor(A.build_regime_scores(data), "participation")
    assert participation["coverage"] < A.MIN_FACTOR_COVERAGE
    assert participation["available"] is False
    assert participation["state"] == "Veri yetersiz"


def test_participation_available_with_full_data():
    participation = _factor(A.build_regime_scores(copy.deepcopy(BASE)), "participation")
    assert participation["available"] is True


def _crypto_region(data):
    roo = A.build_risk_on_off(data)
    return roo, next(r for r in roo["regions"] if r["name"] == "CRYPTO")


def test_eth_proxy_not_counted_as_coverage():
    data = copy.deepcopy(BASE)
    data.pop("ETH_C")
    data["BTC_C"] = "-6.0%"
    roo, crypto = _crypto_region(data)
    assert crypto["coverage"] == "1/2"
    assert crypto["coverage_quality"] != "FULL"
    # Skor yalnızca gözlenen BTC'den: vekil skoru değiştirmez.
    assert crypto["score"] == round(A._weighted_change_score([-6.0], [0.55], ["BTC_C"]), 1)
    eth = next(a for a in crypto["assets"] if a["key"] == "ETH_C")
    assert eth["estimated"] is True and eth["value"] is not None  # yalnızca "≈ tahmini" gösterim

    full = copy.deepcopy(BASE)
    full["BTC_C"] = "-6.0%"
    full_roo, _ = _crypto_region(full)
    assert int(roo["coverage"].split("/")[1]) == int(full_roo["coverage"].split("/")[1])
    assert int(roo["coverage"].split("/")[0]) == int(full_roo["coverage"].split("/")[0]) - 1


def test_eth_proxy_not_in_strict_score():
    data = copy.deepcopy(BASE)
    data.pop("ETH_C")
    roo, crypto = _crypto_region(data)
    without_crypto = copy.deepcopy(BASE)
    without_crypto.pop("ETH_C")
    without_crypto.pop("BTC_C")
    roo_none, _ = _crypto_region(without_crypto)
    assert crypto["coverage_score"] < 95
    assert roo["strict_score"] == roo_none["strict_score"]


def test_breadth_fallback_does_not_raise_score():
    data = copy.deepcopy(BASE)
    with_stable = A._build_crypto_breadth_factor(copy.deepcopy(data))
    data.pop("Total_Stable_Num", None)
    data.pop("STABLE_C_D", None)
    data.pop("Total_Stable", None)
    without_stable = A._build_crypto_breadth_factor(data)
    assert without_stable["score"] <= with_stable["score"]
    assert without_stable["coverage"] <= with_stable["coverage"]
    share = without_stable["metrics"][0]
    assert share["score"] is None or not A._available(share)  # stable dahil yedek oran skora girmez (K9)


def _onchain_frame():
    n = 900
    t = pd.date_range("2023-01-01", periods=n, freq="D")
    rng = np.random.default_rng(0)
    price = 20000 * np.exp(np.cumsum(rng.normal(0, 0.02, n)))
    df = pd.DataFrame(
        {
            "time": t.strftime("%Y-%m-%d"),
            "PriceUSD": price,
            "CapMrktCurUSD": price * 19.5e6,
            "CapMVRVCur": np.linspace(1.2, 2.2, n),
            "SplyCur": 19.5e6,
            "IssTotUSD": 900 * price,
            "HashRate": np.linspace(3e8, 6e8, n),
            "FlowInExNtv": rng.uniform(1e4, 2e4, n),
            "FlowOutExNtv": rng.uniform(1e4, 2e4, n),
            "SplyExNtv": np.linspace(2.5e6, 2.3e6, n),
            "AdrActCnt": rng.uniform(8e5, 1e6, n),
            "TxCnt": rng.uniform(3e5, 5e5, n),
            "FeeTotNtv": rng.uniform(5, 30, n),
        }
    )
    return df, price, n


def test_onchain_stale_column_excluded_from_score():
    df, price, n = _onchain_frame()
    fresh = O.build_onchain_analytics(df.copy())
    df.loc[n - 60 :, "IssTotUSD"] = np.nan
    df.loc[n - 61, "IssTotUSD"] = 900 * price[n - 61] * 10  # Puell > 3 → −6 puan olurdu
    res = O.build_onchain_analytics(df)
    assert any("PuellMultiple" in w and "dahil edilmedi" in w for w in res.warnings)
    assert res.latest.get("PuellMultiple") is None
    assert O._score_components(res.latest, res.trends)["puell"] in (None, 0)
    assert res.coverage_pct < fresh.coverage_pct


def test_onchain_stale_flag_uses_as_of():
    today = date(2026, 12, 8)
    assert score_as_of_stale("2026-12-07", today=today) is False
    assert score_as_of_stale(f"2026-12-0{8 - ONCHAIN_MAX_DATA_AGE_DAYS - 1}", today=today) is True
    assert score_as_of_stale(None, today=today) is True


STALE_ETF = dict(BASE, ETF_FLOW_TOTAL="-900.0M $", ETF_FLOW_DATE="20 Nov 2026", _as_of="2026-12-06T12:00:00+00:00")


def test_stale_etf_not_used_in_alerts_or_fallback():
    assert A.etf_flow_if_fresh(STALE_ETF) is None
    assert A.etf_flow_if_fresh(dict(STALE_ETF, ETF_FLOW_DATE="04 Dec 2026")) == -900.0

    alerts = A.build_alerts(STALE_ETF, {"etf_flow_below": -100.0})
    assert not any("ETF" in a["title"] for a in alerts)

    tone, flow = _etf_flow_tone(STALE_ETF)
    assert flow is None and "negatif" not in tone

    assert _validate_report_against_data("ETF akisi pozitif, giris guclu.", STALE_ETF) == []

    # Brief: bayat akış yön kararını etkilemez; akış hiç yokmuş gibi davranır (metin yine tarihi gösterir).
    no_flow = {k: v for k, v in STALE_ETF.items() if k != "ETF_FLOW_TOTAL"}

    def liquidity_title(d):
        return build_market_brief(d)["liquidity"]["title"]

    assert liquidity_title(STALE_ETF) == liquidity_title(no_flow)
