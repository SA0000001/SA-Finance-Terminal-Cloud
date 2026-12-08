"""Metamorfik aile (Faz 4, P2): eksik, bayat veya vekil girdi skoru, kapsamı ve kararı yükseltmez.

Eksik veri politikası (kullanıcı kararı 2026-12-08): eksik metrik/bileşen en kötü durumla sayılır;
yeniden normalizasyon yapılmaz. Senaryolar altın fikstürün tam-veri girdileridir.
"""

from __future__ import annotations

import copy
import json
import random
from functools import lru_cache
from pathlib import Path

import pytest

from domain import analytics as A
from domain.thresholds import ETF_FLOW_MAX_AGE_BUSINESS_DAYS

FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "freeze" / "analytics_inputs.json"
AS_OF = "2026-12-04T15:00:00+00:00"  # fikstürdeki 03 Dec 2026 akışı bu anda taze (hermetik saat)
SCENARIOS: dict[str, dict] = {
    name: dict(data, _as_of=AS_OF) for name, data in json.loads(FIXTURE.read_text(encoding="utf-8")).items()
}
FACTOR_KEYS = ("liquidity", "volatility", "positioning", "participation")
VERDICT_RANK = {"UNAVAILABLE": 0, "NO TRADE": 0, "SELECTIVE": 1, "GO": 2}
DELETIONS = [(name, key) for name, data in SCENARIOS.items() for key in data if not key.startswith("_")]


def _summary(payload: dict) -> dict:
    scores = payload["scores"]
    decision = payload["decision"]
    factors = {f["key"]: f for f in scores["factors"]}
    return {
        "overall": scores["overall"],
        "factor_score": {k: factors[k]["score"] for k in FACTOR_KEYS},
        "factor_coverage": {k: factors[k]["coverage"] for k in FACTOR_KEYS},
        "fragility": scores["fragility"]["score"],
        "confidence": scores["confidence"],
        "data_coverage": scores["data_coverage"],
        "mqs": decision["mqs"]["score"],
        "ews": decision["ews"]["score"],
        "verdict": VERDICT_RANK[decision["verdict"]["verdict_en"]],
    }


def _evaluate(data: dict) -> dict:
    return _summary(A.build_analytics_payload(copy.deepcopy(data)))


@lru_cache(maxsize=None)
def _base(name: str) -> dict:
    return _evaluate(SCENARIOS[name])


@lru_cache(maxsize=None)
def _deleted(name: str, key: str) -> dict:
    data = dict(SCENARIOS[name])
    data.pop(key)
    return _evaluate(data)


def _assert_not_better(before: dict, after: dict, context: str) -> None:
    eps = 1e-9
    assert after["overall"] <= before["overall"], f"{context}: overall {before['overall']}→{after['overall']}"
    for key in FACTOR_KEYS:
        assert after["factor_score"][key] <= before["factor_score"][key], f"{context}: {key} skoru"
        assert after["factor_coverage"][key] <= before["factor_coverage"][key] + eps, f"{context}: {key} kapsamı"
    assert after["fragility"] >= before["fragility"], f"{context}: fragility düştü"
    assert after["confidence"] <= before["confidence"], f"{context}: güven"
    assert after["data_coverage"] <= before["data_coverage"], f"{context}: veri kapsamı"
    assert after["mqs"] <= before["mqs"], f"{context}: MQS"
    assert after["ews"] <= before["ews"], f"{context}: EWS"
    assert after["verdict"] <= before["verdict"], f"{context}: karar sırası"


# ── Silme ──────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("name, key", DELETIONS, ids=[f"{n}-{k}" for n, k in DELETIONS])
def test_deleting_input_does_not_raise_overall_or_decision(name, key):
    before, after = _base(name), _deleted(name, key)
    assert after["overall"] <= before["overall"]
    assert after["fragility"] >= before["fragility"]
    assert after["confidence"] <= before["confidence"]
    assert after["data_coverage"] <= before["data_coverage"]
    assert after["mqs"] <= before["mqs"]
    assert after["ews"] <= before["ews"]
    assert after["verdict"] <= before["verdict"]


@pytest.mark.parametrize("factor", FACTOR_KEYS)
@pytest.mark.parametrize("name, key", DELETIONS, ids=[f"{n}-{k}" for n, k in DELETIONS])
def test_deleting_input_does_not_raise_factor(factor, name, key):
    before, after = _base(name), _deleted(name, key)
    assert after["factor_score"][factor] <= before["factor_score"][factor]
    assert after["factor_coverage"][factor] <= before["factor_coverage"][factor] + 1e-9


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_deletion_chains_are_monotone(name):
    """Rastgele sırayla art arda silme: her adım bir öncekinden iyi olamaz (eksik verili başlangıçlar dahil)."""
    rng = random.Random(f"faz4-{name}")
    keys = [k for k in SCENARIOS[name] if not k.startswith("_")]
    for chain in range(8):
        data = copy.deepcopy(SCENARIOS[name])
        before = _evaluate(data)
        for step, key in enumerate(rng.sample(keys, 10)):
            data.pop(key)
            after = _evaluate(data)
            _assert_not_better(before, after, f"{name} zincir {chain} adım {step} −{key}")
            before = after


