"""Denetim raporundaki (SA_Finance_Terminal_Denetim_Raporu.md) bulgular için regresyon testleri.

Her test, ilgili bulgu kimliğini (SA-xx) adında taşır. Beklenen değerler uygulama çıktısından
değil, raporda gerekçelendirilen bağımsız finansal/mantıksal beklentilerden türetilmiştir.
"""

import copy
import math

import pytest

from domain import analytics as A
from domain.parsers import parse_number
from domain.thresholds import VERDICT_GO, VERDICT_HARD_NO
from services.market_data import ETF_FLOW_COLUMNS, parse_latest_etf_flow_row

BASE = {
    "ETF_FLOW_TOTAL": "+150.0M $",
    "DXY": "100.00",
    "DXY_C": "0.00%",
    "US10Y": "4.20",
    "US10Y_C": "0.00%",
    "STABLE_C_D": "%9.50",
    "USDT_D": "%5.50",
    "VIX": "18.0",
    "VIX_C": "0.00%",
    "BTC_C": "1.20%",
    "BTC_7D": "4.00%",
    "ETH_C": "1.10%",
    "SOL_C": "1.60%",
    "BNB_C": "0.90%",
    "XRP_C": "1.30%",
    "ADA_C": "0.70%",
    "FR": "%0.0100",
    "LS_Ratio": "1.03",
    "Taker": "1.04",
    "OI": "28,000.00 BTC",
    "TOTAL_CAP": "$2.50T",
    "TOTAL2_CAP": "$1.00T",
    "TOTAL3_CAP": "$725.0B",
    "OTHERS_CAP": "$180.0B",
    "Total_Stable_Num": 280_000_000_000,
    "Dom": "%55.00",
    "ETH_Dom": "%16.0",
    "SPY_C": "0.80%",
    "RSP_C": "0.70%",
    "IWM_C": "0.60%",
    "QQQ_C": "0.90%",
    "XLK_C": "0.80%",
    "XLF_C": "0.60%",
    "XLI_C": "0.50%",
    "XLE_C": "0.30%",
    "XLY_C": "0.70%",
    "SP500_C": "0.80%",
    "NASDAQ_C": "0.90%",
    "DAX_C": "0.50%",
    "FTSE_C": "0.40%",
    "NIKKEI_C": "0.60%",
    "HSI_C": "0.50%",
    "SHCOMP_C": "0.40%",
    "GOLD_C": "-0.20%",
    "OIL_C": "0.10%",
    "ORDERBOOK_SIGNAL": "Seviyeler karisik",
}


def _payload(data):
    return A.build_analytics_payload(copy.deepcopy(data))


def _factor(scores, key):
    return next(f for f in scores["factors"] if f["key"] == key)


def _metric(factor, label):
    return next(m for m in factor["metrics"] if m["label"] == label)


# ── P0 ─────────────────────────────────────────────────────────────────────────


def test_sa01_empty_payload_is_unavailable_not_a_trade_verdict():
    payload = _payload({})
    assert payload["decision"]["verdict"]["verdict_en"] == "UNAVAILABLE"
    assert payload["scores"]["available"] is False
    assert payload["scores"]["regime_band"] == A.UNAVAILABLE_BAND
    assert payload["data_quality"]["level"] == "critical"
    assert any(alert["code"] == "REGIME_UNAVAILABLE" for alert in payload["observability_alerts"])


def test_sa02_removing_any_input_never_increases_regime_confidence():
    full = _payload(BASE)["scores"]["confidence"]
    for key in BASE:
        reduced = {k: v for k, v in BASE.items() if k != key}
        conf = _payload(reduced)["scores"]["confidence"]
        assert conf <= full, f"dropping {key} raised confidence {full} -> {conf}"


def test_sa02_removing_breadth_block_does_not_raise_confidence():
    breadth_keys = ("SPY_C", "RSP_C", "IWM_C", "QQQ_C", "XLK_C", "XLF_C", "XLI_C", "XLE_C", "XLY_C")
    reduced = {k: v for k, v in BASE.items() if k not in breadth_keys}
    assert _payload(reduced)["scores"]["confidence"] <= _payload(BASE)["scores"]["confidence"]


# ── P1 ─────────────────────────────────────────────────────────────────────────


