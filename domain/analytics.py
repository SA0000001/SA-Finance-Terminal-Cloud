from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from io import BytesIO

from domain.formatting import PLACEHOLDER, fmt_score, is_missing
from domain.parsers import parse_number
from domain.source_fallbacks import split_failures
from domain.thresholds import (
    DAILY_CHANGE_SIGMA_PCT,
    DEFAULT_DAILY_CHANGE_SIGMA_PCT,
    ETF_FLOW_MAX_AGE_BUSINESS_DAYS,
    FACTOR_WEIGHTS,
    FRAGILITY_LS,
    FRAGILITY_TAKER,
    FUNDING_BALANCE,
    FUNDING_CAUTION_ABOVE,
    FUNDING_EXTREME_ABOVE,
    FUNDING_NEGATIVE_CAUTION_BELOW,
    FUNDING_NEUTRAL,
    LS_BALANCE,
    MAX_UNAVAILABLE_FACTORS,
    MIN_FACTOR_COVERAGE,
    REGION_RISK_OFF_AT_OR_BELOW,
    REGION_RISK_ON_AT_OR_ABOVE,
    TAKER_BALANCE,
    UNCALIBRATED_NOTE,
    VERDICT_GO,
    VERDICT_HARD_NO,
)

UNAVAILABLE_BAND = "UNAVAILABLE / Veri Yetersiz"
DEFAULT_PINNED_METRICS = ["BTC_P", "BTC_C", "FNG", "FR", "VIX", "ETF_FLOW_TOTAL", "USDT_D", "TOTAL_CAP"]
METRIC_LABELS = {
    "BTC_P": "BTC fiyat",
    "BTC_C": "BTC 24s",
    "BTC_7D": "BTC 7g",
    "FNG": "Fear & Greed",
    "STOCK_FNG": "Stock F&G",
    "FR": "Funding",
    "OI": "Open Interest",
    "VIX": "VIX",
    "ETF_FLOW_TOTAL": "ETF netflow",
    "USDT_D": "USDT.D",
    "STABLE_C_D": "Stable.C.D",
    "TOTAL_CAP": "TOTAL",
    "TOTAL2_CAP": "TOTAL2",
    "TOTAL3_CAP": "TOTAL3",
    "ETH_P": "ETH fiyat",
    "SOL_P": "SOL fiyat",
    "DXY": "DXY",
    "FED": "Fed Funds (aylık ort.)",
}

# Metrik başvuru eşikleri — data table card'larda bağlam notu olarak gösterilir.
# SA-09: FR metni artık koddaki eşiklerle (domain/thresholds.py) aynı kaynaktan üretiliyor.
METRIC_CONTEXT: dict[str, str] = {
    "FR": (
        f"Taban (nötr): ~+{FUNDING_NEUTRAL:.3f}% · Dikkat: >+{FUNDING_CAUTION_ABOVE:.3f}% "
        f"veya <{FUNDING_NEGATIVE_CAUTION_BELOW:.3f}% · Aşırı: >+{FUNDING_EXTREME_ABOVE:.3f}% (8s)"
    ),
    "FNG": "Aşırı Korku: 0–24 · Korku: 25–44 · Nötr: 45–55 · Açgözlülük: 56–74 · Aşırı: 75–100",
    "STOCK_FNG": "Hisse Piyasası F&G — Extreme Fear: 0–24 · Fear: 25–44 · Neutral: 45–55 · Greed: 56–74 · Extreme Greed: 75–100",
    "VIX": "Normal: <20 · Endişe: 20–30 · Korku: 30–40 · Panik: >40",
    "ETF_FLOW_TOTAL": "Güçlü Giriş: >500M · Giriş: >0 · Çıkış: <0 · Güçlü Çıkış: <-200M",
    "USDT_D": "Düşük (risk-on): <4% · Nötr: 4–6% · Yüksek (risk-off): >6%. Payda (TOTAL) düşerken mekanik olarak yükselir.",
    "STABLE_C_D": "Stablecoin dominansı (toplam piyasanın %). Çöküşte payda düştüğü için mekanik olarak yükselir.",
    "OI": "Tek borsa (OKX) seviye verisi. Yön yorumu için OI değişimi ve fiyat birlikte okunmalı.",
    "OI_NOTIONAL": "OI Notional değeri (BTC × fiyat). Piyasa derinliğini $ cinsinden gösterir.",
    "DXY": "Güçlü DXY genellikle kripto için baskıcı. Zayıf DXY risk-on ortamı destekler (korelasyon rejime bağlı).",
    "US10Y": "Hızlı yükseliş likiditeyi sıkar. >4.5% seviyeleri risk varlıkları için baskı.",
    "M2": "M2 YoY artışı likidite genişlemesine işaret eder (FRED revize veri, vintage değil).",
    "FED": "FRED FEDFUNDS aylık ortalaması; FOMC hedef bandı değildir.",
    "Dom": "BTC Dom artışı: altcoin riskten kaçış. Düşüş: stablecoin payı artışından da kaynaklanabilir.",
    "ETH_Dom": "ETH dom güçleniyorsa ETH liderliği; zayıflıyorsa BTC veya altcoin rotasyonu.",
    "LS_Ratio": "L/S >1: uzun pozisyon ağırlıklı. <1: short ağırlıklı. Aşırı uçlar dikkat sinyali.",
    "TOTAL_CAP": "Tüm kripto piyasa değeri. Yeni ATH yaklaşımı geniş katılımı gösterir.",
    "TOTAL2_CAP": "BTC hariç kripto piyasa değeri (stablecoinleri içerir).",
    "TOTAL3_CAP": "BTC ve ETH hariç (stablecoinleri içerir). Küçük/orta cap katılımını ölçer.",
}

ALT_BREADTH_SYMBOLS = ("ETH", "SOL", "BNB", "XRP", "ADA", "AVAX", "DOT", "LINK")


def clamp_score(value: float) -> int:
    return max(0, min(100, int(round(value))))


def _finite(value) -> float | None:
    """SA-16: None / NaN / inf → None."""
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _num(data: dict, key: str) -> float | None:
    return _finite(parse_number(data.get(key)))


def _display(value) -> str:
    if is_missing(value):
        return PLACEHOLDER
    if isinstance(value, float) and not math.isfinite(value):
        return PLACEHOLDER
    return str(value)


def _is_placeholder(value) -> bool:
    return is_missing(value)


def _or_neutral(score: int | None) -> int:
    return 50 if score is None else score


def _numeric_market_cap(data: dict, display_key: str, numeric_key: str) -> float | None:
    """Market cap değerini sayısal biçimde döndürür. T/B/M suffix'ini doğru ölçeklendirir."""
    warnings_list = data.setdefault("_score_warnings", [])
    numeric = _finite(data.get(numeric_key))
    if numeric is not None and numeric > 0:
        return numeric
    raw = data.get(display_key)
    parsed = _finite(parse_number(raw))
    if parsed is None:
        return None
    text = str(raw).upper()
    if "T" in text:
        return parsed * 1_000_000_000_000
    if "B" in text:
        return parsed * 1_000_000_000
    if "M" in text:
        return parsed * 1_000_000
    warnings_list.append(f"{display_key} has no explicit T/B/M unit; ratio confidence is low.")
    return parsed


def _percent_level(data: dict, key: str) -> float | None:
    """SA-35: Yüzde seviyesi alanları ("%5.50", "5.5", "0.055") için birim güvenli okuma.

    '%' işareti olmadan 0 < x < 1 gelen değer ondalık kesir olarak yorumlanır (×100) ve uyarı yazılır.
    """
    raw = data.get(key)
    value = _finite(parse_number(raw))
    if value is None:
        return None
    if isinstance(raw, str) and "%" not in raw and 0 < abs(value) < 1:
        data.setdefault("_score_warnings", []).append(
            f"{key} value {raw!r} looks like a decimal fraction; interpreted as {value * 100:.2f}%."
        )
        return value * 100
    return value


def _bounded_ratio_pct(
    numerator: float | None, denominator: float | None, label: str, warnings_list: list[str]
) -> float | None:
    """Güvenli oran hesabı — imkânsız değerleri (0>x>100) yakalar ve uyarır."""
    if numerator is None or denominator is None or denominator <= 0:
        warnings_list.append(f"{label} ratio unavailable; numerator/denominator missing or invalid.")
        return None
    ratio = (numerator / denominator) * 100
    if ratio < 0 or ratio > 100:
        warnings_list.append(f"{label} ratio {ratio:.2f}% is outside 0-100; clamped for scoring/display.")
        ratio = max(0.0, min(100.0, ratio))
    return ratio


# ── Temel skor fonksiyonları ──────────────────────────────────────────────────
# SA-01 / SA-16: Eksik veya sonlu olmayan girdi artık 50 ("nötr") değil None döner;
# None metrikler ağırlıklı ortalamaya katılmaz ve faktör kapsamını düşürür.


def _linear_score(value: float | None, low: float, high: float, *, inverse: bool = False) -> int | None:
    value = _finite(value)
    if value is None or high == low:
        return None
    ratio = (value - low) / (high - low)
    ratio = max(0.0, min(1.0, ratio))
    score = (1 - ratio) * 100 if inverse else ratio * 100
    return clamp_score(score)


def _balance_score(value: float | None, center: float, caution: float, danger: float) -> int | None:
    value = _finite(value)
    if value is None:
        return None
    distance = abs(value - center)
    if distance <= caution:
        return clamp_score(100 - (distance / caution) * 12) if caution else 100
    if distance >= danger:
        return 5
    span = danger - caution
    severity = (distance - caution) / span if span else 1.0
    return clamp_score(88 - severity * 83)


def _funding_score(funding: float | None) -> int | None:
    return _balance_score(funding, FUNDING_BALANCE["center"], FUNDING_BALANCE["caution"], FUNDING_BALANCE["danger"])


def _trend_score(change: float | None, *, favorable_up: bool, scale: float) -> int | None:
    change = _finite(change)
    if change is None or scale <= 0:
        return None
    normalized = max(-1.0, min(1.0, change / scale))
    if not favorable_up:
        normalized *= -1
    return clamp_score(50 + normalized * 50)


def _delta_from_trend(trend_score: int) -> int:
    return int(round((trend_score - 50) / 4))


def _metric(label: str, display, score: int | None, weight: float, *, coverage_fraction: float = 1.0) -> dict:
    """Metrik kaydı. score=None → available=False; gösterim için score 50 tutulur ama skora girmez.

    coverage_fraction: birden fazla gözlemden oluşan metriklerde (sektör sayımı, altcoin genişliği)
    gözlenen alt bileşen oranı; kapsam hesabına kısmi katkı olarak girer.
    """
    available = score is not None
    return {
        "label": label,
        "display": _display(display) if available else PLACEHOLDER,
        "score": score if available else 50,
        "weight": weight,
        "available": available,
        "coverage_fraction": max(0.0, min(1.0, coverage_fraction)) if available else 0.0,
    }


def _available(metric: dict) -> bool:
    if "available" in metric:
        return bool(metric["available"])
    return metric.get("display") not in {PLACEHOLDER, "", None}


def _metric_coverage(metrics: list[dict]) -> float:
    total = sum(item["weight"] for item in metrics)
    if total <= 0:
        return 0.0
    return sum(item["weight"] * item.get("coverage_fraction", 1.0) for item in metrics if _available(item)) / total


MISSING_METRIC_SCORE = 0  # Eksik veri politikası (Faz 4, kullanıcı kararı 2026-12-08): en kötü durum.


def _weighted_metric_score(metrics: list[dict]) -> int:
    """Tüm metriklerin ağırlıklarıyla ağırlıklı ortalama; eksik metrik ``MISSING_METRIC_SCORE`` ile girer.

    Yeniden normalizasyon yapılmaz: düşük puanlı bir metriğin eksilmesi faktör skorunu
    yükseltemez (P2). Tam veride sonuç eski formülle birebir aynıdır. Hiç metrik yoksa
    ``MISSING_METRIC_SCORE`` döner; çağıran taraf kapsamı `_metric_coverage` ile kontrol etmelidir.
    """
    total_weight = sum(item["weight"] for item in metrics)
    if total_weight <= 0 or not any(_available(item) for item in metrics):
        return MISSING_METRIC_SCORE
    weighted = sum((item["score"] if _available(item) else MISSING_METRIC_SCORE) * item["weight"] for item in metrics)
    return clamp_score(weighted / total_weight)


# Eksik metrik/üye 0 ile girdiğinde skorun kapsam başına en fazla oynayabileceği puan. Tam metrik için
# 100; pay tabanlı metriklerde (_share_score: 0.2–1.0 bandı) eğim 1/0.8 olduğundan 125.
COVERAGE_SCORE_BAND = 125.0
# Faktör ve alt faktör skorları tam sayıya yuvarlanır (±0.5); iki skorun farkında hata ±1 olabilir.
ROUNDING_SLACK = 1.0


def _upper_bound(factor: dict) -> float:
    """Eksik metrikler 0 ile girdiğinden gerçek skor en fazla BAND·(1−kapsam) puan yüksek olabilir."""
    coverage = max(0.0, min(1.0, factor.get("coverage", 1.0)))
    slack = ROUNDING_SLACK / 2 if coverage < 1.0 else 0.0
    return min(100.0, factor["score"] + COVERAGE_SCORE_BAND * (1 - coverage) + slack)


def _breadth_gap_bound(macro: dict, crypto: dict) -> float | None:
    """Macro-crypto ayrışmasının en kötü durum üst sınırı (Faz 4 eksik veri politikası).

    Gözlenmeyen kapsam payı (1-c) bir cephenin skorunu en fazla BAND·(1-c) puan oynatabilir; bu
    yüzden sınır = gözlenen fark + BAND·[(1-c_macro) + (1-c_crypto)]. Cephelerden biri kullanılamazsa
    ayrışma bilinmez (None). Tam kapsamda gözlenen farka eşittir.
    """
    if not (macro.get("available", True) and crypto.get("available", True)):
        return None
    uncertainty = sum(1 - max(0.0, min(1.0, side.get("coverage", 1.0))) for side in (macro, crypto))
    slack = ROUNDING_SLACK if uncertainty > 0 else 0.0
    return min(100.0, abs(macro["score"] - crypto["score"]) + COVERAGE_SCORE_BAND * uncertainty + slack)


def _or_missing(factor: dict) -> float:
    return factor["score"] if factor["available"] else MISSING_METRIC_SCORE


def _worst_case_mean(pairs: list[tuple[int | None, float]]) -> int | None:
    """Eksik bileşen ``MISSING_METRIC_SCORE`` ile, ağırlığı korunarak girer (Faz 4); hepsi eksikse None."""
    if all(score is None for score, _ in pairs):
        return None
    total = sum(weight for _, weight in pairs)
    if total <= 0:
        return None
    return clamp_score(
        sum((MISSING_METRIC_SCORE if score is None else score) * weight for score, weight in pairs) / total
    )


def _weighted_mean(pairs: list[tuple[int | None, float]]) -> int | None:
    valid = [(score, weight) for score, weight in pairs if score is not None]
    total = sum(weight for _, weight in valid)
    if total <= 0:
        return None
    return clamp_score(sum(score * weight for score, weight in valid) / total)


def _format_driver(metric: dict) -> str:
    tone = "destekleyici" if metric["score"] >= 55 else "baski yaratiyor"
    return f"{metric['label']} {tone} ({metric['display']})"


def _top_drivers(metrics: list[dict], count: int = 3) -> list[str]:
    available = [item for item in metrics if _available(item)]
    if not available:
        return ["Veri yok"]
    ordered = sorted(available, key=lambda item: abs(item["score"] - 50), reverse=True)
    return [_format_driver(metric) for metric in ordered[:count]]


def _factor_state(score: int, available: bool = True) -> str:
    if not available:
        return "Veri yetersiz"
    if score >= 75:
        return "Güçlü destek"
    if score >= 60:
        return "Yapıcı"
    if score >= 45:
        return "Karışık"
    if score >= 30:
        return "Kırılgan"
    return "Stresli"


def _factor_trend_text(delta_7d: int) -> str:
    if delta_7d >= 4:
        return "iyileşiyor"
    if delta_7d <= -4:
        return "Bozuluyor"
    return "Dengeleniyor"


def _count_positive(*values: float | None) -> tuple[int, int]:
    """SA-13: (pozitif sayısı, geçerli gözlem sayısı). Eksik değer 0 sayılmaz."""
    valid = [_finite(value) for value in values]
    valid = [value for value in valid if value is not None]
    return sum(1 for value in valid if value > 0), len(valid)


