"""Elle hesap oracle'ları (Faz 4 kabul kriteri; denetim AUDIT-2026-12-07 nicel vakaları).

Her beklenen değer formülden elle hesaplanmıştır; hesap yorum satırında gösterilir.
"""

import math

import pytest

from domain import analytics as A
from domain import onchain_analytics as O
from domain.parsers import parse_number


@pytest.mark.parametrize(
    "value, low, high, inverse, expected",
    [
        (150, -250, 250, False, 80),  # (150+250)/500·100 = 80
        (100, 96, 106, True, 60),  # (1 − 4/10)·100 = 60
        (-300, -250, 250, False, 0),  # alt sınırın altı → 0
        (300, -250, 250, False, 100),  # üst sınırın üstü → 100
        (None, 0, 1, False, None),  # eksik → None (P1)
        (float("nan"), 0, 1, False, None),  # NaN eksiktir (SA-16)
    ],
)
def test_linear_score_oracle(value, low, high, inverse, expected):
    assert A._linear_score(value, low, high, inverse=inverse) == expected


@pytest.mark.parametrize(
    "funding, expected",
    [
        (0.01, 100),  # merkez
        (0.03, 76),  # mesafe .02 > caution .015 → 88 − (.005/.035)·83 = 76.14 → 76
        (0.07, 5),  # danger sınırı aşıldı → taban 5
    ],
)
def test_funding_score_oracle(funding, expected):
    assert A._funding_score(funding) == expected


def test_scaled_change_score_oracle():
    # DXY +0.4, σ = 0.4 → z = 1 → 50 + 50·tanh(0.5)
    assert A._scaled_change_score(0.4, "DXY_C") == pytest.approx(50 + 50 * math.tanh(0.5))


def test_trend_score_oracle():
    # VIX −3, ölçek 6, düşüş olumlu → 50 + 0.5·50 = 75
    assert A._trend_score(-3, favorable_up=False, scale=6.0) == 75


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("%0.0100", 0.01),
        ("+180.0M $", 180.0),
        ("(120.5)", -120.5),
        ("1,234", 1234.0),
        ("7,25", 7.25),
        ("1.234,56", 1234.56),
        ("1e-05", 1e-05),
        ("−12.5", -12.5),
        ("1,500", 1500.0),
        ("0,500", 0.5),
        ("-1,250", -1250.0),
        ("$2.40T", 2.40),
        ("12.345", 12.345),
        ("1.234", 1.234),
    ],
)
def test_parse_number_oracle(raw, expected):
    assert parse_number(raw) == pytest.approx(expected)


def test_weighted_metric_score_worst_case_oracle():
    metrics = [
        A._metric("a", "x", 80, 0.5),
        A._metric("b", "x", 40, 0.3),
        A._metric("c", None, None, 0.2),
    ]
    # Eksik metrik 0 puanla, ağırlığı korunarak girer: (80·.5 + 40·.3 + 0·.2) / 1.0 = 52
    assert A._weighted_metric_score(metrics) == 52
    # Tam veride eski formülle aynı: (80·.5 + 40·.3 + 60·.2) / 1.0 = 64
    metrics[2] = A._metric("c", "x", 60, 0.2)
    assert A._weighted_metric_score(metrics) == 64


def test_worst_case_mean_oracle():
    # (70·.3 + 0·.25 + 50·.25 + 0·.2) / 1.0 = 33.5 → 34 (clamp_score yuvarlar)
    assert A._worst_case_mean([(70, 0.30), (None, 0.25), (50, 0.25), (None, 0.20)]) == 34
    assert A._worst_case_mean([(None, 0.5), (None, 0.5)]) is None


def test_share_score_universe_oracle():
    # 3/4 gözlenen pozitif, evren 5 → pay 3/5 = .6 → (.6 − .2)/.8·100 = 50
    assert A._share_score(3, 4, universe=5) == 50
    # Tam gözlemde evren = gözlem: 4/5 → 75
    assert A._share_score(4, 5, universe=5) == A._share_score(4, 5) == 75


def test_breadth_gap_bound_oracle():
    macro = {"available": True, "score": 60, "coverage": 0.9}
    crypto = {"available": True, "score": 50, "coverage": 1.0}
    # |60 − 50| + 125·(0.1 + 0) + 1 (yuvarlama payı) = 23.5 (COVERAGE_SCORE_BAND = 125)
    assert A._breadth_gap_bound(macro, crypto) == pytest.approx(23.5)
    # Tam kapsamda yalnızca gözlenen fark
    assert A._breadth_gap_bound(dict(macro, coverage=1.0), crypto) == pytest.approx(10.0)
    assert A._breadth_gap_bound(dict(macro, available=False), crypto) is None


def test_overall_formula_oracle():
    from tests.test_audit_regressions import BASE

    scores = A.build_regime_scores(dict(BASE))
    # overall = clamp(base − 0.18·fragility)
    assert scores["overall"] == A.clamp_score(scores["base_score"] - 0.18 * scores["fragility"]["score"])


def test_onchain_missing_component_oracle():
    # Yalnızca netflow gözlenmiş (z = 0.001 → 0 puan); diğer 11 bileşen en kötü puanla:
    # nupl/mvrv_z/mayer/puell/inflow −6·5, ssr/network −5·2, reserve −4, outflow 0, hashrate −3,
    # miner −2 → toplam −49; 50 − 49 = 1.
    assert sum(v for k, v in O.MISSING_COMPONENT_POINTS.items() if k != "netflow") == -49
    assert O._score_from_metrics({"ExchangeNetFlow_Z": 0.001}, {}) == 1