def test_sa05_macro_shock_cannot_produce_go_when_global_is_risk_off():
    data = dict(BASE)
    data.update(
        {
            "VIX_C": "+9.00%",
            "DXY_C": "+1.80%",
            "US10Y_C": "+2.20%",
            "SP500_C": "-2.40%",
            "NASDAQ_C": "-3.20%",
            "DAX_C": "-1.80%",
            "FTSE_C": "-1.20%",
            "NIKKEI_C": "-2.10%",
            "HSI_C": "-2.50%",
            "SHCOMP_C": "-1.90%",
            "GOLD_C": "+1.30%",
            "OIL_C": "+1.40%",
        }
    )
    payload = _payload(data)
    assert payload["risk_on_off"]["global_signal"] == "RISK OFF"
    assert payload["decision"]["verdict"]["verdict_en"] != "GO"


def test_sa05_verdict_gate_downgrades_go_under_global_risk_off():
    scores = {"fragility": {"score": 20}, "overall": 70, "available": True}
    verdict = A._build_verdict({"score": 70}, {"score": 70}, scores, risk_on_off={"global_signal": "RISK OFF"})
    assert verdict["verdict_en"] == "SELECTIVE"
    assert verdict["risk_off_gate"] is True
    assert any(t["code"] == "RISK_OFF_GATE" for t in verdict["triggers"])


def test_sa06_explainability_codes_match_verdict_thresholds():
    # Raporun örneği: MQS 62, EWS 38, Fragility 70, Overall 32 → SELECTIVE ve HARD_NO kodu olmamalı.
    scores = {"fragility": {"score": 70}, "overall": 32, "available": True}
    verdict = A._build_verdict({"score": 62}, {"score": 38}, scores)
    assert verdict["verdict_en"] == "SELECTIVE"
    assert not [t for t in verdict["triggers"] if t["code"].endswith("HARD_NO")]
    # Eşik sınırları tek kaynaktan
    edge = A._build_verdict({"score": 62}, {"score": VERDICT_HARD_NO["ews_below"] - 1}, scores)
    assert edge["verdict_en"] == "NO TRADE"
    assert {t["code"] for t in edge["triggers"]} >= {"EWS_HARD_NO"}


def test_sa06_payload_reason_codes_come_from_verdict_triggers():
    payload = _payload(BASE)
    verdict_codes = [t["code"] for t in payload["decision"]["verdict"]["triggers"]]
    hits = [t["code"] for t in payload["decision"]["threshold_hits"] if t["code"] != "DATA_QUALITY_DISCOUNT"]
    assert hits == verdict_codes


def test_sa09_neutral_okx_funding_scores_as_neutral_and_no_fragility_flag():
    scores = A.build_regime_scores(copy.deepcopy(BASE))
    funding = _metric(_factor(scores, "positioning"), "Funding dengesi")
    assert funding["score"] == 100
    assert not any("Funding" in flag for flag in scores["fragility"]["flags"])
    # Negatif ve pozitif sapma artık aynı skoru almıyor (merkez 0 değil, +0.01).
    pos = _metric(_factor(A.build_regime_scores(dict(BASE, FR="%0.0300")), "positioning"), "Funding dengesi")
    neg = _metric(_factor(A.build_regime_scores(dict(BASE, FR="%-0.0100")), "positioning"), "Funding dengesi")
    assert pos["score"] != neg["score"] or pos["score"] < 100


def test_sa10_vix_shock_is_not_saturated_and_dxy_move_matters():
    def stress(**changes):
        return A.build_risk_on_off(dict(BASE, **changes))["macro_stress"]["score"]

    assert stress(VIX_C="+5.00%") > stress(VIX_C="+15.00%") > stress(VIX_C="+40.00%")
    assert stress(DXY_C="0.00%") - stress(DXY_C="+2.00%") >= 8


def test_sa10_macro_stress_risk_on_is_reachable():
    block = A.build_risk_on_off(
        dict(BASE, VIX_C="-12.00%", DXY_C="-1.00%", US10Y_C="-3.00%", OIL_C="-1.00%", GOLD_C="-1.00%")
    )["macro_stress"]
    assert block["signal"] == "RISK ON"


def test_sa11_stablecoin_share_does_not_inflate_alt_participation_in_crash():
    calm = A.build_regime_scores(copy.deepcopy(BASE))
    crash = dict(BASE, TOTAL_CAP="$1.80T", TOTAL2_CAP="$0.62T", Total_Stable_Num=290_000_000_000)
    crash_scores = A.build_regime_scores(crash)
    calm_share = _factor(calm, "participation")["subfactors"]["crypto"]["metrics"][0]
    crash_share = _factor(crash_scores, "participation")["subfactors"]["crypto"]["metrics"][0]
    # TOTAL2/TOTAL çöküşte stablecoin etkisiyle 40%→34% gibi görünse de, stable hariç pay da düşmeli
    assert "stable haric" in calm_share["label"]
    assert crash_share["score"] < calm_share["score"]