def _display_spread(label_a: str, value_a, label_b: str, value_b) -> str:
    first = _finite(parse_number(value_a))
    second = _finite(parse_number(value_b))
    if first is None or second is None:
        return PLACEHOLDER
    spread = first - second
    sign = "+" if spread >= 0 else ""
    return f"{label_a}-{label_b} {sign}{spread:.2f}pp"


def _confidence_score(metrics: list[dict]) -> int:
    """Ağırlıklı veri kapsamı (0-100). Kapsam, metrik sayısına değil ağırlığına göre ölçülür."""
    if not metrics:
        return 0
    return clamp_score(_metric_coverage(metrics) * 100)


def _confidence_label(score: int) -> str:
    if score >= 80:
        return "High confidence"
    if score >= 60:
        return "Moderate confidence"
    if score >= 40:
        return "Guarded confidence"
    return "Low confidence"


def _regime_confidence_score(
    factors: dict[str, dict], overall: int, fragility: dict, invalidate_conditions: list[str]
) -> int:
    """Rejim güveni = sinyal netliği (sezgisel) × veri kapsamı.

    SA-02: Eksik veri güveni artıramaz. Bunun için:
      * kapsam çarpanı (ağırlıklı veri kapsamı) uygulanır,
      * kullanılamayan faktör/alt faktörler için kötümser varsayım yapılır
        (ör. breadth eksikse hizalama boşluğu "ayrışmış" kabul edilir).
    """
    data_confidence = sum(factor["confidence"] * factor["weight"] for factor in factors.values()) / sum(
        factor["weight"] for factor in factors.values()
    )
    available_factors = [factor for factor in factors.values() if factor.get("available", True)]
    if not available_factors:
        return 0
    participation = factors["participation"]
    macro_sub = participation["subfactors"]["macro"]
    crypto_sub = participation["subfactors"]["crypto"]
    breadth_known = macro_sub.get("available", True) and crypto_sub.get("available", True)
    macro_breadth = macro_sub["score"]
    crypto_breadth = crypto_sub["score"]
    # Kötümser varsayım: hizalama bilinmiyorsa en az 35 puanlık ayrışma varsay; kısmen biliniyorsa
    # gözlenmeyen kapsam oranı kadar belirsizlik bandı (en kötü yön) eklenir.
    observed_gap = abs(macro_breadth - crypto_breadth)

    def _sub_coverage(sub: dict) -> float:
        return max(0.0, min(1.0, sub.get("coverage", 1.0 if sub.get("available", True) else 0.0)))

    uncertainty = (1 - _sub_coverage(macro_sub)) + (1 - _sub_coverage(crypto_sub))
    # Faz 4: eksik metrik 0 ile girdiği için bir cephe skoru en fazla BAND·(1−c) oynar.
    alignment_gap = observed_gap + COVERAGE_SCORE_BAND * uncertainty
    if not breadth_known:
        alignment_gap = max(35, alignment_gap)

    def _pessimistic(factor: dict) -> float:
        # Kötümser sınır: gözlenmeyen kapsam payı (1-c) skoru en fazla 100·(1-c) puan aşağı
        # çekebilirdi; güven hesabında bu en kötü durum kullanılır → eksik veri güveni yükseltemez.
        # Faz 4: kullanılamaz faktör, kullanılabilir hâlinden iyi sayılamaz (eski min(skor, 30) kapsam
        # düşüşünü yok sayıyordu); kapsam sınırı her durumda uygulanır.
        coverage = max(0.0, min(1.0, factor.get("coverage", 1.0)))
        bound = max(0.0, factor["score"] - 100.0 * (1 - coverage))
        return bound if factor.get("available", True) else min(bound, 30)

    def _score_or_pessimistic(key: str) -> float:
        return _pessimistic(factors[key])

    # Güven hesabında yeniden normalize edilmiş "overall" yerine kötümser ağırlıklı ortalama kullanılır;
    # aksi halde zayıf bir faktörün düşmesi netliği (|overall-50|) yapay olarak artırırdı.
    total_weight = sum(f["weight"] for f in factors.values()) or 1.0
    overall = sum(_pessimistic(f) * f["weight"] for f in factors.values()) / total_weight
    data_coverage = (
        sum(max(0.0, min(1.0, f.get("coverage", 1.0))) * f["weight"] for f in factors.values()) / total_weight
    )
    # Eksik girdiler kırılganlık bayraklarını tetikleyemez; gözlenmeyen pay kadar kötümser ek yapılır.
    fragility = {**fragility, "score": fragility["score"] + 50.0 * (1 - data_coverage)}

    vol_score = _score_or_pessimistic("volatility")
    pos_score = _score_or_pessimistic("positioning")
    liq_score = _score_or_pessimistic("liquidity")

    # Faz 4 (P2): netlik, gerçek skorun bilinen aralığındaki en kötü değerle hesaplanır. Eksik metrik
    # skoru 0 ile girdiğinden gerçek değer [skor, skor + BAND·(1−kapsam)] aralığındadır; kullanılamayan
    # faktörün üst sınırı 100'dür. Tam veride aralık tek noktadır ve sonuç değişmez.
    def _upper(factor: dict) -> float:
        return 100.0 if not factor.get("available", True) else _upper_bound(factor)

    clarity_low = sum(f["score"] * f["weight"] for f in factors.values()) / total_weight
    clarity_high = sum(_upper(f) * f["weight"] for f in factors.values()) / total_weight
    if clarity_low <= 50 <= clarity_high:
        clarity_distance = 0.0
    else:
        clarity_distance = min(abs(clarity_low - 50), abs(clarity_high - 50))
    # Baskın faktör: eksik veride hangi faktörün baskın olduğu kesin değildir. Üst sınır katkısı en
    # yüksek gözlenen katkıya ulaşabilen her faktör aday sayılır ve en zayıf aday kullanılır (en kötü
    # durum). Tam veride aday kümesi katkısı en yüksek faktördür; sonuç değişmez.
    top_contribution = max(f["contribution"] for f in available_factors)
    candidates = [
        f for f in factors.values() if (f["contribution"] if f.get("available", True) else 0.0) >= top_contribution
    ] + [f for f in factors.values() if _upper(f) * f["weight"] >= top_contribution and f.get("coverage", 1.0) < 1.0]
    dominant_factor = min(candidates, key=lambda factor: factor["score"])
    clarity_spread = max(0.0, dominant_factor["score"] - min(_upper(f) for f in available_factors))
    regime_clarity = clamp_score((clarity_distance * 1.25) + (clarity_spread * 0.28))
    driver_strength = clamp_score(
        ((dominant_factor["score"] - 50) * 1.35) + ((dominant_factor["contribution"] / dominant_factor["weight"]) - 45)
    )
    alignment_score = clamp_score(100 - (alignment_gap * 3.4))
    stability_mix = clamp_score((vol_score * 0.58) + (pos_score * 0.42))

    raw_score = (
        (data_confidence * 0.24)
        + (regime_clarity * 0.18)
        + (driver_strength * 0.12)
        + (alignment_score * 0.14)
        + (stability_mix * 0.20)
        + (liq_score * 0.12)
    )

    weakest_score = min(_pessimistic(f) for f in factors.values())
    weakest_penalty = max(0.0, (52 - weakest_score) * 0.42)
    fragility_penalty = max(0.0, (fragility["score"] - 28) * 0.44)
    crowding_penalty = max(0.0, (55 - pos_score) * 0.32)
    volatility_penalty = max(0.0, (60 - vol_score) * 0.20)
    alignment_penalty = max(0.0, (alignment_gap - 16) * 0.32)
    invalidate_penalty = max(0.0, len(invalidate_conditions) - 1) * 3.0
    invalidate_proximity_penalty = 0.0
    if liq_score < 48:
        invalidate_proximity_penalty += 2.0
    if vol_score < 50:
        invalidate_proximity_penalty += 2.0
    if pos_score < 48:
        invalidate_proximity_penalty += 2.5
    if macro_breadth < 45 or not macro_sub.get("available", True):
        invalidate_proximity_penalty += 1.5
    if crypto_breadth < 45 or not crypto_sub.get("available", True):
        invalidate_proximity_penalty += 1.5
    if alignment_gap >= 22:
        invalidate_proximity_penalty += 2.0

    calibrated = (
        raw_score
        - weakest_penalty
        - fragility_penalty
        - crowding_penalty
        - volatility_penalty
        - alignment_penalty
        - invalidate_penalty
        - invalidate_proximity_penalty
    )

    cap = 84
    if overall < 72:
        cap = 82
    if overall < 62:
        cap = 78
    if weakest_score < 52 or fragility["score"] >= 42:
        cap = min(cap, 72)
    if pos_score < 52 or alignment_gap >= 22:
        cap = min(cap, 68)
    if fragility["score"] >= 60 or pos_score < 44 or weakest_score < 44:
        cap = min(cap, 58)
    if fragility["score"] >= 75 or pos_score < 36 or weakest_score < 36:
        cap = min(cap, 48)

    signal_confidence = max(0.0, min(calibrated, cap))
    # Kapsam çarpanı: %100 kapsamda etkisiz, kapsam düştükçe güven orantılı düşer.
    coverage_factor = max(0.0, min(1.0, data_confidence / 100.0))
    return clamp_score(signal_confidence * coverage_factor)


def _regime_confidence_label(score: int, fragility_score: int) -> str:
    if fragility_score >= 65 or score < 30:
        return "Fragile confidence"
    if fragility_score >= 45 or score < 55:
        return "Conditional confidence"
    if score < 74:
        return "Moderate confidence"
    return "High confidence"


def _finalize_factor(factor: dict, metrics: list[dict]) -> dict:
    coverage = _metric_coverage(metrics)
    factor["coverage"] = round(coverage, 3)
    factor["available"] = coverage >= MIN_FACTOR_COVERAGE
    factor["confidence"] = clamp_score(coverage * 100)
    factor["confidence_label"] = _confidence_label(factor["confidence"])
    factor["state"] = _factor_state(factor["score"], factor["available"])
    if not factor["available"]:
        factor["summary"] = (
            f"Veri yetersiz (kapsam %{coverage * 100:.0f} < %{MIN_FACTOR_COVERAGE * 100:.0f}); "
            "bu faktör overall hesabına alınmadı."
        )
    return factor


def etf_flow_if_fresh(data: dict) -> float | None:
    """SA-08 tek kuralı (O-15): ETF akışı yalnızca gözlem tarihi yaş sınırı içindeyse sayıdır.

    Yan etkisizdir; skor, alarm, yedek rapor metni, AI doğrulaması ve brief aynı kuralı kullanır.
    Tarih bilinmiyorsa (eski davranışla uyumlu) değer kullanılır.
    """
    etf_flow = _num(data, "ETF_FLOW_TOTAL")
    if etf_flow is None:
        return None
    age = _etf_flow_age_business_days(data)
    if age is not None and age > ETF_FLOW_MAX_AGE_BUSINESS_DAYS:
        return None
    return etf_flow


def _etf_flow_value(data: dict) -> float | None:
    """ETF akışını okur; SA-08: gözlem tarihi çok eskiyse skordan çıkarır."""
    etf_flow = _num(data, "ETF_FLOW_TOTAL")
    if etf_flow is None:
        return None
    age = _etf_flow_age_business_days(data)
    if age is not None:
        data["ETF_FLOW_AGE_DAYS"] = age
        if age > ETF_FLOW_MAX_AGE_BUSINESS_DAYS:
            warnings_list = data.setdefault("_score_warnings", [])
            message = (
                f"ETF flow observation is {age} business days old (> {ETF_FLOW_MAX_AGE_BUSINESS_DAYS}); "
                "excluded from scoring."
            )
            if message not in warnings_list:
                warnings_list.append(message)
            return None
    return etf_flow


def _etf_flow_age_business_days(data: dict) -> int | None:
    raw_date = data.get("ETF_FLOW_DATE")
    if _is_placeholder(raw_date):
        return None
    try:
        observed = datetime.strptime(str(raw_date).strip(), "%d %b %Y").date()
    except ValueError:
        return None
    as_of_raw = data.get("_as_of")
    as_of = None
    if isinstance(as_of_raw, datetime):
        as_of = as_of_raw.date()
    elif isinstance(as_of_raw, str):
        try:
            as_of = datetime.fromisoformat(as_of_raw).date()
        except ValueError:
            as_of = None
    as_of = as_of or datetime.now(timezone.utc).date()
    if observed >= as_of:
        return 0
    days = 0
    cursor = observed
    while cursor < as_of:
        cursor += timedelta(days=1)
        if cursor.weekday() < 5:
            days += 1
    # Akış T günü kapanıştan sonra yayımlanır; T+1 normaldir.
    return max(0, days - 1)


def _build_liquidity_factor(data: dict) -> dict:
    dxy = _num(data, "DXY")
    dxy_change = _num(data, "DXY_C")
    us10y = _num(data, "US10Y")
    us10y_change = _num(data, "US10Y_C")
    etf_flow = _etf_flow_value(data)
    stable_cd = _percent_level(data, "STABLE_C_D")
    usdt_d = _percent_level(data, "USDT_D")

    metrics = [
        _metric("ETF akislari", data.get("ETF_FLOW_TOTAL"), _linear_score(etf_flow, -250, 250), 0.30),
        _metric("DXY seviyesi", data.get("DXY"), _linear_score(dxy, 96, 106, inverse=True), 0.16),
        _metric("DXY trendi", data.get("DXY_C"), _trend_score(dxy_change, favorable_up=False, scale=1.2), 0.10),
        _metric("US10Y", data.get("US10Y"), _linear_score(us10y, 3.4, 5.2, inverse=True), 0.14),
        _metric("Yield trendi", data.get("US10Y_C"), _trend_score(us10y_change, favorable_up=False, scale=2.0), 0.08),
        _metric("Stable.C.D", data.get("STABLE_C_D"), _linear_score(stable_cd, 6.0, 15.0, inverse=True), 0.10),
        _metric("USDT.D", data.get("USDT_D"), _linear_score(usdt_d, 4.5, 9.0, inverse=True), 0.12),
    ]
    score = _weighted_metric_score(metrics)
    trend_mix = _weighted_mean(
        [
            (_trend_score(dxy_change, favorable_up=False, scale=1.2), 0.4),
            (_trend_score(us10y_change, favorable_up=False, scale=2.0), 0.3),
            (_trend_score(etf_flow, favorable_up=True, scale=120), 0.3),
        ]
    )
    delta_7d = _delta_from_trend(_or_neutral(trend_mix))
    summary = "ETF akimlari ve dolar/yield baskisi likidite rejimini belirliyor."
    factor = {
        "key": "liquidity",
        "label": "Liquidity",
        "score": score,
        "weight": FACTOR_WEIGHTS["liquidity"],
        "delta_7d": delta_7d,
        "trend": "up" if delta_7d > 1 else "down" if delta_7d < -1 else "flat",
        "summary": summary,
        "drivers": _top_drivers(metrics),
        "metrics": metrics,
    }
    return _finalize_factor(factor, metrics)


def _build_volatility_factor(data: dict) -> dict:
    vix = _num(data, "VIX")
    vix_change = _num(data, "VIX_C")
    btc_change = _num(data, "BTC_C")
    btc_7d = _num(data, "BTC_7D")
    # SA-14: İki girdiden biri eksikse hızlanma hesaplanmaz (önceden 0 → skor 100 oluyordu).
    accel = abs(btc_change - (btc_7d / 7)) if btc_change is not None and btc_7d is not None else None

    metrics = [
        _metric("VIX seviyesi", data.get("VIX"), _linear_score(vix, 12, 40, inverse=True), 0.42),
        _metric("VIX trendi", data.get("VIX_C"), _trend_score(vix_change, favorable_up=False, scale=6.0), 0.12),
        _metric(
            "BTC 24s oynaklik",
            data.get("BTC_C"),
            _linear_score(abs(btc_change) if btc_change is not None else None, 0.5, 8.0, inverse=True),
            0.24,
        ),
        _metric(
            "BTC 7g hareketi",
            data.get("BTC_7D"),
            _linear_score(abs(btc_7d) if btc_7d is not None else None, 2.0, 18.0, inverse=True),
            0.14,
        ),
        _metric(
            "Vol hizlanmasi",
            f"{accel:.2f}%" if accel is not None else None,
            _linear_score(accel, 0.4, 5.0, inverse=True),
            0.08,
        ),
    ]
    score = _weighted_metric_score(metrics)
    trend_mix = _weighted_mean(
        [
            (_trend_score(vix_change, favorable_up=False, scale=6.0), 0.5),
            (_trend_score(-abs(btc_change), favorable_up=True, scale=4.0) if btc_change is not None else None, 0.5),
        ]
    )
    delta_7d = _delta_from_trend(_or_neutral(trend_mix))
    factor = {
        "key": "volatility",
        "label": "Volatility",
        "score": score,
        "weight": FACTOR_WEIGHTS["volatility"],
        "delta_7d": delta_7d,
        "trend": "up" if delta_7d > 1 else "down" if delta_7d < -1 else "flat",
        "summary": "Kontrollu vol pozitif; sikisan veya sok tipi vol ise rejimi kirilganlastiriyor.",
        "drivers": _top_drivers(metrics),
        "metrics": metrics,
    }
    return _finalize_factor(factor, metrics)


