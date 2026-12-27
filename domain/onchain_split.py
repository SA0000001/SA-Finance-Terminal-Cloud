"""On-Chain sekmesinde gösterilen iki okuma (Serhat onayı, 2026-12-27).

Eski tek skor (`domain.onchain_analytics`) donuktur; günlük kayıt için hesaplanmaya devam eder ve bu modül
onu değiştirmez. Burada aynı türetilmiş kolonlardan iki okuma üretilir:

  Değerleme   0 = son 4 yılın en ucuzu, 100 = en pahalısı (MVRV, Mayer, Puell)
  Akış ve ağ  50 = değişim yok, 0 = güçlü azalma, 100 = güçlü artış (stablecoin miktarı, ağ, hashrate)

Kurallar:
  - Geleceğe bakmaz: her gün yalnızca o güne kadarki son 4 yılla kıyaslanır (P7).
  - Bir bileşen eksikse okuma üretilmez (None); eksik veri hiçbir yöne puan getiremez (P1, P2).
  - Borsa rezervi ve net akış puanlanmaz; yalnızca birbirini tutup tutmadığı raporlanır.
"""

from __future__ import annotations

from typing import Optional

import numpy as np
import pandas as pd

from domain.onchain_analytics import rolling_mean, safe_numeric

SPLIT_VERSION = "1"
WINDOW_DAYS = 4 * 365  # bir halving döngüsü
MIN_HISTORY_DAYS = 365
SMOOTH_DAYS = 7  # hafta içi / hafta sonu dalgası
CHANGE_DAYS = 30
FULL_SCALE_QUANTILE = 0.90  # son 4 yıldaki mutlak değişimin bu dilimi 0/100 ucuna denk gelir
# Rezervdeki günlük değişim ile net akış arasındaki fark, dolaşımdaki arzın bu payını aşarsa veri tutarsızdır.
EXCHANGE_GAP_LIMIT = 0.001
EXCHANGE_GAP_LOOKBACK_DAYS = 30

VALUATION_COLUMNS = ("valuation_mvrv", "valuation_mayer", "valuation_puell")
FLOW_COLUMNS = ("flow_stablecoin", "flow_network", "flow_hashrate")

VALUATION_LABELS = ("Çok ucuz", "Ucuz", "Normal", "Pahalı", "Çok pahalı")
FLOW_LABELS = ("Çok zayıf", "Zayıf", "Nötr", "Güçlü", "Çok güçlü")