def test_sa12_crypto_breadth_has_no_collinear_dominance_metrics():
    crypto = A._build_crypto_breadth_factor(copy.deepcopy(BASE))
    labels = {m["label"] for m in crypto["metrics"]}
    assert not labels & {"TOTAL2 katilimi", "TOTAL3 katilimi", "BTC dominance", "ETH participation"}


def test_sa13_all_negative_sectors_differs_from_missing_sectors():
    sectors = ("XLK_C", "XLF_C", "XLI_C", "XLE_C", "XLY_C")
    negative = A._build_macro_breadth_factor(dict(BASE, **{k: "-0.50%" for k in sectors}))
    missing = A._build_macro_breadth_factor({k: v for k, v in BASE.items() if k not in sectors})
    neg_metric = _metric(negative, "Sector participation")
    mis_metric = _metric(missing, "Sector participation")
    assert neg_metric["available"] is True and neg_metric["display"].startswith("0/5")
    assert mis_metric["available"] is False and mis_metric["display"] == A.PLACEHOLDER


def test_sa14_missing_btc_changes_do_not_score_vol_acceleration_100():
    data = {k: v for k, v in BASE.items() if k not in ("BTC_C", "BTC_7D")}
    accel = _metric(A._build_volatility_factor(data), "Vol hizlanmasi")
    assert accel["available"] is False
    present = _metric(A._build_volatility_factor(dict(BASE, BTC_C="2.00%", BTC_7D="14.00%")), "Vol hizlanmasi")
    assert present["available"] is True and present["display"] == "0.00%"


def test_sa15_missing_etf_is_not_counted_as_aligned_momentum():
    data = {k: v for k, v in BASE.items() if k != "ETF_FLOW_TOTAL"}
    data.update({"BTC_C": "-3.00%", "Taker": "0.90"})

    def momentum(d):
        comps = _payload(d)["decision"]["ews"]["components"]
        return next(c for c in comps if c["key"] == "momentum")["score"]

    missing = momentum(data)
    aligned = momentum(dict(data, ETF_FLOW_TOTAL="-100.0M $"))
    against = momentum(dict(data, ETF_FLOW_TOTAL="+100.0M $"))
    # Faz 4 eksik veri politikası (en kötü durum): eksik akış uyumsuz akış gibi sayılır, asla uyumlu değil.
    assert missing == against < aligned


def test_sa16_nan_inputs_are_missing_not_extreme():
    assert A._linear_score(float("nan"), 0.4, 5.0, inverse=True) is None
    vix = _metric(A._build_volatility_factor(dict(BASE, VIX=float("nan"))), "VIX seviyesi")
    assert vix["available"] is False
    assert A._build_volatility_factor(dict(BASE, VIX=float("nan")))["confidence"] < 100


def test_sa19_unanimous_down_region_has_same_confidence_as_unanimous_up():
    up = A.build_risk_on_off(dict(BASE, SP500_C="+1.00%", NASDAQ_C="+1.20%"))
    down = A.build_risk_on_off(dict(BASE, SP500_C="-1.00%", NASDAQ_C="-1.20%"))
    us_up = next(r for r in up["regions"] if r["name"] == "US FUTURES")
    us_down = next(r for r in down["regions"] if r["name"] == "US FUTURES")
    assert us_up["confidence_score"] == us_down["confidence_score"]


def test_sa20_no_position_size_percentages_are_emitted():
    payload = _payload(BASE)
    assert "%" not in payload["decision"]["verdict"]["size_guidance"]
    assert "max size" not in payload["risk_on_off"]["playbook"]
    assert "Tam boyut" not in payload["decision"]["verdict"]["action"]


def test_sa41_no_fabricated_levels_without_order_book():
    rows = A.build_scenario_matrix({"BTC_P": "$100,000"})
    assert all("98,000" not in r["Trigger"] and "102,000" not in r["Trigger"] for r in rows)


def test_sa52_strict_score_uses_only_full_coverage_regions():
    data = {k: v for k, v in BASE.items() if k != "SHCOMP_C"}
    roo = A.build_risk_on_off(data)
    asia = next(r for r in roo["regions"] if r["name"] == "ASIA")
    assert asia["coverage_quality"] != "FULL"