def _build_positioning_factor(data: dict) -> dict:
    funding = _num(data, "FR")
    ls_ratio = _num(data, "LS_Ratio")
    taker = _num(data, "Taker")
    open_interest = _num(data, "OI")
    btc_change = _num(data, "BTC_C")
    etf_flow = _etf_flow_value(data)

    # SA-15 benzeri: BTC veya ETF verisi yoksa uyum metriği hesaplanmaz.
    divergence_score: int | None = None
    if etf_flow is not None and btc_change is not None:
        if btc_change > 0 and etf_flow > 0:
            divergence_score = 80  # BTC yukarı + ETF girişi: güçlü uyum
        elif btc_change > 0 and etf_flow < 0:
            divergence_score = 28  # BTC yukarı + ETF çıkışı: divergence (dikkat)
        elif btc_change < 0 and etf_flow > 0:
            divergence_score = 62  # BTC aşağı + ETF girişi: dip alımı olabilir
        elif btc_change < 0 and etf_flow < 0:
            divergence_score = 22  # BTC aşağı + ETF çıkışı: bearish uyum
        else:
            divergence_score = 50

    metrics = [
        _metric("Funding dengesi", data.get("FR"), _funding_score(funding), 0.30),
        _metric("L/S dengesi", data.get("LS_Ratio"), _balance_score(ls_ratio, **LS_BALANCE), 0.24),
        _metric("Taker akis", data.get("Taker"), _balance_score(taker, **TAKER_BALANCE), 0.20),
        # SA-30: Tek borsa OI seviyesi; yön bilgisi (OI değişimi × fiyat) olmadığı için sınırlı bir proxy.
        _metric("Open interest", data.get("OI"), _linear_score(open_interest, 20_000, 80_000, inverse=True), 0.16),
        _metric(
            "Fiyat-akis uyumu",
            f"BTC {_display(data.get('BTC_C'))} | ETF {_display(data.get('ETF_FLOW_TOTAL'))}",
            divergence_score,
            0.10,
        ),
    ]
    score = _weighted_metric_score(metrics)
    crowding_balance = _weighted_mean(
        [
            (_funding_score(funding), 0.4),
            (_balance_score(ls_ratio, **LS_BALANCE), 0.35),
            (_balance_score(taker, **TAKER_BALANCE), 0.25),
        ]
    )
    crowding_pressure = 100 - _or_neutral(crowding_balance)
    delta_7d = -int(round((crowding_pressure - 40) / 8)) if crowding_balance is not None else 0
    factor = {
        "key": "positioning",
        "label": "Positioning",
        "score": score,
        "weight": FACTOR_WEIGHTS["positioning"],
        "delta_7d": delta_7d,
        "trend": "up" if delta_7d > 1 else "down" if delta_7d < -1 else "flat",
        "summary": "Kalabalik trade ve squeeze riski burada olculuyor; bullish olmak otomatik yuksek puan vermiyor.",
        "drivers": _top_drivers(metrics),
        "metrics": metrics,
    }
    return _finalize_factor(factor, metrics)


def _share_score(pos: int, total: int, *, min_obs: int = 3, universe: int | None = None) -> int | None:
    """Pozitif payını 0-100 skora çevirir; yeterli gözlem yoksa None.

    universe verilirse pay evrene bölünür: gözlenmeyen üye pozitif sayılmaz (Faz 4 eksik veri
    politikası, en kötü durum). Tam gözlemde sonuç değişmez.
    """
    if total < min_obs:
        return None
    return _linear_score(pos / (universe or total), 0.2, 1.0)


def _build_macro_breadth_factor(data: dict) -> dict:
    spy_change = _num(data, "SPY_C")
    rsp_change = _num(data, "RSP_C")
    iwm_change = _num(data, "IWM_C")
    qqq_change = _num(data, "QQQ_C")
    sector_changes = [_num(data, key) for key in ("XLK_C", "XLF_C", "XLI_C", "XLE_C", "XLY_C")]
    cross_asset_changes = [_num(data, key) for key in ("SP500_C", "NASDAQ_C", "DAX_C", "FTSE_C", "NIKKEI_C")]

    equal_weight_spread = (rsp_change - spy_change) if rsp_change is not None and spy_change is not None else None
    small_cap_spread = (iwm_change - spy_change) if iwm_change is not None and spy_change is not None else None
    sector_positive, sector_total = _count_positive(*sector_changes)
    index_positive, index_total = _count_positive(*cross_asset_changes)
    mega_cap_gap = (qqq_change - rsp_change) if qqq_change is not None and rsp_change is not None else None

    sector_score = _share_score(sector_positive, sector_total, universe=len(sector_changes))
    index_score = _share_score(index_positive, index_total, universe=len(cross_asset_changes))

    metrics = [
        _metric(
            "Equal-weight participation",
            _display_spread("RSP", data.get("RSP_C"), "SPY", data.get("SPY_C")),
            _linear_score(equal_weight_spread, -2.5, 2.5),
            0.26,
        ),
        _metric(
            "Small-cap participation",
            _display_spread("IWM", data.get("IWM_C"), "SPY", data.get("SPY_C")),
            _linear_score(small_cap_spread, -3.0, 3.0),
            0.22,
        ),
        # SA-13: "0/5 pozitif" gerçek bir gözlemdir ve gösterilir; veri yoksa metrik unavailable.
        _metric(
            "Sector participation",
            f"{sector_positive}/{sector_total} sectors positive",
            sector_score,
            0.24,
            coverage_fraction=sector_total / 5,
        ),
        _metric(
            "Cross-index confirmation",
            f"{index_positive}/{index_total} indices positive",
            index_score,
            0.16,
            coverage_fraction=index_total / 5,
        ),
        _metric(
            "Mega-cap concentration",
            _display_spread("QQQ", data.get("QQQ_C"), "RSP", data.get("RSP_C")),
            _linear_score(mega_cap_gap, 0.0, 4.0, inverse=True),
            0.12,
        ),
    ]
    score = _weighted_metric_score(metrics)
    breadth_trend = _weighted_mean(
        [
            (_linear_score(equal_weight_spread, -2.5, 2.5), 0.35),
            (_linear_score(small_cap_spread, -3.0, 3.0), 0.25),
            (sector_score, 0.20),
            (index_score, 0.20),
        ]
    )
    delta_7d = _delta_from_trend(_or_neutral(breadth_trend))
    available_metrics = [m for m in metrics if _available(m)] or metrics
    factor = {
        "key": "macro_breadth",
        "label": "Macro Breadth",
        "score": score,
        "weight": 0.45,
        "delta_7d": delta_7d,
        "trend": "up" if delta_7d > 1 else "down" if delta_7d < -1 else "flat",
        "summary": "Makro risk katiliminin mega-cap disina, sektorlere ve small-cap'lere yayilip yayilmadigini olcer.",
        "drivers": _top_drivers(metrics),
        "metrics": metrics,
        "primary_support": max(available_metrics, key=lambda item: item["score"])["label"],
        "primary_risk": min(available_metrics, key=lambda item: item["score"])["label"],
        "proxy_note": "ETF ve cross-index proxy'leri kullaniliyor.",
    }
    return _finalize_factor(factor, metrics)


def _build_crypto_breadth_factor(data: dict) -> dict:
    """SA-11 / SA-12: Collinear ve stablecoin içeren oranlar yerine bağımsız iki ölçü.

    * BTC-dışı pay (stablecoin hariç): (TOTAL − BTC − Stable) / (TOTAL − Stable)
      TOTAL2/TOTAL ≡ 100 − BTC.D, TOTAL3/TOTAL ≡ 100 − BTC.D − ETH.D olduğundan bu dört metrik
      tek bir ölçüde birleştirildi; stablecoin payı çıkarılarak çöküşte "katılım genişliyor"
      yanılgısı giderildi.
    * Altcoin getiri genişliği: izlenen altcoinlerin yüzde kaçı BTC'den iyi performans gösteriyor.
    """
    warnings_list = data.setdefault("_score_warnings", [])
    total = _numeric_market_cap(data, "TOTAL_CAP", "TOTAL_CAP_NUM")
    total2 = _numeric_market_cap(data, "TOTAL2_CAP", "TOTAL2_CAP_NUM")
    others = _numeric_market_cap(data, "OTHERS_CAP", "OTHERS_CAP_NUM")
    stable = _finite(data.get("Total_Stable_Num"))
    if stable is None:
        stable = _numeric_market_cap(data, "Total_Stable", "Total_Stable_Num") if data.get("Total_Stable") else None
    stable_from_dominance = False
    if stable is None and total is not None:
        # İkinci kaynak: stablecoin dominansı (STABLE_C_D, %) × TOTAL.
        stable_dominance = _percent_level(data, "STABLE_C_D")
        if stable_dominance is not None and 0 < stable_dominance < 100:
            stable = total * stable_dominance / 100.0
            stable_from_dominance = True
    # Faz 4 (P5, P2): dominans türetimi farklı paydayla (Total_MCap) hesaplanır; aynı tanım değildir.
    # Skora girmez, stable bilinmiyormuş gibi davranılır; değer yalnızca "≈ tahmini" gösterilir.
    estimated_stable = stable if stable_from_dominance else None
    if stable_from_dominance:
        stable = None
    btc_change = _num(data, "BTC_C")

    # TOTAL2/TOTAL ve TOTAL3/TOTAL oranları imkânsız değer kontrolü (clamp alarmı) için hâlâ hesaplanır.
    _bounded_ratio_pct(total2, total, "TOTAL2/TOTAL", warnings_list)
    _bounded_ratio_pct(_numeric_market_cap(data, "TOTAL3_CAP", "TOTAL3_CAP_NUM"), total, "TOTAL3/TOTAL", warnings_list)

    ex_stable_alt_share = None
    alt_share_label = "BTC-disi pay (stable haric)"
    if total is not None and total2 is not None:
        if stable is not None and 0 < stable < total2:
            ex_stable_alt_share = _bounded_ratio_pct(
                total2 - stable, total - stable, "Ex-stable alt share", warnings_list
            )
        else:
            # K9 / Y-3: stable dahil oran aynı tanım değil (çöküşte yukarı yanlı); skora girmez.
            warnings_list.append("Stablecoin market cap unavailable; non-BTC share (ex-stable) excluded from scoring.")
    stable_known = total is not None and stable is not None and 0 < stable < total
    others_base = (total - stable) if stable_known else total
    others_ratio = (
        _bounded_ratio_pct(others, others_base, "OTHERS share", warnings_list) if others is not None else None
    )

    beat_count = 0
    alt_total = 0
    if btc_change is not None:
        for symbol in ALT_BREADTH_SYMBOLS:
            alt_change = _num(data, f"{symbol}_C")
            if alt_change is None:
                continue
            alt_total += 1
            if alt_change > btc_change:
                beat_count += 1
    alt_breadth_score = _share_score(beat_count, alt_total, min_obs=4)
    if alt_breadth_score is not None:
        # %50 BTC'den iyi = nötr (50); hepsi iyi = 100; hiçbiri = 0. Gözlenmeyen alt BTC'den
        # iyi sayılmaz (Faz 4 eksik veri politikası); tam gözlemde payda alt_total ile aynıdır.
        alt_breadth_score = clamp_score((beat_count / len(ALT_BREADTH_SYMBOLS)) * 100)

    metrics = [
        _metric(
            alt_share_label,
            f"{ex_stable_alt_share:.1f}%" if ex_stable_alt_share is not None else None,
            _linear_score(ex_stable_alt_share, 28, 55),
            0.45,
            coverage_fraction=1.0 if stable_known else 0.8,
        ),
        _metric(
            "OTHERS payi",
            f"{others_ratio:.1f}%" if others_ratio is not None else None,
            _linear_score(others_ratio, 4, 16),
            0.20,
            coverage_fraction=1.0 if stable_known else 0.9,
        ),
        _metric(
            "Altcoin getiri genisligi",
            f"{beat_count}/{alt_total} alt BTC'den iyi" if alt_total else None,
            alt_breadth_score,
            0.35,
            coverage_fraction=alt_total / len(ALT_BREADTH_SYMBOLS),
        ),
    ]
    if estimated_stable is not None and total2 is not None and 0 < estimated_stable < total2:
        estimate = (total2 - estimated_stable) / (total - estimated_stable) * 100.0
        metrics[0]["display"] = f"≈ {estimate:.1f}% (tahmini)"
        metrics[0]["estimated"] = True
    score = _weighted_metric_score(metrics)
    breadth_trend = _weighted_mean([(alt_breadth_score, 0.6), (_linear_score(ex_stable_alt_share, 28, 55), 0.4)])
    delta_7d = _delta_from_trend(_or_neutral(breadth_trend))
    available_metrics = [m for m in metrics if _available(m)] or metrics
    factor = {
        "key": "crypto_breadth",
        "label": "Crypto Breadth",
        "score": score,
        "weight": 0.55,
        "delta_7d": delta_7d,
        "trend": "up" if delta_7d > 1 else "down" if delta_7d < -1 else "flat",
        "summary": "Kripto hareketinin BTC disina (stablecoin haric) ve altcoin getirilerine yayilip yayilmadigini olcer.",
        "drivers": _top_drivers(metrics),
        "metrics": metrics,
        "primary_support": max(available_metrics, key=lambda item: item["score"])["label"],
        "primary_risk": min(available_metrics, key=lambda item: item["score"])["label"],
        "proxy_note": "Stablecoin haric BTC-disi pay, OTHERS payi ve altcoin/BTC getiri genisligi kullaniliyor.",
    }
    return _finalize_factor(factor, metrics)


def _build_participation_factor(data: dict) -> dict:
    macro = _build_macro_breadth_factor(data)
    crypto = _build_crypto_breadth_factor(data)
    both_available = macro["available"] and crypto["available"]
    divergence = abs(macro["score"] - crypto["score"]) if both_available else None
    # Faz 4 (P2): kısmi kapsamda uyum, ayrışmanın en kötü durum sınırıyla hesaplanır.
    gap_bound = _breadth_gap_bound(macro, crypto)
    alignment_score = _linear_score(gap_bound, 8, 35, inverse=True) if gap_bound is not None else None

    base_score = _weighted_mean(
        [
            (macro["score"] if macro["available"] else None, 0.45),
            (crypto["score"] if crypto["available"] else None, 0.55),
        ]
    )
    if alignment_score is None:
        # Eksik veri politikası (Faz 4): kullanılamayan cephe ve hesaplanamayan uyum MISSING_METRIC_SCORE ile girer.
        worst_base = (_or_missing(macro) * 0.45) + (_or_missing(crypto) * 0.55)
        score = clamp_score((worst_base * 0.88) + (MISSING_METRIC_SCORE * 0.12))
    else:
        score = clamp_score((base_score * 0.88) + (alignment_score * 0.12))
    delta_7d = _delta_from_trend(_or_neutral(base_score))
    # Etiket düzeltmesi (formül #10): ağırlıklar .88·(.45/.55) ve .12 olarak gösterilir.
    metrics = [
        {
            "label": "Macro Breadth",
            "display": f"{macro['score']}/100 | {macro['state']}" if macro["available"] else PLACEHOLDER,
            "score": macro["score"],
            "weight": round(0.45 * 0.88, 3),
            "available": macro["available"],
        },
        {
            "label": "Crypto Breadth",
            "display": f"{crypto['score']}/100 | {crypto['state']}" if crypto["available"] else PLACEHOLDER,
            "score": crypto["score"],
            "weight": round(0.55 * 0.88, 3),
            "available": crypto["available"],
        },
        {
            "label": "Participation alignment",
            "display": f"Gap {divergence} puan" if divergence is not None else PLACEHOLDER,
            "score": alignment_score if alignment_score is not None else 50,
            "weight": 0.12,
            "available": alignment_score is not None,
        },
    ]
    if divergence is not None and divergence >= 22:
        summary = "Macro ve crypto katilimi ayrisiyor; tek cepheden gelen risk-alimi kirilgan olabilir."
    elif not both_available:
        summary = "Katilim verisi eksik; yalnizca mevcut cephe (macro veya crypto) skora yansitildi."
    elif score >= 65:
        summary = "Macro ve crypto katilimi birlikte destek veriyor; risk rejimi daha saglikli."
    else:
        summary = "Katilim karisik; hem macro hem crypto tarafinda tam bir senkron yok."
    coverage = (macro["coverage"] * 0.45) + (crypto["coverage"] * 0.55)
    factor = {
        "key": "participation",
        "label": "Composite Participation",
        "score": score,
        "weight": FACTOR_WEIGHTS["participation"],
        "delta_7d": delta_7d,
        "trend": "up" if delta_7d > 1 else "down" if delta_7d < -1 else "flat",
        "summary": summary,
        "drivers": [
            f"Macro Breadth {_factor_state(macro['score'], macro['available']).lower()} ({fmt_score(macro['score'], macro['available'])})",
            f"Crypto Breadth {_factor_state(crypto['score'], crypto['available']).lower()} ({fmt_score(crypto['score'], crypto['available'])})",
            f"Macro/Crypto alignment {fmt_score(alignment_score)}",
        ],
        "metrics": metrics,
        "subfactors": {"macro": macro, "crypto": crypto},
        "coverage": round(coverage, 3),
        # Y-1 / K8: kapsam kuralı istisnasız (diğer faktörlerdeki _finalize_factor ile aynı).
        "available": (macro["available"] or crypto["available"]) and coverage >= MIN_FACTOR_COVERAGE,
        "confidence": clamp_score(coverage * 100),
    }
    factor["confidence_label"] = _confidence_label(factor["confidence"])
    factor["state"] = _factor_state(score, factor["available"])
    return factor


