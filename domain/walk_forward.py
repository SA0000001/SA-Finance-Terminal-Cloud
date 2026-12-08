"""Walk-forward doğrulama (Faz 8, KN-7, G10) — saf hesap; services/ui import etmez.

Arşivdeki günlük kayıtlardan (sinyal, t) ve ileri BTC getirisi (etiket, t → t+h) örnekleri üretir.

Kurallar:
- **Look-ahead yok (P7).** t'deki sinyal yalnızca t kaydından gelir. Etiket yalnızca t ve t+h fiyatını kullanır.
- **Eksik veri ``None`` (P1).** t+h günü arşivde yoksa etiket ``None`` olur; en yakın güne kaydırılmaz.
- **Örneklem dışı.** Eşik ve kesim noktaları yalnızca örneklem-içi dönemden öğrenilir.

Bu modül karar mantığını değiştirmez. Yalnızca ölçer; sonuçlar kullanıcı onayı için rapora girer (D4).
"""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from datetime import date, timedelta

from domain.parsers import parse_number

# Karar mantığının sürüm etiketi. Donma (D4) kalktığında ve skor/karar kodu değiştiğinde artırılır;
# böylece arşivde farklı sürümlerin skorları karıştırılmadan ayrı değerlendirilir.
MODEL_VERSION = "d4-frozen-2026-12-08"

FACTOR_KEYS = ("liquidity", "volatility", "positioning", "participation")
# Arşive sayısal olarak yazılan ham girdiler (yalnızca t anında bilinen değerler).
INPUT_KEYS = (
    "BTC_P",
    "BTC_C",
    "BTC_7D",
    "FR",
    "LS_Ratio",
    "Taker",
    "OI",
    "VIX",
    "VIX_C",
    "DXY",
    "DXY_C",
    "US10Y",
    "US10Y_C",
    "SP500_C",
    "NASDAQ_C",
    "GOLD_C",
    "ETF_FLOW_TOTAL",
    "USDT_D",
    "STABLE_C_D",
    "Dom",
    "FNG_NUM",
    "STOCK_FNG_NUM",
)
DEFAULT_HORIZONS = (7, 30)


# ── Arşiv kaydı için model anlık görüntüsü ───────────────────────────────────


def _number(value) -> float | None:
    """Sonlu sayı ya da ``None``; NaN/sonsuz ve bool sayı değildir (P1)."""
    if isinstance(value, bool):
        return None
    try:
        number = parse_number(value)
    except (TypeError, ValueError):
        return None
    if number is None or not math.isfinite(float(number)):
        return None
    return number


def _score(value) -> float | int | None:
    number = _number(value)
    if number is None:
        return None
    return int(number) if float(number).is_integer() else number


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _text(value) -> str | None:
    return value if isinstance(value, str) and value else None


def model_snapshot(data: dict | None, analytics: dict | None) -> dict:
    """Tam model çıktısı + sayısal girdiler. Kullanılamaz blok ve eksik girdi ``None`` olur (P1)."""
    data = _dict(data)
    analytics = _dict(analytics)
    scores = _dict(analytics.get("scores"))
    decision = _dict(analytics.get("decision"))
    regime_ok = scores.get("available") is not False
    overall = _score(scores.get("overall")) if regime_ok else None

    factors = {}
    raw_factors = scores.get("factors")
    for factor in raw_factors if isinstance(raw_factors, list) else []:
        if not isinstance(factor, dict) or factor.get("key") not in FACTOR_KEYS:
            continue
        usable = factor.get("available") is not False
        factors[factor["key"]] = {
            "score": _score(factor.get("score")) if usable else None,
            "available": bool(usable),
            "coverage": _number(factor.get("coverage")),
        }

    def _block_score(block) -> float | int | None:
        if not isinstance(block, dict) or block.get("available") is False or not regime_ok:
            return None
        return _score(block.get("score"))

    verdict = _dict(decision.get("verdict"))
    risk = _dict(analytics.get("risk_on_off"))
    risk_ok = risk.get("available") is not False
    return {
        "model_version": MODEL_VERSION,
        "available": overall is not None,
        "overall": overall,
        "confidence": _score(scores.get("confidence")) if regime_ok else None,
        "overlay": _text(scores.get("overlay")) if regime_ok else None,
        "factors": factors,
        "fragility": _block_score(scores.get("fragility")),
        "mqs": _block_score(decision.get("mqs")),
        "ews": _block_score(decision.get("ews")),
        "verdict": _text(verdict.get("verdict_en")),
        "risk_off_gate": verdict.get("risk_off_gate") if isinstance(verdict.get("risk_off_gate"), bool) else None,
        "risk_on_off": {
            "global_score": _score(risk.get("global_score")) if risk_ok else None,
            "strict_score": _score(risk.get("strict_score")) if risk_ok else None,
            "live_score": _score(risk.get("live_score")) if risk_ok else None,
            "global_signal": _text(risk.get("global_signal")) if risk_ok else None,
        },
        "inputs": {key: _number(data.get(key)) for key in INPUT_KEYS},
    }