def test_sa58_overall_is_not_rounded_per_contribution():
    scores = A.build_regime_scores(copy.deepcopy(BASE))
    raw = sum(f["score"] * f["weight"] for f in scores["factors"] if f["available"])
    weight = sum(f["weight"] for f in scores["factors"] if f["available"])
    assert scores["base_score"] == A.clamp_score(raw / weight)


def test_metamorphic_worse_risk_inputs_do_not_raise_overall():
    worse = dict(BASE, VIX="32.0", VIX_C="+8.0%", DXY="105.0", ETF_FLOW_TOTAL="-400.0M $", BTC_C="-5.0%")
    assert _payload(worse)["scores"]["overall"] <= _payload(BASE)["scores"]["overall"]


def test_go_thresholds_are_single_sourced():
    scores = {"fragility": {"score": VERDICT_GO["fragility_below"] - 1}, "overall": VERDICT_GO["overall_at_or_above"]}
    verdict = A._build_verdict(
        {"score": VERDICT_GO["mqs_at_or_above"]}, {"score": VERDICT_GO["ews_at_or_above"]}, scores
    )
    assert verdict["verdict_en"] == "GO"


# ── Parsing (SA-34 / SA-35 / SA-16) ─────────────────────────────────────────────


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("−12.5", -12.5),
        ("-12.5", -12.5),
        ("(12.5)", -12.5),
        ("0,123", 0.123),
        ("1,234", 1234.0),
        ("7,25", 7.25),
        ("1e-05", 1e-05),
        ("5E-4", 5e-4),
        ("1.234.567", 1234567.0),
        ("%0.0100", 0.01),
        ("+180.0M $", 180.0),
        ("$2.40T", 2.40),
    ],
)
def test_sa34_parse_number_edge_cases(raw, expected):
    assert parse_number(raw) == pytest.approx(expected)


@pytest.mark.parametrize("raw", ["nan", "inf", float("nan"), float("inf"), "N/A", "—", "-", ""])
def test_sa16_parse_number_rejects_non_finite_and_placeholders(raw):
    assert parse_number(raw) is None


def test_sa35_decimal_fraction_usdt_d_is_converted_with_warning():
    data = dict(BASE, USDT_D="0.055")
    scores = A.build_regime_scores(data)
    usdt = _metric(_factor(scores, "liquidity"), "USDT.D")
    reference = _metric(_factor(A.build_regime_scores(dict(BASE, USDT_D="%5.50")), "liquidity"), "USDT.D")
    assert usdt["score"] == reference["score"]
    assert any("decimal fraction" in w for w in data["_score_warnings"])


# ── ETF (SA-08) ─────────────────────────────────────────────────────────────────


def test_sa08_partial_farside_row_falls_back_to_last_complete_total():
    sample = """
| 05 Dec 2026 | (40.1) | (20.0) | 0.0 | (10.0) | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | (25.4) | 0.0 | (95.5) |
| 06 Dec 2026 | 12.0 | - | - | - | - | - | - | - | - | - | - | - |
"""
    date_text, values = parse_latest_etf_flow_row(sample)
    mapping = dict(zip(ETF_FLOW_COLUMNS, values))
    assert date_text == "05 Dec 2026"
    assert mapping["TOTAL"] == "(95.5)"


def test_sa08_stale_etf_observation_is_excluded_from_scoring():
    data = dict(BASE, ETF_FLOW_DATE="20 Nov 2026", _as_of="2026-12-06T12:00:00+00:00")
    scores = A.build_regime_scores(data)
    etf = _metric(_factor(scores, "liquidity"), "ETF akislari")
    assert etf["available"] is False
    assert any("business days old" in w for w in data["_score_warnings"])
    fresh = dict(BASE, ETF_FLOW_DATE="04 Dec 2026", _as_of="2026-12-07T12:00:00+00:00")
    assert _metric(_factor(A.build_regime_scores(fresh), "liquidity"), "ETF akislari")["available"] is True


def test_payload_scores_are_finite_and_bounded_for_random_inputs():
    import random

    rng = random.Random(7)
    for _ in range(80):
        data = {}
        for key, value in BASE.items():
            roll = rng.random()
            if roll < 0.15:
                continue
            if roll < 0.2:
                data[key] = "nan"
            else:
                data[key] = value
        payload = _payload(data)
        for value in (
            payload["scores"]["overall"],
            payload["scores"]["confidence"],
            payload["decision"]["mqs"]["score"],
            payload["decision"]["ews"]["score"],
            payload["risk_on_off"]["global_score"],
        ):
            assert isinstance(value, int) and 0 <= value <= 100 and not math.isnan(value)