def band_label(value: Optional[float], labels: tuple[str, ...]) -> Optional[str]:
    """0-20-40-60-80-100 bantları; sınır değeri üst banda girer. Etiket ekrandaki tam sayıya göre verilir."""
    if value is None or pd.isna(value):
        return None
    return labels[min(int(round(value) // 20), 4)]


def rolling_percentile(series: pd.Series) -> pd.Series:
    """Değerin, kendisi dahil son 4 yıl içindeki sıra yüzdesi (0-100)."""
    window = series.rolling(WINDOW_DAYS, min_periods=MIN_HISTORY_DAYS)
    rank, count = window.rank(method="average"), window.count()
    return ((rank - 1) / (count - 1) * 100).where(series.notna())


def signed_score(change: pd.Series) -> pd.Series:
    """Sıfır değişim 50'dir; işaret korunur, ölçek son 4 yılın tipik büyük değişimidir."""
    scale = change.abs().rolling(WINDOW_DAYS, min_periods=MIN_HISTORY_DAYS).quantile(FULL_SCALE_QUANTILE)
    return (50 + 50 * change / scale.where(scale > 0)).clip(0, 100)


def exchange_consistent(df: pd.DataFrame) -> pd.Series:
    """Son 30 günde rezerv değişimi net akışla uyuşuyor mu? (1.0 evet, 0.0 hayır, NaN bilinmiyor)"""
    if not {"SplyExNtv", "ExchangeNetFlow", "SplyCur"} <= set(df.columns):
        return pd.Series(np.nan, index=df.index)
    gap = (safe_numeric(df["SplyExNtv"]).diff() - safe_numeric(df["ExchangeNetFlow"])).abs()
    worst = (gap / safe_numeric(df["SplyCur"])).rolling(EXCHANGE_GAP_LOOKBACK_DAYS).max()
    return (worst <= EXCHANGE_GAP_LIMIT).astype(float).where(worst.notna())


def has_market_cap(df: Optional[pd.DataFrame]) -> bool:
    return df is not None and "CapMrktCurUSD" in df.columns and bool(safe_numeric(df["CapMrktCurUSD"]).notna().any())


def build_onchain_split(df: pd.DataFrame, stablecoins_complete: bool = True) -> pd.DataFrame:
    """`_compute_metrics` çıktısından günlük iki okuma ve bileşenleri. Girdi değiştirilmez.

    `_compute_metrics` USDT ya da USDC yoksa SSR'yi tek seriyle hesaplar. O durumda toplam miktar
    bilinmediği için `stablecoins_complete=False` verilir ve stablecoin bileşeni üretilmez.
    """
    src = df.set_axis(pd.DatetimeIndex(pd.to_datetime(df["time"])).normalize())
    # Takvimde boş gün varsa NaN satırıdır; "30 gün önce" satır değil gün sayısıdır.
    src = src[~src.index.duplicated(keep="last")].sort_index().asfreq("D")
    out = pd.DataFrame(index=src.index)

    def col(name: str) -> pd.Series:
        return safe_numeric(src[name]) if name in src.columns else pd.Series(np.nan, index=src.index)

    out["valuation_mvrv"] = rolling_percentile(col("CapMVRVCur"))
    out["valuation_mayer"] = rolling_percentile(col("MayerMultiple"))
    out["valuation_puell"] = rolling_percentile(rolling_mean(col("PuellMultiple"), SMOOTH_DAYS))

    # SSR = BTC piyasa değeri / stablecoin toplamı → fiyat etkisinden arınmış stablecoin miktarı
    ssr = col("StablecoinSupplyRatio") if stablecoins_complete else pd.Series(np.nan, index=src.index)
    stable = col("CapMrktCurUSD") / ssr.where(ssr > 0)
    out["stablecoin_change_pct"] = (stable / stable.shift(CHANGE_DAYS) - 1) * 100
    out["flow_stablecoin"] = signed_score(out["stablecoin_change_pct"])
    out["flow_network"] = signed_score(rolling_mean(col("NetworkActivityComposite"), SMOOTH_DAYS))
    out["flow_hashrate"] = signed_score(col("HashrateTrendProxy") - 1)

    out["valuation"] = out[list(VALUATION_COLUMNS)].mean(axis=1, skipna=False)
    out["flow"] = out[list(FLOW_COLUMNS)].mean(axis=1, skipna=False)
    out["exchange_consistent"] = exchange_consistent(src)
    return out


# Türetilmiş veri tablosuna eklenen grafik kolonları
CHART_COLUMNS = {"valuation": "OnchainValuation", "flow": "OnchainFlow"}


def split_summary(split: Optional[pd.DataFrame], as_of_date: Optional[str]) -> dict:
    """Ekrana ve anlık görüntüye giden tek günlük özet. Okunamayan her alan None'dır."""
    row = pd.Series(dtype=float)
    if split is not None and as_of_date is not None and pd.Timestamp(as_of_date) in split.index:
        row = split.loc[pd.Timestamp(as_of_date)]

    def value(name: str) -> Optional[float]:
        got = row.get(name)
        return None if got is None or pd.isna(got) else float(got)

    consistent = value("exchange_consistent")
    return {
        "version": SPLIT_VERSION,
        "valuation": value("valuation"),
        "valuation_label": band_label(value("valuation"), VALUATION_LABELS),
        "flow": value("flow"),
        "flow_label": band_label(value("flow"), FLOW_LABELS),
        "components": {name: value(name) for name in (*VALUATION_COLUMNS, *FLOW_COLUMNS)},
        "stablecoin_change_pct": value("stablecoin_change_pct"),
        "exchange_consistent": None if consistent is None else consistent == 1.0,
    }