# ── Örnek üretimi ────────────────────────────────────────────────────────────


def _record_date(record: dict) -> date | None:
    raw = record.get("scheduled_date") or record.get("date")
    try:
        return date.fromisoformat(str(raw)[:10])
    except (TypeError, ValueError):
        return None


def _overlay(value) -> str | None:
    """Eski sürümler overlay alanına sayı yazmış; sayı etiket değildir → ``None``."""
    if value is None:
        return None
    text = str(value).strip()
    if not text or parse_number(text) is not None and text.replace(".", "", 1).isdigit():
        return None
    return text


def _signal(record: dict) -> dict:
    """t kaydından sinyal alanları. Model bloğu (şema v4) varsa önceliklidir."""
    model = record.get("model") if isinstance(record.get("model"), dict) else None
    regime = record.get("regime") or {}
    market = record.get("market") or {}
    if model is not None:
        score = _score(model.get("overall"))
        overlay = _overlay(model.get("overlay")) or _overlay(regime.get("overlay"))
        verdict = model.get("verdict")
        version = model.get("model_version")
    else:
        score = _score(regime.get("score"))
        overlay = _overlay(regime.get("overlay"))
        verdict = None
        version = None
    price = parse_number(market.get("btc_price"))
    if price is None and model is not None:
        price = parse_number((model.get("inputs") or {}).get("BTC_P"))
    if price is not None and price <= 0:
        price = None
    return {"score": score, "overlay": overlay, "verdict": verdict, "model_version": version, "price": price}


def build_samples(records: list[dict], horizons=DEFAULT_HORIZONS) -> list[dict]:
    """Kayıtları tarih sırasıyla örneklere çevirir; ``fwd_<h>`` = t→t+h BTC getirisi (%)."""
    by_day: dict[date, dict] = {}
    for record in records:
        day = _record_date(record)
        if day is not None:
            by_day[day] = _signal(record)  # günde tek kayıt (P6); tekrar varsa sonuncusu
    samples = []
    for day in sorted(by_day):
        sample = {"date": day, **by_day[day]}
        for horizon in horizons:
            target = by_day.get(day + timedelta(days=horizon))
            start, end = sample["price"], (target or {}).get("price")
            sample[f"fwd_{horizon}"] = (end / start - 1) * 100 if start and end else None
        samples.append(sample)
    return samples


# ── Özet istatistikler ───────────────────────────────────────────────────────


def _labelled(samples, horizon: int) -> list[dict]:
    return [s for s in samples if s.get(f"fwd_{horizon}") is not None]


def _distribution(values: list[float]) -> dict:
    if not values:
        return {"n": 0, "mean": None, "median": None, "q25": None, "q75": None, "hit_rate": None}
    ordered = sorted(values)
    if len(ordered) >= 2:
        q25, _, q75 = statistics.quantiles(ordered, n=4, method="inclusive")
    else:
        q25 = q75 = ordered[0]
    return {
        "n": len(ordered),
        "mean": statistics.fmean(ordered),
        "median": statistics.median(ordered),
        "q25": q25,
        "q75": q75,
        "hit_rate": sum(1 for v in ordered if v > 0) / len(ordered),
    }