def test_empty_data_is_not_better_than_any_scenario():
    empty = _evaluate({"_as_of": AS_OF})
    for name in SCENARIOS:
        _assert_not_better(_base(name), empty, f"{name} → boş veri")


# ── Bayatlatma (yaş sınırı + 1 gün) ───────────────────────────────────────────


def _stale_etf_date() -> str:
    """Yaş sınırını tam bir iş günü aşan ilk gözlem tarihi (T+1 yayın gecikmesi dahil)."""
    from datetime import date, timedelta

    cursor = date(2026, 12, 4)
    while True:
        cursor -= timedelta(days=1)
        label = cursor.strftime("%d %b %Y")
        age = A._etf_flow_age_business_days({"ETF_FLOW_DATE": label, "_as_of": AS_OF})
        if age == ETF_FLOW_MAX_AGE_BUSINESS_DAYS + 1:
            return label


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_stale_etf_does_not_raise_anything(name):
    stale = dict(SCENARIOS[name], ETF_FLOW_DATE=_stale_etf_date())
    assert A.etf_flow_if_fresh(stale) is None
    after = _evaluate(stale)
    _assert_not_better(_base(name), after, f"{name} bayat ETF")
    # Bayat akış, akışın hiç olmamasıyla aynı sonucu verir (P3).
    assert after == _deleted(name, "ETF_FLOW_TOTAL")


# ── Vekil (proxy) ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_eth_proxy_not_counted_in_risk_on_off(name):
    """K9: ETH vekili yalnızca "≈ tahmini" gösterilir; kapsam, kalite ve strict hesaba girmez."""
    full = A.build_risk_on_off(copy.deepcopy(SCENARIOS[name]))
    data = dict(SCENARIOS[name])
    data.pop("ETH_C")
    proxied = A.build_risk_on_off(data)
    no_crypto = dict(data)
    no_crypto.pop("BTC_C")
    without_crypto = A.build_risk_on_off(no_crypto)

    def covered(result):
        return int(result["coverage"].split("/")[0])

    assert covered(proxied) == covered(full) - 1
    crypto = next(r for r in proxied["regions"] if r["name"] == "CRYPTO")
    assert crypto["coverage_quality"] != "FULL"
    assert next(a for a in crypto["assets"] if a["key"] == "ETH_C")["estimated"] is True
    # Kısmi kapsamlı kripto bölgesi strict hesaptan çıkar: kripto hiç yokmuş gibi.
    assert proxied["strict_score"] == without_crypto["strict_score"]


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_stable_dominance_fallback_does_not_raise_score(name):
    data = dict(SCENARIOS[name])
    data.pop("Total_Stable_Num", None)
    data.pop("Total_Stable", None)  # STABLE_C_D (dominans türetimi) kalır → yedek yol
    _assert_not_better(_base(name), _evaluate(data), f"{name} stable yedeği")


# ── Değişmezler ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_scores_in_range_and_weights_sum_to_one(name):
    payload = A.build_analytics_payload(copy.deepcopy(SCENARIOS[name]))
    scores = payload["scores"]
    assert sum(f["weight"] for f in scores["factors"]) == pytest.approx(1.0)
    for value in (scores["overall"], scores["fragility"]["score"], *(f["score"] for f in scores["factors"])):
        assert 0 <= value <= 100


def test_fragility_worst_case_dominates_random_inputs():
    """Rastgele somut girdilerde herhangi bir girdiyi silmek kırılganlığı düşürmez."""
    from tests.test_audit_regressions import BASE

    rng = random.Random(4)
    keys = ("FR", "LS_Ratio", "Taker", "VIX", "VIX_C", "BTC_C", "ETF_FLOW_TOTAL", "USDT_D", "DXY")
    for _ in range(150):
        data = copy.deepcopy(BASE)
        data.update(
            FR=f"%{rng.uniform(-0.02, 0.09):.4f}",
            LS_Ratio=f"{rng.uniform(0.7, 1.4):.3f}",
            Taker=f"{rng.uniform(0.8, 1.25):.3f}",
            VIX=f"{rng.uniform(11, 40):.1f}",
            VIX_C=f"{rng.uniform(-10, 10):.2f}%",
            BTC_C=f"{rng.uniform(-8, 8):.2f}%",
            ETF_FLOW_TOTAL=f"{rng.uniform(-400, 400):.1f}M $",
            USDT_D=f"%{rng.uniform(4, 9):.2f}",
            DXY=f"{rng.uniform(95, 108):.2f}",
        )
        base = A.build_regime_scores(copy.deepcopy(data))["fragility"]["score"]
        for key in keys:
            reduced = {k: v for k, v in data.items() if k != key}
            assert A.build_regime_scores(reduced)["fragility"]["score"] >= base, key
