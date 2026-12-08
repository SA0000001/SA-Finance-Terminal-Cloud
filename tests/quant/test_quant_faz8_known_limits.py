"""Faz 8'e bağlı bilinen sınırlamalar (VALIDATION.md, Q8-1…Q8-5).

Bunların düzeltilmesi ağırlık, eşik, formül ya da kapı değişikliği gerektirir; karar mantığı
Faz 8 kalibrasyonuna kadar donuk olduğu için (D4) düzeltilmez. Her biri ``strict=True`` xfail'dir:
biri kendiliğinden geçerse test kırmızıya döner ve VALIDATION.md güncellenmelidir.
Eksik/bayat/vekil davranışına ait xfail yoktur (Faz 4 kabul kriteri).
"""

from __future__ import annotations

import copy
import random

import numpy as np
import pytest

from domain import analytics as A
from domain import onchain_analytics as O
from tests.test_audit_regressions import BASE

FAZ8 = "Faz 8 kalibrasyonu (D4: karar mantığı donuk)"


@pytest.mark.xfail(strict=True, reason=f"Q8-1 MQS ile overall büyük ölçüde aynı bilgiyi taşıyor — {FAZ8}")
def test_q8_1_mqs_not_redundant_with_overall():
    """Denetim T4 kurulumu (sabit tohum): bugün korelasyon ≈ 0.88–0.93 (tohuma göre)."""
    rng = random.Random(1)
    mqs, overall = [], []
    for _ in range(300):
        data = copy.deepcopy(BASE)
        data.update(
            ETF_FLOW_TOTAL=f"{rng.uniform(-400, 400):.1f}M",
            DXY=f"{rng.uniform(95, 108):.2f}",
            VIX=f"{rng.uniform(11, 40):.1f}",
            VIX_C=f"{rng.uniform(-10, 10):.2f}%",
            BTC_C=f"{rng.uniform(-7, 7):.2f}%",
            BTC_7D=f"{rng.uniform(-15, 15):.2f}%",
            FR=f"%{rng.uniform(-0.01, 0.07):.4f}",
            LS_Ratio=f"{rng.uniform(0.7, 1.5):.3f}",
            Taker=f"{rng.uniform(0.8, 1.25):.3f}",
        )
        for key in (
            "SPY_C", "RSP_C", "IWM_C", "QQQ_C", "XLK_C", "XLF_C", "XLI_C", "XLE_C", "XLY_C",
            "SP500_C", "NASDAQ_C", "DAX_C", "FTSE_C", "NIKKEI_C",
        ):  # fmt: skip
            data[key] = f"{rng.uniform(-2, 2):.2f}%"
        for symbol in A.ALT_BREADTH_SYMBOLS:
            data[f"{symbol}_C"] = f"{rng.uniform(-8, 8):.2f}%"
        payload = A.build_analytics_payload(data)
        mqs.append(payload["decision"]["mqs"]["score"])
        overall.append(payload["scores"]["overall"])
    # Ayrı bir kalite göstergesi olması için korelasyon belirgin biçimde düşük olmalı.
    assert np.corrcoef(mqs, overall)[0, 1] < 0.8


@pytest.mark.xfail(strict=True, reason=f"Q8-2 Kırılganlık eşiklerinde uçurum (0.002'lik değişim +10–12 puan) — {FAZ8}")
@pytest.mark.parametrize(
    "key, low, high",
    [("Taker", "1.119", "1.121"), ("LS_Ratio", "1.179", "1.181"), ("BTC_C", "-3.99%", "-4.01%")],
)
def test_q8_2_fragility_has_no_threshold_cliffs(key, low, high):
    def fragility(value):
        return A.build_regime_scores(dict(BASE, **{key: value}))["fragility"]["score"]

    assert abs(fragility(high) - fragility(low)) <= 5


@pytest.mark.xfail(strict=True, reason=f"Q8-3 NUPL ve MVRV-Z aynı girdiden (CapMVRVCur) türüyor; çift sayım — {FAZ8}")
def test_q8_3_nupl_and_mvrv_not_double_counted():
    # NUPL ≈ 1 − 1/MVRV: MVRV yükseldikçe iki bileşen birlikte düşer. Aynı girdinin toplam etkisi
    # tek bir bileşenin bandını (±6) aşmamalı.
    def joint(mvrv):
        nupl = 1 - 1 / mvrv
        return O._ladder(nupl, (0.25, 0.50, 0.70), (6, 2)) + O._ladder(mvrv - 1.0, (2, 5, 7), (6, 2))

    assert joint(1.2) - joint(3.5) <= 12 / 2


@pytest.mark.xfail(
    strict=True, reason=f"Q8-4 Risk On/Off sürücü sıralaması ölçeklenmemiş % değişim kullanıyor — {FAZ8}"
)
def test_q8_4_driver_ranking_uses_scaled_changes():
    result = A.build_risk_on_off(dict(BASE, VIX_C="-3.0%", DXY_C="+0.9%"))
    # z(VIX −3%) ≈ 0.43, z(DXY +0.9%) ≈ 2.25: DXY etkisi daha büyük sıralanmalı.
    impacts = {d["label"]: abs(d["impact"]) for d in result["drivers"] + result["drags"]}
    assert impacts["DXY"] > impacts["VIX"]


@pytest.mark.xfail(
    strict=True, reason=f"Q8-5 Risk On/Off strict/global bölge ağırlıklarını yeniden normalize ediyor (SA-52) — {FAZ8}"
)
def test_q8_5_risk_on_off_region_dropout_does_not_raise_strict():
    data = copy.deepcopy(BASE)
    data.update(BTC_C="-6.0%", ETH_C="-6.5%")  # zayıf kripto bölgesi
    full = A.build_risk_on_off(copy.deepcopy(data))
    data.pop("ETH_C")  # kripto bölgesi kısmi kapsama düşer → strict'ten çıkar
    assert A.build_risk_on_off(data)["strict_score"] <= full["strict_score"]