def _regime_band(score: int) -> str:
    if score <= 20:
        return "Panic / Risk-Off"
    if score <= 40:
        return "Defensive"
    if score <= 60:
        return "Neutral / Mixed"
    if score <= 80:
        return "Constructive Risk-On"
    return "Strong Risk-On / Euphoric"


def _fragility_label(score: int) -> str:
    if score >= 75:
        return "Elevated Fragility"
    if score >= 55:
        return "Fragile"
    if score >= 35:
        return "Manageable"
    return "Stable"


# Eksik girdi politikası (Faz 4, en kötü durum): değerlendirilemeyen bayrak, eksik girdinin onu
# tetikleyebileceği en kötü değerle değerlendirilir. Değerler ilgili eşiklerin hepsini aşan
# temsilcilerdir; tam veride kullanılmazlar. BTC değişimi iki yönde bayrak ürettiği için ikisi de denenir.
_FRAGILITY_WORST_CASE = {
    "funding": FUNDING_EXTREME_ABOVE + 1.0,
    "ls_ratio": 1.23,
    "taker": 1.13,
    "vix": 30.0,
    "vix_change": 1.0,
    "etf_flow": -1.0,
    "usdt_d": 7.5,
    "dxy": 103.0,
}
_FRAGILITY_WORST_BTC_CHANGES = (-4.0, 2.01)


def _fragility_points(values: dict, structure: dict) -> tuple[int, list[str]]:
    """Somut girdilerle kırılganlık puanı; ``None`` girdi bayrağı tetiklemez."""
    funding = values["funding"]
    ls_ratio = values["ls_ratio"]
    taker = values["taker"]
    vix = values["vix"]
    vix_change = values["vix_change"]
    btc_change = values["btc_change"]
    etf_flow = values["etf_flow"]
    usdt_d = values["usdt_d"]
    dxy = values["dxy"]

    score = 0
    flags = []

    funding_extreme = funding is not None and funding > FUNDING_EXTREME_ABOVE
    funding_caution = funding is not None and (
        funding > FUNDING_CAUTION_ABOVE or funding < FUNDING_NEGATIVE_CAUTION_BELOW
    )
    if funding_extreme and ls_ratio is not None and ls_ratio > FRAGILITY_LS["crowded_with_extreme_funding_above"]:
        score += 20
        flags.append("Long positioning kalabaliklasiyor (asiri funding + L/S)")
    elif funding_caution:
        score += 12
        flags.append("Funding taban seviyesinden belirgin sapti")

    # Uç kalabalık eşikleri (faktör skorundaki yumuşak dengeden farklı olarak eşik aşımı bilgisi).
    if ls_ratio is not None and (
        ls_ratio > FRAGILITY_LS["imbalance_above"] or ls_ratio < FRAGILITY_LS["imbalance_below"]
    ):
        score += 10
        flags.append("Long/short dengesi bozuluyor")

    if taker is not None and (taker > FRAGILITY_TAKER["imbalance_above"] or taker < FRAGILITY_TAKER["imbalance_below"]):
        score += 12
        flags.append("Taker akis tek yone yigiliyor")

    if (
        ls_ratio is not None
        and taker is not None
        and ls_ratio > FRAGILITY_LS["momentum_crowded_above"]
        and taker > FRAGILITY_TAKER["momentum_crowded_above"]
    ):
        score += 8
        flags.append("Momentum longlari asiri kalabalik")

    if vix is not None and vix >= 24 and vix_change is not None and vix_change > 0:
        score += 12 if vix >= 30 else 8
        flags.append("Vol rejimi stresli ve yukseliyor")

    if btc_change is not None and btc_change <= -4:
        score += 10
        flags.append("Sok tipi fiyat dususu")

    if structure["participation_divergence"]:
        score += 10
        flags.append("Macro ve crypto katilimi ayrisiyor")

    if structure["liquidity_over_positioning"]:
        score += 12
        flags.append("Likidite var ama positioning asiri kalabalik")

    if structure["positioning_crowded"] and btc_change is not None and btc_change > 2:
        score += 10
        flags.append("Yukselis kalabalik trade ile devam ediyor")

    if etf_flow is not None and btc_change is not None and etf_flow < 0 and btc_change > 0:
        score += 10
        flags.append("Fiyat-akis ayrismasi var")

    if (usdt_d is not None and usdt_d >= 7.5) or (dxy is not None and dxy >= 103):
        score += 8
        flags.append("Savunmaci nakit talebi yukseliyor")

    return score, flags


def _build_fragility(factors: dict[str, dict], data: dict) -> dict:
    """Kırılganlık bindirmesi.

    SA-21: Önceki sürüm VIX seviyesini (volatility faktöründe %42 ağırlık) ve breadth<45 eşiklerini
    (participation + confidence + MQS) ikinci/üçüncü kez sayıyordu; bu bayraklar kaldırıldı.
    VIX yalnızca "yüksek VE yükselen" şok dinamiği olarak; positioning yalnızca uç eşik aşımı ve
    kombinasyonlar olarak puanlanır.
    SA-33: Büyük hareketler simetrik cezalandırılmıyor; yalnızca şok tipi düşüş bayrak üretir.
    SA-09: Funding eşikleri ölçeğe uygun (taban ≈ +0.01%).
    Faz 4 (P2): Eksik girdi kırılganlığı düşüremez; eksik girdi ya da kullanılamaz faktör,
    bayrağı tetikleyebileceği en kötü değerle değerlendirilir (``imputed`` listesinde görünür).
    """
    values = {
        "funding": _num(data, "FR"),
        "ls_ratio": _num(data, "LS_Ratio"),
        "taker": _num(data, "Taker"),
        "vix": _num(data, "VIX"),
        "vix_change": _num(data, "VIX_C"),
        "btc_change": _num(data, "BTC_C"),
        "etf_flow": _etf_flow_value(data),
        "usdt_d": _percent_level(data, "USDT_D"),
        "dxy": _num(data, "DXY"),
    }
    imputed = [name for name, value in values.items() if value is None]

    participation = factors["participation"]
    macro_sub = participation["subfactors"]["macro"]
    crypto_sub = participation["subfactors"]["crypto"]
    liquidity = factors["liquidity"]
    positioning = factors["positioning"]
    for name, available in (
        ("macro_breadth", macro_sub["available"]),
        ("crypto_breadth", crypto_sub["available"]),
        ("liquidity", liquidity["available"]),
        ("positioning", positioning["available"]),
    ):
        if not available:
            imputed.append(name)

    gap_bound = _breadth_gap_bound(macro_sub, crypto_sub)
    structure = {
        "participation_divergence": gap_bound is None or gap_bound >= 20,
        # Bu bayrak yüksek likiditede tetiklenir; eksik metrik likidite skorunu düşürdüğü için
        # gözlenmeyen kapsam kadar üst sınır (skor + 100·(1−kapsam)) kullanılır.
        "liquidity_over_positioning": (not liquidity["available"] or _upper_bound(liquidity) > 60)
        and (not positioning["available"] or positioning["score"] < 45),
        "positioning_crowded": not positioning["available"] or positioning["score"] < 40,
    }

    worst = {name: (_FRAGILITY_WORST_CASE.get(name) if value is None else value) for name, value in values.items()}
    btc_candidates = _FRAGILITY_WORST_BTC_CHANGES if values["btc_change"] is None else (values["btc_change"],)
    score, flags = max(
        (_fragility_points(dict(worst, btc_change=btc), structure) for btc in btc_candidates),
        key=lambda item: item[0],
    )

    fragility = clamp_score(score)
    if imputed and score > 0:
        flags.insert(0, f"Eksik girdi en kotu durumla sayildi: {', '.join(imputed)}")
    if not flags:
        flags.append("Belirgin kirilganlik birikimi yok")

    return {
        "score": fragility,
        "label": _fragility_label(fragility),
        "flags": flags[:4],
        "imputed": imputed,
    }


def build_regime_scores(data: dict) -> dict:
    factors = {
        "liquidity": _build_liquidity_factor(data),
        "volatility": _build_volatility_factor(data),
        "positioning": _build_positioning_factor(data),
        "participation": _build_participation_factor(data),
    }

    for factor in factors.values():
        # SA-58: Katkılar toplamdan önce yuvarlanmıyor; yalnızca gösterim için yuvarlanır.
        factor["contribution_raw"] = factor["score"] * factor["weight"] if factor["available"] else 0.0
        factor["contribution"] = round(factor["contribution_raw"], 1)
        factor["weight_pct"] = int(round(factor["weight"] * 100))
        factor["trend_text"] = _factor_trend_text(factor["delta_7d"])
        available_metrics = [m for m in factor["metrics"] if _available(m)] or factor["metrics"]
        factor.setdefault("primary_support", max(available_metrics, key=lambda item: item["score"])["label"])
        factor.setdefault("primary_risk", min(available_metrics, key=lambda item: item["score"])["label"])
        factor["primary_support"] = max(available_metrics, key=lambda item: item["score"])["label"]
        factor["primary_risk"] = min(available_metrics, key=lambda item: item["score"])["label"]

    available_factors = {key: factor for key, factor in factors.items() if factor["available"]}
    unavailable_keys = [key for key, factor in factors.items() if not factor["available"]]
    available_weight = sum(factor["weight"] for factor in available_factors.values())
    regime_available = len(unavailable_keys) <= MAX_UNAVAILABLE_FACTORS and available_weight > 0

    # SA-01 + Faz 4 eksik veri politikası: kullanılamayan faktör ağırlığıyla birlikte 0 katkı verir
    # (yeniden normalizasyon yok); tam veride sonuç değişmez.
    total_factor_weight = sum(factor["weight"] for factor in factors.values())
    if available_weight > 0:
        base_score = clamp_score(sum(f["contribution_raw"] for f in available_factors.values()) / total_factor_weight)
    else:
        base_score = MISSING_METRIC_SCORE
    fragility = _build_fragility(factors, data)
    penalty = round(fragility["score"] * 0.18, 1)
    overall = clamp_score(base_score - fragility["score"] * 0.18)
    ranked = list(available_factors.values()) or list(factors.values())
    dominant_driver = max(ranked, key=lambda factor: factor["contribution_raw"])
    weakest_driver = min(ranked, key=lambda factor: factor["score"])
    regime_band = _regime_band(overall) if regime_available else UNAVAILABLE_BAND

    if not regime_available:
        overlay = "Veri Yetersiz"
    elif overall >= 61 and fragility["score"] >= 70:
        overlay = "Risk-On but Crowded"
    elif overall >= 50 and fragility["score"] >= 50:
        overlay = "Constructive but Fragile"
    elif overall <= 40 and factors["liquidity"]["delta_7d"] > 2:
        overlay = "Defensive with Improving Liquidity"
    elif overall <= 40 and fragility["score"] <= 35:
        overlay = "Defensive but Stabilizing"
    elif 41 <= overall <= 60 and fragility["score"] >= 55:
        overlay = "Mixed with Hidden Stress"
    else:
        overlay = regime_band

    if not regime_available:
        bias = "Veri yetersiz; rejim skoru yorumlanmamali ve karar uretilmez."
    elif overall >= 75 and fragility["score"] <= 40:
        bias = "Risk alimi destekleniyor; momentum genis tabanli kaliyor."
    elif overall >= 60 and fragility["score"] <= 60:
        bias = "Risk-on korunabilir ama teyit secici aranmali."
    elif overall >= 60:
        bias = "Yapıcı rejim var ancak crowding ve vol nedeniyle taktik kalmak gerekiyor."
    elif overall >= 45:
        bias = "Kararsiz rejim; teyit gelmeden agresif pozisyon almak icin erken."
    elif factors["liquidity"]["delta_7d"] > 2:
        bias = "Savunmaci kal ama likidite iyilesmesini yakindan izle."
    else:
        bias = "Savunmaci durus daha dogru; internaller net sekilde toparlanmadi."

    invalidate_conditions = []
    macro_breadth_factor = factors["participation"]["subfactors"]["macro"]
    crypto_breadth_factor = factors["participation"]["subfactors"]["crypto"]
    if unavailable_keys:
        invalidate_conditions.append(
            "Veri kapsami yetersiz faktorler: " + ", ".join(factors[key]["label"] for key in unavailable_keys) + "."
        )
    # Faz 4 eksik veri politikası: kullanılamayan bileşen koşulu tetiklemiş sayılır (koşul sayısı düşemez).
    if not macro_breadth_factor["available"] or macro_breadth_factor["score"] < 50:
        invalidate_conditions.append("Macro breadth zayiflarsa risk-on tezi sadece mega-cap omuzlarinda kalir.")
    if not crypto_breadth_factor["available"] or crypto_breadth_factor["score"] < 50:
        invalidate_conditions.append("Crypto breadth 50 altinda kalirsa hareket BTC-odakli ve dar tabanli hale gelir.")
    breadth_gap = _breadth_gap_bound(macro_breadth_factor, crypto_breadth_factor)
    if breadth_gap is None or breadth_gap >= 20:
        invalidate_conditions.append(
            "Macro ve crypto katilimi daha fazla ayrisirse composite participation kirilganlasir."
        )
    if not factors["volatility"]["available"] or factors["volatility"]["score"] < 55:
        invalidate_conditions.append(f"VIX {_display(data.get('VIX'))} uzerinde yukselmeye devam ederse stres artar.")
    if not factors["positioning"]["available"] or factors["positioning"]["score"] < 50:
        invalidate_conditions.append("Funding, L/S ve taker tek yone daha fazla yigilirsa crowding artar.")
    if not factors["liquidity"]["available"] or factors["liquidity"]["score"] < 55:
        invalidate_conditions.append("ETF akisi zayiflar ve DXY sert yukselirse likidite desteği kaybolur.")
    if not invalidate_conditions:
        invalidate_conditions.append("Belirgin invalidate kosulu yok; mevcut rejim saglikli gorunuyor.")

    confidence = _regime_confidence_score(factors, overall, fragility, invalidate_conditions)
    data_coverage = clamp_score(
        sum(factor["confidence"] * factor["weight"] for factor in factors.values())
        / sum(factor["weight"] for factor in factors.values())
    )

    watch_next = [
        f"ETF akisi {_display(data.get('ETF_FLOW_TOTAL'))} ve DXY {_display(data.get('DXY'))}",
        f"Funding {_display(data.get('FR'))} | L/S {_display(data.get('LS_Ratio'))} | Taker {_display(data.get('Taker'))}",
        f"Macro breadth RSP {_display(data.get('RSP_C'))} | IWM {_display(data.get('IWM_C'))} | SPY {_display(data.get('SPY_C'))}",
        f"Crypto breadth TOTAL3 {_display(data.get('TOTAL3_CAP'))} | BTC Dom {_display(data.get('Dom'))} | VIX {_display(data.get('VIX'))}",
    ]

    return {
        "overall": overall,
        "available": regime_available,
        "unavailable_factors": [factors[key]["label"] for key in unavailable_keys],
        "base_score": base_score,
        "penalty": penalty,
        "regime_band": regime_band,
        "overlay": overlay,
        "fragility": fragility,
        # Faz 5 (P1): kullanılamaz rejimde baskın sürücü / zayıf halka üretilmez.
        "dominant_driver": dominant_driver["label"] if regime_available else None,
        "weakest_driver": weakest_driver["label"] if regime_available else None,
        "summary": (
            f"{dominant_driver['label']} rejimi tasiyor, {weakest_driver['label']} ise en zayif halka."
            if regime_available
            else "Veri kapsami yetersiz; rejim siniflandirmasi yapilmadi."
        ),
        "confidence": confidence,
        "confidence_label": _regime_confidence_label(confidence, fragility["score"]),
        "data_coverage": data_coverage,
        "calibration_note": UNCALIBRATED_NOTE,
        "bias": bias,
        "invalidate_conditions": invalidate_conditions[:3],
        "watch_next": watch_next,
        "subscores": {
            "Liquidity": factors["liquidity"]["score"],
            "Volatility": factors["volatility"]["score"],
            "Positioning": factors["positioning"]["score"],
            "Participation": factors["participation"]["score"],
        },
        "factors": list(factors.values()),
        "participation": factors["participation"],
    }