def bucket_stats(samples: list[dict], *, key: str, horizon: int) -> list[dict]:
    """Sınıf başına örnek sayısı ve ileri getiri dağılımı. Etiketi olmayan örnek ``missing`` sayılır."""
    groups: dict[str, list] = defaultdict(list)
    for sample in samples:
        bucket = sample.get(key)
        groups["—" if bucket is None else str(bucket)].append(sample.get(f"fwd_{horizon}"))
    rows = []
    for bucket, values in groups.items():
        present = [v for v in values if v is not None]
        rows.append({"bucket": bucket, "missing": len(values) - len(present), **_distribution(present)})
    return sorted(rows, key=lambda row: (-row["n"], row["bucket"]))


def non_overlapping(samples: list[dict], *, horizon: int) -> list[dict]:
    """Pencereleri çakışmayan etiketli örnekler (bağımsız gözlem sayısı için)."""
    picked: list[dict] = []
    for sample in sorted(_labelled(samples, horizon), key=lambda s: s["date"]):
        if not picked or sample["date"] >= picked[-1]["date"] + timedelta(days=horizon):
            picked.append(sample)
    return picked


def _ranks(values: list[float]) -> list[float]:
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def rank_ic(samples: list[dict], *, horizon: int, signal: str = "score") -> float | None:
    """Spearman sıra korelasyonu (sinyal ↔ ileri getiri). Yetersiz ya da sabit veride ``None``."""
    pairs = [(s[signal], s[f"fwd_{horizon}"]) for s in samples if s.get(signal) is not None]
    pairs = [(x, y) for x, y in pairs if y is not None]
    if len(pairs) < 3:
        return None
    rx = _ranks([float(x) for x, _ in pairs])
    ry = _ranks([float(y) for _, y in pairs])
    mx, my = statistics.fmean(rx), statistics.fmean(ry)
    cov = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    var = math.sqrt(sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry))
    return None if var == 0 else cov / var


# ── Örneklem dışı değerlendirme ──────────────────────────────────────────────


def fit_score_cutoffs(samples: list[dict], *, split_date: date) -> tuple[float, float] | None:
    """Skor üçtebir kesimleri yalnızca ``split_date`` öncesi örneklerden öğrenilir."""
    scores = sorted(float(s["score"]) for s in samples if s["date"] < split_date and s.get("score") is not None)
    if len(scores) < 3:
        return None
    low, high = statistics.quantiles(scores, n=3, method="inclusive")
    return (low, high)


def _tercile(score, cutoffs) -> str | None:
    if score is None or cutoffs is None:
        return None
    if score <= cutoffs[0]:
        return "düşük"
    if score <= cutoffs[1]:
        return "orta"
    return "yüksek"


def evaluate_out_of_sample(samples: list[dict], *, split_date: date, horizon: int) -> dict:
    """Kesimler örneklem içinde öğrenilir, iki dönemde ayrı ayrı raporlanır."""
    cutoffs = fit_score_cutoffs(samples, split_date=split_date)

    def _period(rows: list[dict]) -> dict:
        tagged = [dict(row, tercile=_tercile(row.get("score"), cutoffs)) for row in rows]
        return {
            "rows": tagged,
            "n": len(_labelled(tagged, horizon)),
            "effective_n": len(non_overlapping(tagged, horizon=horizon)),
            "ic": rank_ic(tagged, horizon=horizon),
            "buckets": bucket_stats(tagged, key="tercile", horizon=horizon),
        }

    return {
        "cutoffs": cutoffs,
        "split_date": split_date,
        # Embargo: etiketi (t+h) ayırma tarihini geçen örneklem-içi örnek, örneklem-dışı fiyatı kullanacağından çıkarılır.
        "in_sample": _period([s for s in samples if s["date"] + timedelta(days=horizon) < split_date]),
        "out_of_sample": _period([s for s in samples if s["date"] >= split_date]),
    }
