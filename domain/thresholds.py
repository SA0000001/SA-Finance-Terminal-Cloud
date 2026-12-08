"""Tek doğruluk kaynağı: karar motoru, explainability ve metin eşikleri.

SA-06 / SA-53: Eşikler ve faktör ağırlıkları daha önce birden fazla yerde (verdict,
explainability, MQS, METRIC_CONTEXT) farklı değerlerle tanımlıydı. Tüm modüller
buradan okur.

UYARI: Buradaki ağırlık ve eşiklerin hiçbiri geriye dönük test (walk-forward) ile
kalibre edilmemiştir. Bunlar sezgisel kurallardır; olasılık ya da isabet iddiası taşımaz.
"""

from __future__ import annotations

# ── Faktör ağırlıkları (rejim ve MQS aynı ağırlıkları kullanır) ────────────────
FACTOR_WEIGHTS = {
    "liquidity": 0.35,
    "volatility": 0.25,
    "positioning": 0.20,
    "participation": 0.20,
}

# ── Veri kapsamı (SA-01 / SA-02) ───────────────────────────────────────────────
# Bir faktör, metrik ağırlıklarının en az bu kadarı gerçek veriyle dolu değilse
# "unavailable" sayılır ve overall hesabına girmez.
MIN_FACTOR_COVERAGE = 0.60
# Bu sayıda veya daha fazla faktör unavailable ise rejim ve karar UNAVAILABLE olur.
MAX_UNAVAILABLE_FACTORS = 1

# ── Karar (verdict) eşikleri ───────────────────────────────────────────────────
VERDICT_HARD_NO = {
    "mqs_below": 45,
    "ews_below": 34,
    "fragility_at_or_above": 72,
    "overall_below": 30,
}
VERDICT_GO = {
    "mqs_at_or_above": 60,
    "ews_at_or_above": 58,
    "fragility_below": 58,
    "overall_at_or_above": 55,
}

# ── Funding (SA-09) ────────────────────────────────────────────────────────────
# FR yüzde birimiyle taşınır (OKX 0.0001 → "%0.0100" → 0.01, 8 saatlik).
# OKX/Binance faiz bileşeni nedeniyle taban (nötr) funding ≈ +0.01%/8s'dir, 0 değil.
# Eşikler yaklaşık tarihsel dağılım yüzdeliklerini (q90 ≈ 0.025, q99 ≈ 0.06) temsil eden
# sezgisel değerlerdir; 1 yıllık OKX funding serisinden yeniden türetilmelidir.
FUNDING_NEUTRAL = 0.01
FUNDING_CAUTION_ABOVE = 0.025  # ≈ q90
FUNDING_EXTREME_ABOVE = 0.06  # ≈ q99
FUNDING_NEGATIVE_CAUTION_BELOW = -0.005  # negatif funding: short kalabalığı
FUNDING_BALANCE = {
    "center": FUNDING_NEUTRAL,
    "caution": FUNDING_CAUTION_ABOVE - FUNDING_NEUTRAL,
    "danger": FUNDING_EXTREME_ABOVE - FUNDING_NEUTRAL,
}

# ── Pozisyonlanma dengesi ve kırılganlık bantları (Faz 7: yer değişikliği, değerler aynı) ──
# Denge bantları ``_balance_score(değer, center, caution, danger)`` için: merkezden ``caution``
# kadar sapma nötr bölge, ``danger`` kadar sapma en kötü skor.
LS_BALANCE = {"center": 1.0, "caution": 0.10, "danger": 0.55}
TAKER_BALANCE = {"center": 1.0, "caution": 0.05, "danger": 0.30}
# Kırılganlık puanındaki uç kalabalık eşikleri (faktör skorundaki yumuşak dengeden ayrı).
FRAGILITY_LS = {
    "crowded_with_extreme_funding_above": 1.15,
    "imbalance_above": 1.18,
    "imbalance_below": 0.84,
    "momentum_crowded_above": 1.22,
}
FRAGILITY_TAKER = {"imbalance_above": 1.12, "imbalance_below": 0.88, "momentum_crowded_above": 1.10}

# ── Macro stress / bölge skorlaması (SA-10) ────────────────────────────────────
# Günlük % değişimin tipik standart sapması (yaklaşık, statik). Her varlığın değişimi
# kendi oynaklığıyla z-skora çevrilir: s = 50 + 50·tanh(z/2).
# Not: Bunlar statik yaklaşık değerlerdir; 60 günlük kayan σ ile değiştirilmesi önerilir.
DAILY_CHANGE_SIGMA_PCT = {
    "DXY_C": 0.40,
    "VIX_C": 7.0,
    "US10Y_C": 1.8,  # getirinin göreli % değişimi (bp değil)
    "OIL_C": 2.2,
    "GOLD_C": 1.0,
    "SP500_C": 1.0,
    "NASDAQ_C": 1.3,
    "DAX_C": 1.0,
    "FTSE_C": 0.8,
    "NIKKEI_C": 1.2,
    "HSI_C": 1.5,
    "SHCOMP_C": 1.1,
    "BTC_C": 3.0,
    "ETH_C": 4.0,
}
DEFAULT_DAILY_CHANGE_SIGMA_PCT = 1.5
REGION_RISK_ON_AT_OR_ABOVE = 60
REGION_RISK_OFF_AT_OR_BELOW = 40

# ── ETF akışı tazeliği (SA-08) ─────────────────────────────────────────────────
ETF_FLOW_MAX_AGE_BUSINESS_DAYS = 3

UNCALIBRATED_NOTE = "Kalibre edilmemiş sezgisel skor; olasılık veya pozisyon boyutu önerisi değildir."