def build_scenario_matrix(data: dict) -> list[dict]:
    """SA-41: Order book duvarı yoksa ±%2 gibi uydurma seviyeler üretilmez."""
    support = _num(data, "Sup_Wall")
    resistance = _num(data, "Res_Wall")

    return [
        {
            "Scenario": "Bullish",
            "Trigger": f"Fiyat {resistance:,.0f} ustu kalirsa" if resistance else "Direnc seviyesi verisi yok",
            "Follow-through": f"ETF akisi {_display(data.get('ETF_FLOW_TOTAL'))} ve funding {_display(data.get('FR'))} destekleyici olmali",
        },
        {
            "Scenario": "Base",
            "Trigger": (
                f"Fiyat {support:,.0f} - {resistance:,.0f} araliginda kalirsa"
                if support and resistance
                else "Seviye verisi yok"
            ),
            "Follow-through": f"VIX {_display(data.get('VIX'))} ve USDT.D {_display(data.get('USDT_D'))} dengeyi korumali",
        },
        {
            "Scenario": "Bear",
            "Trigger": f"Fiyat {support:,.0f} alti kapanirsa" if support else "Destek seviyesi verisi yok",
            "Follow-through": f"Funding {_display(data.get('FR'))} ve ETF netflow {_display(data.get('ETF_FLOW_TOTAL'))} zayiflamayi teyit etmeli",
        },
    ]


def build_alerts(data: dict, thresholds: dict) -> list[dict]:
    alerts = []
    funding = parse_number(data.get("FR"))
    vix = parse_number(data.get("VIX"))
    etf_flow = etf_flow_if_fresh(data)  # O-15: bayat akış alarm üretmez
    dxy = parse_number(data.get("DXY"))

    funding_above = thresholds.get("funding_above")
    vix_above = thresholds.get("vix_above")
    etf_below = thresholds.get("etf_flow_below")
    dxy_above = thresholds.get("dxy_above")

    if funding is not None and funding_above is not None and funding > funding_above:
        alerts.append(
            {
                "title": "Funding alarmi",
                "detail": f"Funding {data.get('FR', PLACEHOLDER)} | esik {funding_above:.4f}",
                "level": "warning",
            }
        )
    if vix is not None and vix_above is not None and vix > vix_above:
        alerts.append(
            {
                "title": "VIX alarmi",
                "detail": f"VIX {data.get('VIX', PLACEHOLDER)} | esik {vix_above:.2f}",
                "level": "error",
            }
        )
    if etf_flow is not None and etf_below is not None and etf_flow < etf_below:
        alerts.append(
            {
                "title": "ETF alarmi",
                "detail": f"ETF netflow {data.get('ETF_FLOW_TOTAL', PLACEHOLDER)} | esik {etf_below:.1f}",
                "level": "error",
            }
        )
    if dxy is not None and dxy_above is not None and dxy > dxy_above:
        alerts.append(
            {
                "title": "DXY alarmi",
                "detail": f"DXY {data.get('DXY', PLACEHOLDER)} | esik {dxy_above:.2f} — güçlü dolar kripto için baskıcı",
                "level": "warning",
            }
        )

    return alerts


def build_pinned_metrics(data: dict, metric_keys: list[str]) -> list[tuple[str, str, str]]:
    items = []
    for key in metric_keys[:8]:
        label = METRIC_LABELS.get(key, key)
        value = data.get(key, PLACEHOLDER)
        delta_key = f"{key}_C"
        delta = data.get(delta_key, "") if delta_key in data else ""
        items.append((label, value, delta))
    return items


def build_daily_summary_markdown(
    data: dict, brief: dict, analytics: dict, alerts: list[dict], health_summary: dict
) -> str:
    lines = [
        "# Gunluk Ozet",
        "",
        f"- BTC: {data.get('BTC_P', PLACEHOLDER)} | 24s {data.get('BTC_C', PLACEHOLDER)}",
        (
            f"- Rejim skoru: {analytics['scores']['overall']}/100"
            if analytics["scores"].get("available", True)
            else "- Rejim skoru: VERI YETERSIZ"
        ),
        f"- Veri kalitesi uyarilari: {len(analytics.get('validation_warnings', []))}",
        f"- Likidite: {brief['liquidity']['title']}",
        f"- Pozisyonlanma: {brief['positioning']['title']}",
        f"- Odak seviye: {brief['focus']['detail']}",
        f"- Veri sagligi: {health_summary.get('healthy_sources', 0)} saglikli / {len(health_summary.get('failed_sources', []))} problemli / {len(health_summary.get('stale_sources', []))} stale",
        "",
        "## Neden boyle dusunuyorum?",
    ]
    for key in ["regime", "positioning", "liquidity", "focus"]:
        lines.append(f"- {brief[key]['title']}: " + " | ".join(brief[key].get("why", [])))
    if alerts:
        lines.extend(["", "## Aktif Alarmlar"])
        for alert in alerts:
            lines.append(f"- {alert['title']}: {alert['detail']}")
    lines.extend(["", "## Senaryo Matrisi"])
    for row in analytics["scenarios"]:
        lines.append(f"- {row['Scenario']}: {row['Trigger']} | {row['Follow-through']}")
    return "\n".join(lines)


def markdown_to_basic_pdf_bytes(markdown_text: str) -> bytes:
    safe_text = markdown_text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    lines = [line[:100] for line in safe_text.splitlines() if line.strip()]
    if not lines:
        lines = ["Gunluk Ozet"]

    content_lines = ["BT", "/F1 11 Tf", "50 780 Td"]
    first = True
    for line in lines[:45]:
        if first:
            content_lines.append(f"({line}) Tj")
            first = False
        else:
            content_lines.append("0 -16 Td")
            content_lines.append(f"({line}) Tj")
    content_lines.append("ET")
    stream = "\n".join(content_lines).encode("latin-1", errors="ignore")

    objects = []
    objects.append(b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n")
    objects.append(b"2 0 obj << /Type /Pages /Count 1 /Kids [3 0 R] >> endobj\n")
    objects.append(
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n"
    )
    objects.append(f"4 0 obj << /Length {len(stream)} >> stream\n".encode("latin-1") + stream + b"\nendstream endobj\n")
    objects.append(b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n")

    buffer = BytesIO()
    buffer.write(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(buffer.tell())
        buffer.write(obj)
    xref_pos = buffer.tell()
    buffer.write(f"xref\n0 {len(objects) + 1}\n".encode("latin-1"))
    buffer.write(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        buffer.write(f"{offset:010d} 00000 n \n".encode("latin-1"))
    buffer.write(f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF".encode("latin-1"))
    return buffer.getvalue()


REQUIRED_RISK_ON_OFF_FIELDS = {
    "global_score",
    "global_signal",
    "strict_score",
    "strict_signal",
    "live_score",
    "sync_q",
    "agree_q",
    "regions",
    "macro_stress",
    "phase",
    "side_bias",
    "playbook",
    "confidence_tier",
    "decomposition",
    "cross_asset_transmission",
    "ai_analysis",
}

TELEMETRY_METRIC_NAMES = {
    "validation_warning_count",
    "data_health_failed_source_count",
    "unknown_region_count",
    "region_coverage_score",
    "source_timestamp_span_seconds",
    "crypto_cap_ratio_clamp_count",
    "global_signal_flip_count",
    "decision_verdict_flip_count",
    "mqs_minus_ews_gap",
    "btc_nq_spread_pp",
    "macro_stress_score",
    "yfinance_failed_symbol_count",
}


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _health_entries(data: dict) -> dict:
    return data.get("_health", {}) or {}


def _failed_sources(data: dict) -> list[str]:
    """Yedeği de olmayan (veri hiç gelmeyen) kaynaklar; yedekten gelenler arıza sayılmaz."""
    failed, _covered = split_failures(_health_entries(data))
    return failed


def _source_timestamp_span_seconds(data: dict) -> float:
    timestamps = [
        parsed
        for entry in _health_entries(data).values()
        for parsed in [_parse_iso(entry.get("last_success_at") or entry.get("fetched_at"))]
        if parsed is not None
    ]
    if len(timestamps) < 2:
        return 0.0
    return max(0.0, (max(timestamps) - min(timestamps)).total_seconds())


def _yfinance_failed_symbol_count(data: dict) -> int:
    import re as _re

    failed_symbols: set[str] = set()
    for source, entry in _health_entries(data).items():
        if "yfinance" not in source.lower() or entry.get("ok"):
            continue
        error = str(entry.get("error", ""))
        failed_symbols.update(_re.findall(r"\b[A-Z][A-Z0-9_=.^^-]{1,12}\b(?=:)", error))
        failed_symbols.update(_re.findall(r"'([^']+)'", error))
    return len(failed_symbols)


def _collect_validation_warnings(data: dict, payload: dict) -> list[str]:
    warnings = list(data.get("_score_warnings", []))
    failed = _failed_sources(data)
    if failed:
        warnings.append(f"Veri gelmeyen kaynaklar (yedek de yok): {', '.join(failed)}.")
    span_seconds = _source_timestamp_span_seconds(data)
    if span_seconds > 900:
        warnings.append(f"Source timestamp span is {span_seconds:.0f}s; same-session comparability is reduced.")
    for region in payload.get("risk_on_off", {}).get("regions", []):
        warnings.extend(region.get("warnings", []))
    scores = payload.get("scores", {})
    for label in scores.get("unavailable_factors", []):
        warnings.append(f"Factor {label} has insufficient data coverage; excluded from overall score.")
    if scores and not scores.get("available", True):
        warnings.append("Regime score UNAVAILABLE: too many factors lack data; no trade verdict is produced.")
    verdict = payload.get("decision", {}).get("verdict", {})
    if verdict.get("risk_off_gate"):
        warnings.append("Structural regime and daily Global Risk-On/Off disagree; GO verdict downgraded to SELECTIVE.")
    return sorted(set(warnings))


def _validate_dashboard_payload(payload: dict) -> None:
    risk_payload = payload.get("risk_on_off", {})
    missing = sorted(REQUIRED_RISK_ON_OFF_FIELDS - set(risk_payload))
    if missing:
        raise KeyError(f"risk_on_off payload missing dashboard fields: {', '.join(missing)}")
    for region in risk_payload.get("regions", []):
        missing_region = {"coverage_quality", "confidence_tier", "weight_pct"} - set(region)
        if missing_region:
            raise KeyError(
                f"{region.get('name', 'region')} payload missing fields: {', '.join(sorted(missing_region))}"
            )


def _extract_score_value(payload: dict | None, dotted_path: str):
    current = payload or {}
    for part in dotted_path.split("."):
        if not isinstance(current, dict):
            return None
        current = current.get(part)
    return current


def _build_production_telemetry(data: dict, payload: dict, previous_payload: dict | None = None) -> dict:
    risk = payload.get("risk_on_off", {})
    decision = payload.get("decision", {})
    warnings = payload.get("validation_warnings", [])
    regions = risk.get("regions", [])
    failed_sources = _failed_sources(data)
    region_coverage = {region.get("name", "region"): region.get("coverage_score", 0) for region in regions}
    btc_nq = next(
        (
            item.get("spread")
            for item in risk.get("cross_asset_transmission", {}).get("items", [])
            if item.get("pair") == "BTC/NQ"
        ),
        None,
    )
    current_global_signal = risk.get("global_signal")
    previous_global_signal = _extract_score_value(previous_payload, "risk_on_off.global_signal")
    current_verdict = _extract_score_value(decision, "verdict.verdict_en") or _extract_score_value(
        decision, "verdict.verdict"
    )
    previous_verdict = _extract_score_value(previous_payload, "decision.verdict.verdict_en") or _extract_score_value(
        previous_payload, "decision.verdict.verdict"
    )
    score_warnings = data.get("_score_warnings", [])

    metrics = {
        "validation_warning_count": len(warnings),
        "data_health_failed_source_count": len(failed_sources),
        "unknown_region_count": sum(1 for region in regions if region.get("signal") == "UNKNOWN"),
        "region_coverage_score": region_coverage,
        "source_timestamp_span_seconds": round(_source_timestamp_span_seconds(data), 1),
        "crypto_cap_ratio_clamp_count": sum(1 for w in score_warnings if "outside 0-100" in w),
        "global_signal_flip_count": int(
            bool(previous_global_signal)
            and bool(current_global_signal)
            and previous_global_signal != current_global_signal
        ),
        "decision_verdict_flip_count": int(
            bool(previous_verdict) and bool(current_verdict) and previous_verdict != current_verdict
        ),
        "mqs_minus_ews_gap": (decision.get("mqs", {}).get("score", 0) - decision.get("ews", {}).get("score", 0)),
        "btc_nq_spread_pp": btc_nq,
        "macro_stress_score": risk.get("macro_stress", {}).get("score"),
        "yfinance_failed_symbol_count": _yfinance_failed_symbol_count(data),
    }
    missing = sorted(TELEMETRY_METRIC_NAMES - set(metrics))
    if missing:
        raise KeyError(f"telemetry payload missing metrics: {', '.join(missing)}")

    return {
        "metrics": metrics,
        "failed_sources": failed_sources,
        "data_quality_summary": {
            "validation_warning_count": metrics["validation_warning_count"],
            "failed_source_count": metrics["data_health_failed_source_count"],
            "unknown_region_count": metrics["unknown_region_count"],
            "timestamp_span_seconds": metrics["source_timestamp_span_seconds"],
            "coverage": risk.get("coverage", "-"),
        },
    }


def _alert(severity: str, code: str, message: str, value, threshold) -> dict:
    return {"severity": severity, "code": code, "message": message, "value": value, "threshold": threshold}


def _build_observability_alerts(telemetry: dict, payload: dict | None = None) -> list[dict]:
    metrics = telemetry.get("metrics", {})
    alerts = []
    scores = (payload or {}).get("scores", {})
    if scores and not scores.get("available", True):
        alerts.append(
            _alert(
                "critical",
                "REGIME_UNAVAILABLE",
                "Regime score is UNAVAILABLE because data coverage is insufficient; no verdict is published.",
                ", ".join(scores.get("unavailable_factors", [])),
                f"<= {MAX_UNAVAILABLE_FACTORS} unavailable factors",
            )
        )
    if metrics.get("unknown_region_count", 0) >= 2:
        alerts.append(
            _alert(
                "critical",
                "UNKNOWN_REGION_COVERAGE",
                "Two or more region cards are UNKNOWN; global risk confidence must be discounted.",
                metrics.get("unknown_region_count"),
                ">=2",
            )
        )
    if metrics.get("source_timestamp_span_seconds", 0) > 900:
        alerts.append(
            _alert(
                "warning",
                "SOURCE_TIMESTAMP_MISMATCH",
                "Source timestamps are outside same-session tolerance.",
                metrics.get("source_timestamp_span_seconds"),
                ">900",
            )
        )
    if metrics.get("crypto_cap_ratio_clamp_count", 0) > 0:
        alerts.append(
            _alert(
                "critical",
                "CRYPTO_RATIO_CLAMP",
                "At least one crypto market-cap ratio was impossible and had to be clamped.",
                metrics.get("crypto_cap_ratio_clamp_count"),
                ">0",
            )
        )
    if metrics.get("validation_warning_count", 0) > 0:
        alerts.append(
            _alert(
                "warning",
                "VALIDATION_WARNINGS_PRESENT",
                "Score payload contains validation warnings that should be visible to the operator.",
                metrics.get("validation_warning_count"),
                ">0",
            )
        )
    if metrics.get("decision_verdict_flip_count", 0) >= 3:
        alerts.append(
            _alert(
                "critical",
                "DECISION_VERDICT_FLIP_SPIKE",
                "Decision verdict flip count is anomalously high for the replay/live window.",
                metrics.get("decision_verdict_flip_count"),
                ">=3",
            )
        )
    if metrics.get("global_signal_flip_count", 0) >= 3:
        alerts.append(
            _alert(
                "critical",
                "GLOBAL_SIGNAL_FLIP_SPIKE",
                "Global signal flip count is anomalously high for the replay/live window.",
                metrics.get("global_signal_flip_count"),
                ">=3",
            )
        )
    if metrics.get("data_health_failed_source_count", 0) > 2:
        alerts.append(
            _alert(
                "warning",
                "FAILED_SOURCE_COUNT",
                "Multiple providers failed in this snapshot.",
                metrics.get("data_health_failed_source_count"),
                ">2",
            )
        )
    return alerts


def _provider_impact_for_source(source: str) -> dict:
    source_lower = source.lower()
    if "yfinance" in source_lower:
        if "indices" in source_lower:
            cards = ["ASIA", "EUROPE", "US FUTURES", "Global Risk On/Off"]
        elif "breadth" in source_lower or "etfs" in source_lower:
            cards = ["Macro Breadth", "Composite Participation", "MQS"]
        elif "commodities" in source_lower or "correlation" in source_lower:
            cards = ["Macro Stress Block", "Cross-Asset Transmission"]
        else:
            cards = ["Macro & Markets"]
        return {"source": source, "policy": "visible_fallback", "impacted_cards": cards}
    if source.startswith("FRED"):
        return {"source": source, "policy": "visible_fallback", "impacted_cards": ["Policy & Liquidity", "Data Atlas"]}
    if "market cap" in source.lower():
        return {
            "source": source,
            "policy": "fallback_then_warn",
            "impacted_cards": ["Crypto Breadth", "Composite Participation", "MQS"],
        }
    return {"source": source, "policy": "visible_warning", "impacted_cards": ["Data Quality"]}


def _build_provider_degradation_policy(data: dict, payload: dict) -> dict:
    failed = _failed_sources(data)
    policies = [_provider_impact_for_source(source) for source in failed]
    for region in payload.get("risk_on_off", {}).get("regions", []):
        if region.get("signal") == "UNKNOWN":
            policies.append(
                {
                    "source": f"{region.get('name')} coverage",
                    "policy": "force_unknown",
                    "impacted_cards": [region.get("name"), "Global Risk On/Off"],
                }
            )
    return {"mode": "visible_degradation" if policies else "normal", "policies": policies}


def _build_decision_explainability(payload: dict, telemetry: dict) -> dict:
    scores = payload.get("scores", {})
    decision = payload.get("decision", {})
    verdict = decision.get("verdict", {})
    risk = payload.get("risk_on_off", {})
    factors = scores.get("factors", [])
    factor_by_label = {factor.get("label"): factor for factor in factors}

    # SA-06: Eşik isabetleri artık verdict fonksiyonunun kendi döndürdüğü tetikleyicilerden okunur;
    # explainability ile karar aynı eşikleri (domain/thresholds.py) kullanır.
    threshold_hits = [dict(item) for item in verdict.get("triggers", [])]
    if telemetry.get("metrics", {}).get("unknown_region_count", 0):
        threshold_hits.append(
            {
                "code": "DATA_QUALITY_DISCOUNT",
                "value": telemetry["metrics"]["unknown_region_count"],
                "threshold": "unknown regions > 0",
            }
        )

    reason_codes = [item["code"] for item in threshold_hits]
    if not reason_codes:
        reason_codes.append("NO_MAJOR_THRESHOLD_HIT")
    reason_codes.append(f"VERDICT_{verdict.get('verdict_en', verdict.get('verdict', 'UNKNOWN')).replace(' ', '_')}")

    dominant_label = scores.get("dominant_driver")
    weakest_label = scores.get("weakest_driver")
    dominant = factor_by_label.get(dominant_label, {})
    weakest = factor_by_label.get(weakest_label, {})
    top_positive = [
        {"label": i.get("label"), "value": i.get("change"), "impact": i.get("impact")}
        for i in risk.get("drivers", [])[:3]
    ]
    top_negative = [
        {"label": i.get("label"), "value": i.get("change"), "impact": i.get("impact")}
        for i in risk.get("drags", [])[:3]
    ]

    return {
        "decision_reason_codes": reason_codes,
        "top_positive_drivers": top_positive,
        "top_negative_drivers": top_negative,
        "threshold_hits": threshold_hits,
        "guardrail_warnings": payload.get("validation_warnings", []),
        "data_quality_summary": telemetry.get("data_quality_summary", {}),
        "dominant_driver_reason": (
            f"{dominant_label} has the largest weighted contribution "
            f"({dominant.get('contribution', 0):.1f} pt at {dominant.get('weight_pct', 0)}% weight)."
            if dominant_label
            else None
        ),
        "weakest_link_reason": (
            f"{weakest_label} has the lowest factor score "
            f"({weakest.get('score', 0)}/100); it is the first place to watch for invalidation."
            if weakest_label
            else None
        ),
    }


def build_data_quality_summary(payload: dict) -> dict:
    """SA-04: UI, Telegram ve AI prompt'unun ortak kullandığı veri kalitesi özeti."""
    alerts = payload.get("observability_alerts", [])
    warnings = payload.get("validation_warnings", [])
    critical = [alert for alert in alerts if alert.get("severity") == "critical"]
    scores = payload.get("scores", {})
    if critical or not scores.get("available", True):
        level = "critical"
    elif warnings or alerts:
        level = "warning"
    else:
        level = "ok"
    return {
        "level": level,
        "warning_count": len(warnings),
        "critical_count": len(critical),
        "alert_count": len(alerts),
        "headline": (
            "Veri kalitesi kritik: skorlar kesin dil ile yorumlanmamali."
            if level == "critical"
            else f"Veri kalitesi: {len(warnings)} uyari." if level == "warning" else "Veri kalitesi: uyari yok."
        ),
        "warnings": warnings[:8],
        "critical_alerts": [alert.get("message") for alert in critical][:4],
        "data_coverage": scores.get("data_coverage"),
        "calibration_note": UNCALIBRATED_NOTE,
    }


def build_analytics_payload(data: dict, previous_payload: dict | None = None) -> dict:
    scores = build_regime_scores(data)
    risk_on_off = build_risk_on_off(data)
    payload = {
        "scores": scores,
        "scenarios": build_scenario_matrix(data),
        # SA-05: Karar motoru artık günlük Global Risk-On/Off sinyalini de girdi olarak alır.
        "decision": build_decision_verdict(data, scores, risk_on_off=risk_on_off),
        "risk_on_off": risk_on_off,
    }
    payload["validation_warnings"] = _collect_validation_warnings(data, payload)
    payload["telemetry"] = _build_production_telemetry(data, payload, previous_payload=previous_payload)
    payload["observability_alerts"] = _build_observability_alerts(payload["telemetry"], payload)
    payload["data_quality"] = build_data_quality_summary(payload)
    payload["provider_degradation"] = _build_provider_degradation_policy(data, payload)
    explainability = _build_decision_explainability(payload, payload["telemetry"])
    payload["decision"]["explainability"] = explainability
    payload["decision"].update(explainability)
    _validate_dashboard_payload(payload)
    return payload


# ??? DECISION VERDICT (MQS + EWS) ????????????????????????????????????????????
#
# MQS — Market Quality Score
#   "Piyasa ortamı işlem iin elverişli mi?"
#   Mevcut 4 faktrden tretilir; ağırlıklar biraz farklı yorumlanır.
#
# EWS — Execution Window Score
#   "Şu an işlem zamanlaması uygun mu?"
#   Kırılmalar tutunuyor mu, geri çekilmeler fırsat mı?
#   Order book + volatility + momentum odaklı.
#
# Verdict: EVET / DİKKAT / HAYIR
#


def _build_mqs(scores: dict) -> dict:
    """
    Market Quality Score — piyasa ortamının işlem için ne kadar elverişli olduğunu ölçer.

    SA-53: Rejimle aynı faktör ağırlıkları (domain/thresholds.FACTOR_WEIGHTS) kullanılır.
    SA-21: Fragility cezası MQS'ten çıkarıldı; fragility overall ve verdict kapısında zaten
    bulunduğu için üçüncü kez sayılmıyor. Yalnızca macro/crypto hizalama boşluğu cezası kalır.
    Kullanılamayan faktörler ağırlık dışı bırakılır.
    """
    factors = {f["key"]: f for f in scores["factors"]}

    components = []
    for key, label in (
        ("liquidity", "Liquidity"),
        ("volatility", "Volatility"),
        ("positioning", "Positioning"),
        ("participation", "Participation"),
    ):
        factor = factors[key]
        components.append(
            {
                "key": key,
                "label": label,
                "score": factor["score"],
                "weight": int(round(FACTOR_WEIGHTS[key] * 100)),
                "available": factor.get("available", True),
            }
        )

    base = _worst_case_mean([(c["score"] if c["available"] else None, FACTOR_WEIGHTS[c["key"]]) for c in components])
    base = MISSING_METRIC_SCORE if base is None else base

    macro_sub = scores["participation"]["subfactors"]["macro"]
    crypto_sub = scores["participation"]["subfactors"]["crypto"]
    # Faz 4 eksik veri politikası: kısmi kapsamda ayrışmanın en kötü durum sınırı kullanılır.
    # Cephelerden biri kullanılamıyorsa ayrışma bilinmez → en kötü durum (gap 100).
    gap = _breadth_gap_bound(macro_sub, crypto_sub)
    gap_penalty = max(0.0, ((100.0 if gap is None else gap) - 10) * 0.25)

    mqs = clamp_score(base - gap_penalty)
    observed = [c for c in components if c["available"]]
    ranked = observed or components
    strongest = max(ranked, key=lambda c: c["score"])
    weakest = min(ranked, key=lambda c: c["score"])

    if mqs >= 62:
        label, color = "Elverişli", "positive"
    elif mqs >= 45:
        label, color = "Karışık", "warning"
    else:
        label, color = "Elverişsiz", "negative"

    return {
        "score": mqs,
        "label": label,
        "color": color,
        "components": components,
        # Faz 5: hiçbir bileşen gözlenmediyse skor gösterilmez; en güçlü/zayıf üretilmez.
        "available": bool(observed),
        "strongest": strongest["label"] if observed else None,
        "weakest": weakest["label"] if observed else None,
        "frag_penalty": 0.0,
        "gap_penalty": round(gap_penalty, 1),
    }


def _build_ews(data: dict, scores: dict) -> dict:
    """
    Execution Window Score — şu an işlem zamanlaması uygun mu?

    Bileşenler (mevcut olanlarla yeniden normalize edilir):
      Order book signal  %30  — net bir seviye olup olmadığı (yön değil, tanımlı risk)
      Momentum quality   %25  — fiyat-akış uyumu (direction-aware)
      Vol regime         %25
      Positioning room   %20

    SA-15: Eksik Taker/ETF verisi artık "uyumlu" sayılmıyor; ilgili bileşen dışarıda kalır.
    SA-31: Order book yakınlığı "güç" değildir; tek yönlü net seviye için skor 76 → 62'ye indirildi
    ve order book sinyali yoksa bileşen ağırlık dışı kalır.
    """
    factors = {f["key"]: f for f in scores["factors"]}

    ob_signal = str(data.get("ORDERBOOK_SIGNAL", "") or "")
    ob_badge = str(data.get("ORDERBOOK_SIGNAL_BADGE", "") or "")
    ob_class = str(data.get("ORDERBOOK_SIGNAL_CLASS", "") or "")
    merged = " ".join([ob_signal.lower(), ob_badge.lower(), ob_class.lower()]).strip()

    has_long_hint = any(t in merged for t in ("support", "destek", "buy", "long", "signal-long"))
    has_short_hint = any(t in merged for t in ("resistance", "direnc", "sell", "short", "signal-short"))
    has_neutral = any(t in merged for t in ("mixed", "neutral", "karisik", "watch", "range"))

    ob_score: int | None
    if not merged or (_is_placeholder(ob_signal) and not ob_badge and not ob_class):
        ob_score, ob_bias = None, "NEUTRAL"
    elif has_long_hint and not has_short_hint:
        ob_score, ob_bias = 62, "LONG"
    elif has_short_hint and not has_long_hint:
        ob_score, ob_bias = 62, "SHORT"
    elif has_neutral:
        ob_score, ob_bias = 52, "NEUTRAL"
    else:
        ob_score, ob_bias = 55, "NEUTRAL"

    btc_change = _num(data, "BTC_C")
    taker = _num(data, "Taker")
    etf_flow = _etf_flow_value(data)

    momentum_score: int | None
    if btc_change is None:
        momentum_score, momentum_bias = None, "NEUTRAL"
    elif abs(btc_change) < 0.35:
        momentum_score, momentum_bias = 52, "NEUTRAL"
    else:
        direction = 1 if btc_change > 0 else -1
        momentum_bias = "LONG" if direction > 0 else "SHORT"
        taker_aligned = None if taker is None else (taker >= 1.02 if direction > 0 else taker <= 0.98)
        flow_aligned = None if etf_flow is None else (etf_flow > 0 if direction > 0 else etf_flow < 0)
        strong_move = abs(btc_change) >= 2.5

        if taker_aligned is None and flow_aligned is None:
            momentum_score = None
        else:
            # Faz 4 eksik veri politikası: iki teyitten biri eksikse uyumsuz sayılır (en kötü durum).
            taker_aligned = False if taker_aligned is None else taker_aligned
            flow_aligned = False if flow_aligned is None else flow_aligned
            momentum_score = 40
            if taker_aligned is not None:
                momentum_score += 24 if taker_aligned else -8
            if flow_aligned is not None:
                momentum_score += 18 if flow_aligned else -10
            if strong_move and taker_aligned:
                momentum_score += 8
            if abs(btc_change) >= 4 and taker_aligned is False:
                momentum_score -= 8
            momentum_score = clamp_score(max(18, min(88, momentum_score)))

    vol_factor = factors["volatility"]
    pos_factor = factors["positioning"]
    vol_score = vol_factor["score"] if vol_factor.get("available", True) else None
    pos_score = pos_factor["score"] if pos_factor.get("available", True) else None

    weighted = _worst_case_mean([(ob_score, 0.30), (momentum_score, 0.25), (vol_score, 0.25), (pos_score, 0.20)])
    ews = MISSING_METRIC_SCORE if weighted is None else weighted

    components = [
        {
            "key": "orderbook",
            "label": "Order Book",
            "score": _or_neutral(ob_score),
            "weight": 30,
            "available": ob_score is not None,
        },
        {
            "key": "momentum",
            "label": "Momentum",
            "score": _or_neutral(momentum_score),
            "weight": 25,
            "available": momentum_score is not None,
        },
        {
            "key": "volatility",
            "label": "Vol Regime",
            "score": vol_factor["score"],
            "weight": 25,
            "available": vol_score is not None,
        },
        {
            "key": "positioning",
            "label": "Positioning Room",
            "score": pos_factor["score"],
            "weight": 20,
            "available": pos_score is not None,
        },
    ]
    observed = [c for c in components if c["available"]]
    ranked = observed or components
    strongest = max(ranked, key=lambda c: c["score"])
    weakest = min(ranked, key=lambda c: c["score"])

    if ews >= 62:
        label, color = "Pencere Açık", "positive"
    elif ews >= 45:
        label, color = "Dikkatli Ol", "warning"
    else:
        label, color = "Pencere Kapalı", "negative"

    if ob_bias == "LONG" and momentum_bias == "LONG":
        ews_bias = "LONG"
    elif ob_bias == "SHORT" and momentum_bias == "SHORT":
        ews_bias = "SHORT"
    elif ob_bias == "LONG" and btc_change is not None and btc_change > 0:
        ews_bias = "LONG"
    else:
        ews_bias = "NEUTRAL"

    return {
        "score": ews,
        "label": label,
        "color": color,
        "components": components,
        "available": bool(observed),
        "strongest": strongest["label"] if observed else None,
        "weakest": weakest["label"] if observed else None,
        "support": data.get("Sup_Wall", PLACEHOLDER),
        "resistance": data.get("Res_Wall", PLACEHOLDER),
        "ob_signal": ob_signal or PLACEHOLDER,
        "bias": ews_bias,
    }


def _verdict_triggers(mqs_s: int, ews_s: int, frag_s: int, overall: int) -> tuple[bool, bool, list[dict]]:
    """Karar eşiklerini değerlendirir; explainability bu listeyi aynen kullanır (SA-06)."""
    hard = VERDICT_HARD_NO
    go = VERDICT_GO
    triggers: list[dict] = []
    if mqs_s < hard["mqs_below"]:
        triggers.append({"code": "MQS_HARD_NO", "value": mqs_s, "threshold": f"<{hard['mqs_below']}"})
    if ews_s < hard["ews_below"]:
        triggers.append({"code": "EWS_HARD_NO", "value": ews_s, "threshold": f"<{hard['ews_below']}"})
    if frag_s >= hard["fragility_at_or_above"]:
        triggers.append(
            {"code": "FRAGILITY_HARD_NO", "value": frag_s, "threshold": f">={hard['fragility_at_or_above']}"}
        )
    if overall < hard["overall_below"]:
        triggers.append({"code": "OVERALL_HARD_NO", "value": overall, "threshold": f"<{hard['overall_below']}"})
    hard_no = bool(triggers)

    strong_yes = (
        mqs_s >= go["mqs_at_or_above"]
        and ews_s >= go["ews_at_or_above"]
        and frag_s < go["fragility_below"]
        and overall >= go["overall_at_or_above"]
    )
    if mqs_s >= go["mqs_at_or_above"] and ews_s >= go["ews_at_or_above"]:
        triggers.append(
            {
                "code": "GO_GATE_OPEN",
                "value": f"MQS {mqs_s} / EWS {ews_s}",
                "threshold": f"{go['mqs_at_or_above']}/{go['ews_at_or_above']}",
            }
        )
    return hard_no, strong_yes, triggers


def _build_verdict(mqs: dict, ews: dict, scores: dict, risk_on_off: dict | None = None) -> dict:
    """
    EVET / DİKKAT / HAYIR / VERİ YETERSİZ kararını üretir. Eşikler: domain/thresholds.py

    EVET:    MQS >= 60 VE EWS >= 58 VE fragility < 58 VE overall >= 55 VE Global sinyal RISK OFF değil
    DİKKAT:  Yukarıdakilerin bazıları sağlanıyor ama hepsi değil (veya RISK OFF kapısı devrede)
    HAYIR:   MQS < 45 VEYA EWS < 34 VEYA fragility >= 72 VEYA overall < 30
    VERİ YETERSİZ (UNAVAILABLE): Rejim skoru veri kapsamı yetersizliği nedeniyle kullanılamıyor.

    SA-20: Pozisyon boyutu önerisi verilmez; skorlar kalibre edilmemiş sezgisel kurallardır.
    """
    mqs_s = mqs["score"]
    ews_s = ews["score"]
    frag_s = scores["fragility"]["score"]
    overall = scores["overall"]
    global_signal = (risk_on_off or {}).get("global_signal")

    hard_no, strong_yes, triggers = _verdict_triggers(mqs_s, ews_s, frag_s, overall)
    risk_off_gate = False

    if not scores.get("available", True):
        verdict, verdict_en, color = "VERİ YETERSİZ", "UNAVAILABLE", "warning"
        summary = "Yeterli veri yok: kanıt yokluğu nötr kanıt değildir. Karar üretilmedi."
        action = "Veri kaynakları düzelene kadar bu panele dayanarak karar verme."
        triggers = [
            {
                "code": "DATA_UNAVAILABLE",
                "value": ", ".join(scores.get("unavailable_factors", [])) or "-",
                "threshold": f"<= {MAX_UNAVAILABLE_FACTORS} unavailable factor",
            }
        ]
    elif hard_no:
        verdict, verdict_en, color = "HAYIR", "NO TRADE", "negative"
        summary = "Piyasa ortamı veya işlem penceresi yeni pozisyon için elverişli değil. Kenarda dur, teyit bekle."
        action = "Kenarda kal; yeni pozisyon için teyit bekle."
    elif strong_yes and global_signal == "RISK OFF":
        # SA-05: Yapısal rejim olumlu olsa da günlük cross-asset risk-off varken GO verilmez.
        risk_off_gate = True
        verdict, verdict_en, color = "DİKKAT", "SELECTIVE", "warning"
        summary = (
            "Yapısal rejim olumlu ancak günlük Global Risk-On/Off RISK OFF; iki sinyal ayrışıyor. "
            "GO kararı seçiciye düşürüldü."
        )
        action = "Yalnızca en güçlü teyitlerde hareket et; günlük risk-off baskısını izle."
        triggers.append({"code": "RISK_OFF_GATE", "value": global_signal, "threshold": "global_signal != RISK OFF"})
    elif strong_yes:
        verdict, verdict_en, color = "EVET", "GO", "positive"
        summary = "Piyasa kalitesi ve işlem penceresi uyumlu. Teyitli setup'lar değerlendirilebilir."
        action = "Teyitli setup'lar değerlendirilebilir; risk yönetimi kendi kurallarına göre."
    else:
        verdict, verdict_en, color = "DİKKAT", "SELECTIVE", "warning"
        summary = "Karma sinyal. Sadece en yüksek kaliteli setup'lar değerlendirilebilir."
        action = "Yalnızca en güçlü teyitlerde hareket et; agresif olma."

    decisive_factors = []
    # Faz 5 (P1): gösterim metni. Kullanılamaz bloğun en kötü durum skoru gözlenmiş gibi yazılmaz.
    regime_ok = scores.get("available", True) is not False
    mqs_ok = regime_ok and mqs.get("available", True) is not False
    ews_ok = regime_ok and ews.get("available", True) is not False
    if not regime_ok:
        decisive_factors.append("Veri kapsamı yetersiz")
    if mqs_ok and mqs_s < VERDICT_HARD_NO["mqs_below"]:
        decisive_factors.append(f"MQS düşük ({mqs_s}/100)")
    if ews_ok and ews_s < 45:
        decisive_factors.append(f"EWS düşük ({ews_s}/100)")
    if regime_ok and frag_s >= VERDICT_GO["fragility_below"]:
        decisive_factors.append(f"Fragility yüksek ({frag_s}/100)")
    if risk_off_gate:
        decisive_factors.append("Global Risk-Off kapısı")
    if mqs_ok and mqs_s >= VERDICT_GO["mqs_at_or_above"]:
        decisive_factors.append(f"MQS destekleyici ({mqs_s}/100)")
    if ews_ok and ews_s >= VERDICT_GO["ews_at_or_above"]:
        decisive_factors.append(f"EWS pencere açık ({ews_s}/100)")

    return {
        "verdict": verdict,
        "verdict_en": verdict_en,
        "color": color,
        "summary": summary,
        "action": action,
        # SA-20: Kalibre edilmemiş skorlardan pozisyon boyutu türetilmez.
        "size_guidance": "Boyut önerisi yok (kalibre edilmemiş sezgisel karar)",
        "calibration_note": UNCALIBRATED_NOTE,
        "decisive_factors": decisive_factors[:3],
        "triggers": triggers,
        "risk_off_gate": risk_off_gate,
        "global_signal": global_signal,
        "mqs_score": mqs_s,
        "ews_score": ews_s,
        "frag_score": frag_s,
        "overall": overall,
    }


def build_decision_verdict(data: dict, scores: dict, risk_on_off: dict | None = None) -> dict:
    """
    Ana giriş noktası. analytics payload'a eklenir.
    Döner:
      verdict  — EVET / DİKKAT / HAYIR / VERİ YETERSİZ kararı
      mqs      — Market Quality Score detayı
      ews      — Execution Window Score detayı
    """
    mqs = _build_mqs(scores)
    ews = _build_ews(data, scores)
    verdict = _build_verdict(mqs, ews, scores, risk_on_off=risk_on_off)
    return {
        "verdict": verdict,
        "mqs": mqs,
        "ews": ews,
    }


# ── RISK ON/OFF INDICATOR ──────────────────────────────────────────────────────
#
# 4 bölgesel blok + makro stres katmanı:
#   ASIA     — Nikkei, HSI, Shanghai (ağırlık %18)
#   EUROPE   — DAX, FTSE             (ağırlık %16)
#   US       — SP500, NASDAQ         (ağırlık %18)
#   CRYPTO   — BTC, ETH              (ağırlık %18)
#   MACRO STRESS — DXY, VIX, US10Y, OIL, GOLD (ağırlık %30)
#
# SA-10: Her varlığın günlük değişimi kendi tipik oynaklığıyla z-skora çevrilir
#        (domain/thresholds.DAILY_CHANGE_SIGMA_PCT) ve s = 50 + 50·tanh(z/2) ile 0-100'e taşınır.
#        Eksik varlıklar ağırlık dışı kalır (nötr 50 olarak sayılmaz); kapsam ayrıca raporlanır.
# SA-19: Güven hesabında "uyum" artık yön bağımsızdır: max(pozitif, negatif) / toplam.
#


def _confidence_tier(score: float) -> str:
    if score >= 75:
        return "HIGH"
    if score >= 55:
        return "MEDIUM"
    return "LOW"


def _phase_from_score(score: float) -> str:
    if score >= 62:
        return "BULL PHASE"
    if score <= 38:
        return "BEAR PHASE"
    return "NEUTRAL PHASE"


def _side_bias_from_state(global_score: float, transmission_score: float) -> str:
    if global_score >= 58 and transmission_score >= 52:
        return "LONG"
    if global_score <= 42 and transmission_score <= 48:
        return "SHORT"
    return "NEUTRAL"


def _playbook_for_side(side_bias: str) -> str:
    # SA-20: Boyut yüzdeleri ("25% max size") kaldırıldı; geriye dönük test edilmemiş sezgisel kural.
    if side_bias == "LONG":
        return "long bias · breakout entry, no chasing · uncalibrated heuristic"
    if side_bias == "SHORT":
        return "short bias · breakdown entry, no chasing · uncalibrated heuristic"
    if side_bias == "UNKNOWN":
        return "no read · insufficient cross-asset coverage"
    return "neutral bias · selective mean-reversion only · uncalibrated heuristic"


def _build_risk_decomposition(
    *,
    strict_score: float,
    live_score: float,
    market_core_score: float,
    stress_score: float,
    transmission_score: float,
    sync_q: float,
    agree_q: float,
    coverage_ratio: float,
) -> dict:
    """Bileşen sapmaları (skor − 50)/10. SA-51: Bu alanlar bir toplam ayrıştırması değildir."""

    def _delta(score_like: float) -> float:
        return round((score_like - 50.0) / 10.0, 2)

    strict_prelim = (sync_q * 0.50) + (agree_q * 0.50)
    live_prelim = (sync_q * 0.45) + (agree_q * 0.35) + ((coverage_ratio * 100.0) * 0.20)

    return {
        "note": "Component deviations from neutral; not additive.",
        "strict": {
            "mkt": _delta(market_core_score),
            "stress": _delta(stress_score),
            "btc_tx": _delta(transmission_score),
            "prelim_factor": _delta(strict_prelim),
            "total": _delta(strict_score),
        },
        "live": {
            "mkt": _delta(market_core_score),
            "stress": _delta(stress_score),
            "btc_tx": _delta(transmission_score),
            "prelim_factor": _delta(live_prelim),
            "total": _delta(live_score),
        },
    }


def _build_ai_analysis(
    *,
    global_signal: str,
    side_bias: str,
    confidence_tier: str,
    playbook: str,
    drivers: list,
    drags: list,
) -> dict:
    """SA-51: Bu metin yapay zekâ çıktısı değil, deterministik bir şablondur (source alanı)."""
    top_driver = drivers[0] if drivers else None
    top_drag = drags[0] if drags else None
    top_driver_text = f"{top_driver['label']} ({top_driver.get('impact', 0):+0.2f})" if top_driver else PLACEHOLDER
    top_drag_text = f"{top_drag['label']} ({top_drag.get('impact', 0):+0.2f})" if top_drag else PLACEHOLDER

    if global_signal == "RISK ON":
        implication = "Risk-on confirms; keep entries selective and protect against late chase."
    elif global_signal == "RISK OFF":
        implication = "Risk-off pressure is dominant; defensive posture remains preferable."
    elif global_signal == "UNKNOWN":
        implication = "Insufficient cross-asset coverage; no directional read."
    else:
        implication = "Mixed tape; prioritize confirmed setups."

    text = (
        f"Top driver: {top_driver_text}. "
        f"Top drag: {top_drag_text}. "
        f"Implication: {implication} "
        f"Playbook: {playbook} | Side: {side_bias} | Confidence: {confidence_tier}."
    )

    return {
        "source": "deterministic_template",
        "top_driver": top_driver_text,
        "top_drag": top_drag_text,
        "implication": implication,
        "text": text,
    }


def _pct(value) -> float | None:
    """'%1.23' veya '1.23%' veya '1.23' → float veya None (NaN/inf → None)."""
    return _finite(parse_number(value))


def _scaled_change_score(change: float | None, key: str) -> float | None:
    """SA-10: z = c / σ_günlük; s = 50 + 50·tanh(z/2)."""
    if change is None:
        return None
    sigma = DAILY_CHANGE_SIGMA_PCT.get(key, DEFAULT_DAILY_CHANGE_SIGMA_PCT)
    z = change / sigma if sigma > 0 else 0.0
    return 50.0 + 50.0 * math.tanh(z / 2.0)


def _weighted_change_score(changes: list[float | None], weights: list[float], keys: list[str]) -> float | None:
    """Volatiliteye göre ölçeklenmiş ağırlıklı skor; eksik varlıklar ağırlık dışı (None: hiç veri yok)."""
    total_s = 0.0
    total_w = 0.0
    for change, weight, key in zip(changes, weights, keys):
        scaled = _scaled_change_score(change, key)
        if scaled is None:
            continue
        total_s += scaled * weight
        total_w += weight
    if total_w <= 0:
        return None
    return total_s / total_w


def _breadth(changes: list[float | None]) -> tuple[int, int]:
    """(pozitif_sayısı, toplam_geçerli_sayısı)"""
    valid = [c for c in changes if c is not None]
    pos = sum(1 for c in valid if c > 0)
    return pos, len(valid)


def _region_signal(score: float, breadth_pct: float, coverage_total: int = 1) -> str:
    if coverage_total == 0:
        return "UNKNOWN"
    if score >= REGION_RISK_ON_AT_OR_ABOVE and breadth_pct >= 60:
        return "RISK ON"
    if score <= REGION_RISK_OFF_AT_OR_BELOW or breadth_pct <= 35:
        return "RISK OFF"
    return "NEUTRAL"


def _score_signal(score: float | None) -> str:
    """Formül #5: Macro stress sinyali doğrudan skor eşiğinden (RISK ON erişilebilir)."""
    if score is None:
        return "UNKNOWN"
    if score >= REGION_RISK_ON_AT_OR_ABOVE:
        return "RISK ON"
    if score <= REGION_RISK_OFF_AT_OR_BELOW:
        return "RISK OFF"
    return "NEUTRAL"


def _region_color(signal: str) -> str:
    return {"RISK ON": "positive", "NEUTRAL": "warning", "RISK OFF": "negative"}.get(signal, "warning")


def _coverage_quality(coverage_score: int) -> str:
    if coverage_score >= 95:
        return "FULL"
    if coverage_score >= 67:
        return "PARTIAL"
    return "THIN"


def _build_region(
    name: str,
    assets: list[tuple[str, str, float]],  # (label, change_key, weight)
    data: dict,
    region_weight: float,
    estimated_keys: set[str] | None = None,
) -> dict:
    estimated_keys = estimated_keys or set()
    shown_changes = [_pct(data.get(ck)) for _, ck, _ in assets]
    # K9: tahmini (proxy) değer yalnızca gösterilir; skor, kapsam ve uyum sayımlarına girmez.
    changes = [None if ck in estimated_keys else chg for (_, ck, _), chg in zip(assets, shown_changes)]
    weights = [w for _, _, w in assets]
    keys = [ck for _, ck, _ in assets]
    pos, total = _breadth(changes)
    neg = sum(1 for c in changes if c is not None and c < 0)
    brd_pct = (pos / total * 100) if total else 0.0
    agreement_pct = (max(pos, neg) / total * 100) if total else 0.0
    coverage_ratio = total / len(assets) if assets else 0.0
    score_raw = _weighted_change_score(changes, weights, keys)
    score = score_raw if score_raw is not None else 50.0
    signal = _region_signal(score, brd_pct, coverage_total=total)

    asset_rows = []
    for (lbl, ck, _), chg in zip(assets, shown_changes):
        asset_rows.append(
            {
                "label": lbl,
                "key": ck,
                "change": (
                    PLACEHOLDER
                    if chg is None
                    else f"≈ {chg:+.2f}% (tahmini)" if ck in estimated_keys else f"{chg:+.2f}%"
                ),
                "value": chg,
                "pos": chg is not None and chg > 0,
                "risk_sign": 1,
                "estimated": ck in estimated_keys,
            }
        )

    coverage_score_val = clamp_score(coverage_ratio * 100)
    warnings: list[str] = []
    if coverage_ratio < 0.67:
        warnings.append(f"{name} coverage is low ({total}/{len(assets)}); signal reliability is reduced.")
    for key in estimated_keys:
        warnings.append(f"{name}: {key} is an estimated proxy, not an observation.")

    return {
        "name": name,
        "score": round(score, 1),
        "weight": region_weight,
        "signal": signal,
        "color": _region_color(signal),
        "breadth_pos": pos,
        "breadth_total": total,
        "breadth_pct": round(brd_pct, 0),
        # SA-19: agree_pct artık yön bağımsız uyum (max(pozitif, negatif) / toplam).
        "agree_pct": round(agreement_pct, 0),
        "assets": asset_rows,
        "coverage": f"{total}/{len(assets)}",
        "coverage_score": coverage_score_val,
        "warnings": warnings,
    }


def _build_macro_stress_block(data: dict) -> dict:
    """
    DXY, VIX, US10Y → stres göstergeleri (yükseliş = risk-off → ters çevrilir)
    OIL, GOLD → birlikte yükselirse risk-off ağırlıklı, birlikte düşerse risk-on ağırlıklı
    """
    dxy_c = _pct(data.get("DXY_C"))
    vix_c = _pct(data.get("VIX_C"))
    us10y_c = _pct(data.get("US10Y_C"))
    oil_c = _pct(data.get("OIL_C"))
    gold_c = _pct(data.get("GOLD_C"))

    stress_raw = _weighted_change_score([dxy_c, vix_c, us10y_c], [0.25, 0.30, 0.20], ["DXY_C", "VIX_C", "US10Y_C"])
    stress_score = (100.0 - stress_raw) if stress_raw is not None else None

    commodity_score = None
    if oil_c is not None and gold_c is not None:
        if oil_c > 0 and gold_c > 0:
            commodity_score = 35.0
        elif oil_c > 0 and gold_c < 0:
            commodity_score = 55.0
        elif oil_c < 0 and gold_c < 0:
            commodity_score = 65.0
        else:
            commodity_score = 50.0

    parts = [(stress_score, 0.75), (commodity_score, 0.25)]
    valid = [(s, w) for s, w in parts if s is not None]
    final_score = sum(s * w for s, w in valid) / sum(w for _, w in valid) if valid else None

    def _row(label, key, value):
        return {
            "label": label,
            "key": key,
            "change": f"{value:+.2f}%" if value is not None else "-",
            "value": value,
            "pos": value is not None and value < 0,
            "risk_sign": -1,
        }

    assets = [
        _row("DXY", "DXY_C", dxy_c),
        _row("VIX", "VIX_C", vix_c),
        _row("US10Y", "US10Y_C", us10y_c),
        _row("OIL", "OIL_C", oil_c),
        _row("GOLD", "GOLD_C", gold_c),
    ]

    signal = _score_signal(final_score)
    coverage_count = sum(1 for v in [dxy_c, vix_c, us10y_c, oil_c, gold_c] if v is not None)
    return {
        "name": "MACRO STRESS",
        "score": round(final_score, 1) if final_score is not None else 50.0,
        "available": final_score is not None,
        "weight": 0.30,
        "signal": signal,
        "color": _region_color(signal),
        "assets": assets,
        "dxy": f"{dxy_c:+.2f}%" if dxy_c is not None else "-",
        "vix": f"{vix_c:+.2f}%" if vix_c is not None else "-",
        "us10y": f"{us10y_c:+.2f}%" if us10y_c is not None else "-",
        "oil": f"{oil_c:+.2f}%" if oil_c is not None else "-",
        "gold": f"{gold_c:+.2f}%" if gold_c is not None else "-",
        "coverage": f"{coverage_count}/5",
        "scaling": "volatility-scaled z (static daily sigma)",
    }


def build_risk_on_off(data: dict) -> dict:
    """
    Global Risk On/Off göstergesi — bölgelerin ve makro stresin ağırlıklı kompoziti.

    Döner:
      global_score   — 0-100 composite (yalnızca verisi olan bloklarla)
      global_signal  — RISK ON / NEUTRAL / RISK OFF / UNKNOWN
      strict_score   — yalnızca TAM kapsamlı bölgelerden (SA-52)
      live_score     — tüm mevcut veriden
      sync_q         — bölgeler arası sinyal uyumu (0-100)
      agree_q        — tüm varlıklarda yön uyumu: max(pozitif, negatif) / toplam (0-100)
      positive_q     — tüm varlıklarda risk-on yönlü varlık oranı (0-100)
      regions        — 4 bölgesel blok
      macro_stress   — makro stres katmanı
      drivers/drags  — en güçlü 3 sürücü / fren
      coverage       — kaç/toplam varlık verisi geldi
    """
    asia = _build_region(
        "ASIA",
        [
            ("N225", "NIKKEI_C", 0.40),
            ("HSI", "HSI_C", 0.35),
            ("SHCOMP", "SHCOMP_C", 0.25),
        ],
        data,
        region_weight=0.18,
    )

    europe = _build_region(
        "EUROPE",
        [
            ("DAX", "DAX_C", 0.50),
            ("FTSE", "FTSE_C", 0.50),
        ],
        data,
        region_weight=0.16,
    )

    us = _build_region(
        "US FUTURES",
        [
            ("SP500", "SP500_C", 0.50),
            ("NASDAQ", "NASDAQ_C", 0.50),
        ],
        data,
        region_weight=0.18,
    )

    btc_c = _pct(data.get("BTC_C"))
    eth_c_raw = data.get("ETH_C")
    eth_c_real = _pct(eth_c_raw) if eth_c_raw and eth_c_raw not in ("", "-", None) else None
    # ETH yoksa BTC proxy ile bölge kapsamı korunur; proxy satırı "estimated" olarak işaretlenir ve uyarı üretir.
    crypto_data = dict(data)
    estimated: set[str] = set()
    if eth_c_real is None and btc_c is not None:
        crypto_data["ETH_C"] = str(btc_c * 0.9)
        estimated.add("ETH_C")

    crypto = _build_region(
        "CRYPTO",
        [
            ("BTC", "BTC_C", 0.55),
            ("ETH", "ETH_C", 0.45),
        ],
        crypto_data,
        region_weight=0.18,
        estimated_keys=estimated,
    )

    macro_stress = _build_macro_stress_block(data)

    regions = [asia, europe, us, crypto]
    for region in regions:
        cov_score = int(region.get("coverage_score", 0))
        conf_score = (
            clamp_score((cov_score * 0.60) + (region.get("agree_pct", 0) * 0.40)) if region["breadth_total"] else 0
        )
        region["weight_pct"] = int(round(region["weight"] * 100))
        region["coverage_quality"] = _coverage_quality(cov_score)
        region["confidence_score"] = conf_score
        region["confidence_tier"] = _confidence_tier(conf_score)

    # Yalnızca verisi olan bloklar ağırlıklı ortalamaya girer.
    blocks = [(r["score"], r["weight"]) for r in regions if r["breadth_total"] > 0]
    if macro_stress["available"]:
        blocks.append((macro_stress["score"], macro_stress["weight"]))
    total_weight = sum(w for _, w in blocks)
    global_available = total_weight > 0
    global_score = clamp_score(sum(s * w for s, w in blocks) / total_weight) if global_available else 50

    # SA-52: Strict yalnızca TAM kapsamlı bölgeleri kullanır.
    strict_regions = [r for r in regions if r["coverage_score"] >= 95]
    if strict_regions and macro_stress["available"]:
        strict_raw = sum(r["score"] * r["weight"] for r in strict_regions)
        strict_w = sum(r["weight"] for r in strict_regions)
        strict_score = clamp_score((strict_raw / strict_w) * 0.7 + macro_stress["score"] * 0.3)
    elif strict_regions:
        strict_score = clamp_score(
            sum(r["score"] * r["weight"] for r in strict_regions) / sum(r["weight"] for r in strict_regions)
        )
    else:
        strict_score = global_score

    known_regions = [r for r in regions if r["signal"] != "UNKNOWN"]
    signals = [r["signal"] for r in regions]
    risk_on_count = signals.count("RISK ON")
    risk_off_count = signals.count("RISK OFF")
    neutral_count = signals.count("NEUTRAL")
    dominant = max(risk_on_count, risk_off_count, neutral_count)
    # Bilinmeyen bölgeler uyumu düşürür (tek bölgeyle %100 "uyum" yanıltıcı olurdu).
    sync_q = clamp_score(dominant / len(signals) * 100) if known_regions else 0

    all_assets = []
    for r in regions:
        all_assets.extend(r["assets"])
    all_assets.extend(macro_stress["assets"])
    observed_assets = [a for a in all_assets if a["value"] is not None and not a.get("estimated")]
    total_assets = len(observed_assets)
    positive_assets = sum(1 for a in observed_assets if a["pos"])
    negative_assets = sum(1 for a in observed_assets if a["value"] != 0 and not a["pos"])
    positive_q = clamp_score((positive_assets / total_assets * 100) if total_assets else 0)
    agree_q = clamp_score((max(positive_assets, negative_assets) / total_assets * 100) if total_assets else 0)

    if not global_available:
        global_signal, global_color = "UNKNOWN", "warning"
    elif global_score >= 60 and sync_q >= 55:
        global_signal, global_color = "RISK ON", "positive"
    elif global_score <= 40 or (risk_off_count >= 2 and global_score < 50):
        global_signal, global_color = "RISK OFF", "negative"
    else:
        global_signal, global_color = "NEUTRAL", "warning"

    if not global_available:
        # Faz 5: veri yokken sahte "NEUTRAL" yerine bilinmiyor.
        strict_signal, strict_color = "UNKNOWN", "warning"
    elif strict_score >= 62:
        strict_signal, strict_color = "RISK ON", "positive"
    elif strict_score <= 38:
        strict_signal, strict_color = "RISK OFF", "negative"
    else:
        strict_signal, strict_color = "NEUTRAL", "warning"

    scored_assets_raw = []
    for a in all_assets:
        if a["value"] is None or a.get("estimated"):
            continue
        risk_delta = a["value"] * a.get("risk_sign", 1)
        scored_assets_raw.append({"label": a["label"], "change": a["change"], "risk_delta": risk_delta})

    nq_c = _pct(data.get("NASDAQ_C"))
    gold_c = _pct(data.get("GOLD_C"))
    _scale = 3.0
    for lbl, left, right in [("ETH/BTC", eth_c_real, btc_c), ("BTC/NQ", btc_c, nq_c), ("BTC/GOLD", btc_c, gold_c)]:
        if left is not None and right is not None:
            sp = left - right
            scored_assets_raw.append({"label": lbl, "change": f"{sp:+.2f}pp", "risk_delta": sp / _scale})

    max_abs = max((abs(a["risk_delta"]) for a in scored_assets_raw), default=1.0)

    def _dpay(a: dict) -> dict:
        mag = abs(a["risk_delta"])
        return {
            "label": a["label"],
            "change": a["change"],
            "impact": round(a["risk_delta"], 2),
            "bar_pct": max(20, min(100, int(round(20 + 80 * mag / max_abs)) if max_abs > 0 else 20)),
        }

    drivers = [
        _dpay(a)
        for a in sorted(
            (x for x in scored_assets_raw if x["risk_delta"] > 0), key=lambda x: x["risk_delta"], reverse=True
        )[:3]
    ]
    drags = [
        _dpay(a)
        for a in sorted((x for x in scored_assets_raw if x["risk_delta"] < 0), key=lambda x: x["risk_delta"])[:3]
    ]

    def _pair_item_d(pair, left, right, low=-3.0, high=3.0):
        if left is None or right is None:
            return None
        spread = left - right
        score = max(0, min(100, int((spread - low) / (high - low) * 100)))
        signal = "POSITIVE" if spread >= 0.60 else "NEGATIVE" if spread <= -0.60 else "NEUTRAL"
        return {
            "pair": pair,
            "spread": round(spread, 2),
            "display": f"{spread:+.2f}",
            "score": score,
            "signal": signal,
            "contribution": round((score - 50) / 10, 2),
        }

    tx_items = [
        x
        for x in [
            _pair_item_d("ETH/BTC", eth_c_real, btc_c),  # proxy ETH asla kullanılmaz
            _pair_item_d("BTC/NQ", btc_c, nq_c),
            _pair_item_d("BTC/GOLD", btc_c, gold_c),
        ]
        if x is not None
    ]
    tx_score = max(0, min(100, int(sum(i["score"] for i in tx_items) / len(tx_items)))) if tx_items else 50
    tx_signal = (
        ("RISK ON" if tx_score >= 56 else "RISK OFF" if tx_score <= 44 else "NEUTRAL") if tx_items else "UNKNOWN"
    )
    cross_asset_transmission = {"score": tx_score, "signal": tx_signal, "items": tx_items}

    observed_regions = [r for r in regions if r["breadth_total"] > 0]
    region_weight_sum = sum(r["weight"] for r in observed_regions)
    market_core_score = (
        clamp_score(sum(r["score"] * r["weight"] for r in observed_regions) / region_weight_sum)
        if region_weight_sum
        else 50
    )
    transmission_score = tx_score
    phase = _phase_from_score(global_score) if global_available else "UNKNOWN"
    side_bias = _side_bias_from_state(global_score, transmission_score) if global_available else "UNKNOWN"
    playbook = _playbook_for_side(side_bias)
    total_assets_count = len(all_assets)
    coverage_ratio = (total_assets / total_assets_count) if total_assets_count else 0.0
    confidence_score = clamp_score((sync_q * 0.35) + (agree_q * 0.35) + ((coverage_ratio * 100) * 0.30))
    confidence_tier_val = _confidence_tier(confidence_score)
    decomposition = _build_risk_decomposition(
        strict_score=strict_score,
        live_score=global_score,
        market_core_score=market_core_score,
        stress_score=macro_stress["score"],
        transmission_score=transmission_score,
        sync_q=sync_q,
        agree_q=agree_q,
        coverage_ratio=coverage_ratio,
    )
    ai_analysis = _build_ai_analysis(
        global_signal=global_signal,
        side_bias=side_bias,
        confidence_tier=confidence_tier_val,
        playbook=playbook,
        drivers=drivers,
        drags=drags,
    )

    coverage = f"{total_assets}/{len(all_assets)}"

    # Faz 5 (P1): gözlem içermeyen bölgenin ve kullanılamaz göstergenin skoru None'dır.
    # İç hesaplar (karar kapısı, ayrıştırma) yukarıda bitti; yalnızca dışa verilen değer değişir.
    for region in regions:
        region["available"] = region["breadth_total"] > 0
        if not region["available"]:
            region["score"] = None
    shown_score = global_score if global_available else None

    return {
        "available": global_available,
        "global_score": shown_score,
        "global_signal": global_signal,
        "global_color": global_color,
        "strict_score": strict_score if global_available else None,
        "strict_signal": strict_signal,
        "strict_color": strict_color,
        "live_score": shown_score,
        "sync_q": sync_q,
        "agree_q": agree_q,
        "positive_q": positive_q,
        "regions": regions,
        "macro_stress": macro_stress,
        "drivers": drivers,
        "drags": drags,
        "coverage": coverage,
        "risk_on_count": risk_on_count,
        "neutral_count": neutral_count,
        "risk_off_count": risk_off_count,
        "phase": phase,
        "side_bias": side_bias,
        "playbook": playbook,
        "confidence_score": confidence_score,
        "confidence_tier": confidence_tier_val,
        "decomposition": decomposition,
        "cross_asset_transmission": cross_asset_transmission,
        "ai_analysis": ai_analysis,
        "calibration_note": UNCALIBRATED_NOTE,
    }
