"""
SA Finance Alpha Terminal — On-Chain Analytics Domain
Computes derived metrics, on-chain score (0-100) and driver summaries
from Coin Metrics BTC / USDT / USDC DataFrames.

Design constraints:
  - Never mutates input DataFrames (always works on copies).
  - Never raises; missing data → warnings list, graceful fallback.
  - No SettingWithCopyWarning: all assignments on explicit copies.
  - All new columns use the canonical internal naming standard.
  - Score clamped to [0, 100].
  - Empty DF → score=None, regime="UNAVAILABLE".
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

import numpy as np
import pandas as pd

# SSR eşleşme uyarısı yalnızca bu pencere içindeki boşluklar için verilir. USDT verisi ~2014'ten,
# USDC ~2018 sonundan başlar; aradaki ~1450 gün doğal fark, güncel değeri etkilemez.
SSR_GAP_WINDOW_DAYS = 30


def _recent_ssr_gap_days(usdt_m: pd.DataFrame, usdc_m: pd.DataFrame) -> int:
    """Son SSR_GAP_WINDOW_DAYS gün içinde yalnızca bir stablecoin serisinin bulunduğu gün sayısı."""
    usdt_days = set(pd.to_datetime(usdt_m.dropna(subset=["_usdt"])["time"]).dt.normalize())
    usdc_days = set(pd.to_datetime(usdc_m.dropna(subset=["_usdc"])["time"]).dt.normalize())
    if not usdt_days or not usdc_days:
        return 0
    latest = max(max(usdt_days), max(usdc_days))
    cutoff = latest - pd.Timedelta(days=SSR_GAP_WINDOW_DAYS - 1)
    overlap_start = max(min(usdt_days), min(usdc_days), cutoff)
    return sum(1 for day in usdt_days ^ usdc_days if day >= overlap_start)


# ── Regime thresholds ─────────────────────────────────────────────────────────
_SCORE_START = 50
_REGIME_SUPPORTIVE = 65
_REGIME_FRAGILE = 40

# SA-22: Skor bileşenlerinin en az bu kadarı yoksa skor üretilmez (UNAVAILABLE).
MIN_SCORE_COVERAGE_PCT = 60.0
# SA-23: Son geçerli değeri en güncel tarihten bu kadar gün geride kalan sütun "eksik" sayılır.
_MAX_COLUMN_LAG_DAYS = 30
# SA-26: Trend karşılaştırmasında hedef tarihe en fazla bu kadar gün uzak gözlem kabul edilir.
_TREND_DATE_TOLERANCE_DAYS = 3
# SA-27: MVRV-Z için genişleyen (look-ahead'siz) std'nin minimum gözlem sayısı.
_MVRV_Z_MIN_PERIODS = 30


# ─── Dataclass ───────────────────────────────────────────────────────────────


@dataclass
class OnchainAnalytics:
    latest: dict
    trends: dict
    score: Optional[int]
    regime: str
    positive_drivers: list[str]
    negative_drivers: list[str]
    neutral_drivers: list[str]
    warnings: list[str]
    derived_columns: list[str]
    # SA-22/23: skorun dayandığı metrik kapsamı (%) ve ortak as-of tarihi
    coverage_pct: Optional[float] = None
    as_of_date: Optional[str] = None
    # Ekranda gösterilen iki okuma (domain.onchain_split.split_summary); skor hesabına girmez.
    split: Optional[dict] = None


# ─── Scalar helpers ───────────────────────────────────────────────────────────


def safe_numeric(series: pd.Series) -> pd.Series:
    """Coerce to numeric; replace inf with NaN."""
    s = pd.to_numeric(series, errors="coerce")
    return s.replace([np.inf, -np.inf], np.nan)


def safe_divide(numerator: pd.Series, denominator: pd.Series) -> pd.Series:
    """Element-wise division; NaN where denominator is 0 or NaN."""
    denom = denominator.replace(0, np.nan)
    return numerator / denom


def rolling_mean(series: pd.Series, window: int) -> pd.Series:
    return series.rolling(window=window, min_periods=window).mean()


def rolling_zscore(series: pd.Series, window: int) -> pd.Series:
    m = series.rolling(window=window, min_periods=window).mean()
    s = series.rolling(window=window, min_periods=window).std(ddof=0)
    s = s.replace(0, np.nan)
    return (series - m) / s


def pct_change(series: pd.Series, periods: int = 1) -> pd.Series:
    return series.pct_change(periods=periods) * 100


def latest_valid_value(series: pd.Series) -> Optional[float]:
    """Return last non-NaN value or None."""
    clean = series.dropna()
    if clean.empty:
        return None
    val = clean.iloc[-1]
    if math.isnan(val) or math.isinf(val):
        return None
    return float(val)


def _lv(df: pd.DataFrame, col: str) -> Optional[float]:
    if col not in df.columns:
        return None
    return latest_valid_value(df[col])


# ─── Metric computation ────────────────────────────────────────────────────────


def _compute_metrics(
    df: pd.DataFrame,
    usdt_df: Optional[pd.DataFrame],
    usdc_df: Optional[pd.DataFrame],
    warnings: list[str],
    derived: list[str],
) -> pd.DataFrame:
    """
    Add all derived columns to a COPY of df.
    Never modifies original.
    """
    out = df.copy()

    # ── 1. Estimated NUPL ─────────────────────────────────────────────────
    if "CapMVRVCur" in out.columns:
        mvrv = safe_numeric(out["CapMVRVCur"])
        # NUPL_Est = 1 - (1 / MVRV)  ; only when MVRV > 0
        valid_mvrv = mvrv.where(mvrv > 0, other=np.nan)
        out = out.copy()
        out["NUPL_Est"] = 1.0 - (1.0 / valid_mvrv)
        derived.append("NUPL_Est")
    else:
        warnings.append("CapMVRVCur missing; estimated NUPL and estimated realized cap cannot be calculated.")

    # ── 2. Estimated Realized Cap ─────────────────────────────────────────
    if "CapMrktCurUSD" in out.columns and "CapMVRVCur" in out.columns:
        mcap = safe_numeric(out["CapMrktCurUSD"])
        mvrv2 = safe_numeric(out["CapMVRVCur"]).where(safe_numeric(out["CapMVRVCur"]) > 0, np.nan)
        out["CapRealized_Est"] = mcap / mvrv2
        derived.append("CapRealized_Est")
    elif "CapMrktCurUSD" not in out.columns:
        warnings.append(
            "CapMrktCurUSD missing; estimated realized cap and estimated MVRV Z-Score cannot be calculated."
        )

    # ── 3. Estimated Realized Price ───────────────────────────────────────
    if "CapRealized_Est" in out.columns and "SplyCur" in out.columns:
        sply = safe_numeric(out["SplyCur"]).where(safe_numeric(out["SplyCur"]) > 0, np.nan)
        out["RealizedPrice_Est"] = safe_numeric(out["CapRealized_Est"]) / sply
        derived.append("RealizedPrice_Est")

    # ── 4. Estimated MVRV Z-Score ─────────────────────────────────────────
    if "CapMrktCurUSD" in out.columns and "CapRealized_Est" in out.columns:
        mcap = safe_numeric(out["CapMrktCurUSD"])
        rcap = safe_numeric(out["CapRealized_Est"])
        # SA-27: Tüm örnek std'si geleceği kullanır (look-ahead). Her gün yalnızca o güne kadarki
        # verinin genişleyen std'si kullanılır.
        mcap_std = mcap.expanding(min_periods=_MVRV_Z_MIN_PERIODS).std(ddof=0)
        mcap_std = mcap_std.where(mcap_std > 0, np.nan)
        z_series = (mcap - rcap) / mcap_std
        if z_series.notna().any():
            out["MVRV_Z_Est"] = z_series
            derived.append("MVRV_Z_Est")
        else:
            warnings.append("Insufficient market cap history; estimated MVRV Z-Score cannot be calculated.")

    # ── 5. Mayer Multiple ─────────────────────────────────────────────────
    if "PriceUSD" in out.columns:
        price = safe_numeric(out["PriceUSD"])
        ma200 = rolling_mean(price, 200)
        out["MayerMultiple"] = safe_divide(price, ma200)
        derived.append("MayerMultiple")

    # ── 6. Puell Multiple ─────────────────────────────────────────────────
    if "IssTotUSD" in out.columns:
        iss = safe_numeric(out["IssTotUSD"])
        ma365 = rolling_mean(iss, 365)
        out["PuellMultiple"] = safe_divide(iss, ma365)
        derived.append("PuellMultiple")

    # ── 7. Stablecoin Supply Ratio ────────────────────────────────────────
    # time kolonlari farkli dtype olabilir (str vs datetime64).
    # Guvli merge icin tum time kolonlarini normalize et (date-only datetime64).
    def _norm_time(df: pd.DataFrame) -> pd.DataFrame:
        d = df.copy()
        if "time" in d.columns:
            d["time"] = pd.to_datetime(d["time"], errors="coerce").dt.normalize()
        return d

    if "time" in out.columns:
        out["time"] = pd.to_datetime(out["time"], errors="coerce").dt.normalize()

    stable_cap: Optional[pd.Series] = None
    if usdt_df is not None and not usdt_df.empty and "CapMrktCurUSD" in usdt_df.columns:
        if usdc_df is not None and not usdc_df.empty and "CapMrktCurUSD" in usdc_df.columns:
            usdt_m = _norm_time(usdt_df[["time", "CapMrktCurUSD"]]).rename(columns={"CapMrktCurUSD": "_usdt"})
            usdc_m = _norm_time(usdc_df[["time", "CapMrktCurUSD"]]).rename(columns={"CapMrktCurUSD": "_usdc"})
            # SA-24: Yalnızca iki serinin de bulunduğu tarihler (inner join). fillna(0), USDC'nin bir gün
            # gecikmesinde stable toplamını yarıya indirip SSR'yi yapay olarak sıçratıyordu.
            usdt_m["_usdt"] = safe_numeric(usdt_m["_usdt"])
            usdc_m["_usdc"] = safe_numeric(usdc_m["_usdc"])
            merged = usdt_m.dropna(subset=["_usdt"]).merge(usdc_m.dropna(subset=["_usdc"]), on="time", how="inner")
            merged["_stable_total"] = merged["_usdt"] + merged["_usdc"]
            recent_gaps = _recent_ssr_gap_days(usdt_m, usdc_m)
            if recent_gaps > 0:
                warnings.append(
                    f"SSR: son {SSR_GAP_WINDOW_DAYS} günde {recent_gaps} gün USDT/USDC verisi eşleşmedi; "
                    "o günler SSR'ye katılmadı."
                )
            if "time" in out.columns:
                out = out.merge(merged[["time", "_stable_total"]], on="time", how="left")
                stable_cap = safe_numeric(out["_stable_total"]).where(safe_numeric(out["_stable_total"]) > 0, np.nan)
        else:
            warnings.append("USDC data unavailable; Stablecoin Supply Ratio uses USDT only.")
            usdt_m = _norm_time(usdt_df[["time", "CapMrktCurUSD"]]).rename(columns={"CapMrktCurUSD": "_stable_total"})
            if "time" in out.columns:
                out = out.merge(usdt_m, on="time", how="left")
                stable_cap = safe_numeric(out["_stable_total"]).where(safe_numeric(out["_stable_total"]) > 0, np.nan)
    elif usdc_df is not None and not usdc_df.empty and "CapMrktCurUSD" in usdc_df.columns:
        warnings.append("USDT data unavailable; Stablecoin Supply Ratio uses USDC only.")
        usdc_m = _norm_time(usdc_df[["time", "CapMrktCurUSD"]]).rename(columns={"CapMrktCurUSD": "_stable_total"})
        if "time" in out.columns:
            out = out.merge(usdc_m, on="time", how="left")
            stable_cap = safe_numeric(out["_stable_total"]).where(safe_numeric(out["_stable_total"]) > 0, np.nan)
    else:
        warnings.append("Both USDT and USDC unavailable; Stablecoin Supply Ratio cannot be calculated.")

    if stable_cap is not None and "CapMrktCurUSD" in out.columns:
        btc_cap = safe_numeric(out["CapMrktCurUSD"]).where(safe_numeric(out["CapMrktCurUSD"]) > 0, np.nan)
        out["StablecoinSupplyRatio"] = safe_divide(btc_cap, stable_cap)
        derived.append("StablecoinSupplyRatio")

    # ── 8. Exchange Net Flow ──────────────────────────────────────────────
    if "FlowInExNtv" in out.columns and "FlowOutExNtv" in out.columns:
        out["ExchangeNetFlow"] = safe_numeric(out["FlowInExNtv"]) - safe_numeric(out["FlowOutExNtv"])
        derived.append("ExchangeNetFlow")
        # SA-25: Yalnızca işarete bakmak ±0.001 BTC'yi ±5 puan yapıyordu; 90 günlük z-skor kullanılır.
        out["ExchangeNetFlow_Z"] = rolling_zscore(out["ExchangeNetFlow"], 90)
        derived.append("ExchangeNetFlow_Z")

    # ── 9. Exchange Reserve Ratio ─────────────────────────────────────────
    if "SplyExNtv" in out.columns and "SplyCur" in out.columns:
        sply_ex = safe_numeric(out["SplyExNtv"]).where(safe_numeric(out["SplyExNtv"]) >= 0, np.nan)
        sply_cur = safe_numeric(out["SplyCur"]).where(safe_numeric(out["SplyCur"]) > 0, np.nan)
        out["ExchangeReserveRatio"] = sply_ex / sply_cur
        derived.append("ExchangeReserveRatio")

    # ── 10. Exchange Inflow Stress ────────────────────────────────────────
    if "FlowInExNtv" in out.columns:
        flow_in = safe_numeric(out["FlowInExNtv"])
        ma30_in = rolling_mean(flow_in, 30).where(rolling_mean(flow_in, 30) > 0, np.nan)
        out["ExchangeInflowStress"] = safe_divide(flow_in, ma30_in)
        derived.append("ExchangeInflowStress")

    # ── 11. Exchange Outflow Stress ───────────────────────────────────────
    if "FlowOutExNtv" in out.columns:
        flow_out = safe_numeric(out["FlowOutExNtv"])
        ma30_out = rolling_mean(flow_out, 30).where(rolling_mean(flow_out, 30) > 0, np.nan)
        out["ExchangeOutflowStress"] = safe_divide(flow_out, ma30_out)
        derived.append("ExchangeOutflowStress")

    # ── 12. Network Activity Composite ────────────────────────────────────
    z_series: list[pd.Series] = []
    for col in ["AdrActCnt", "TxCnt", "TxTfrCnt"]:
        if col in out.columns:
            z = rolling_zscore(safe_numeric(out[col]), 90)
            z_series.append(z)
        else:
            warnings.append(f"{col} missing; NetworkActivityComposite uses available columns only.")
    if z_series:
        stacked = pd.concat(z_series, axis=1)
        # Faz 4 eksik veri politikası: bir satırda mevcut kolonlardan biri eksikse bileşik de eksiktir;
        # kalan kolonlarla yeniden ortalama alınmaz (eksik/bayat kolon bileşiği yükseltemez).
        out["NetworkActivityComposite"] = stacked.mean(axis=1, skipna=False)
        derived.append("NetworkActivityComposite")
    else:
        warnings.append("No columns available for NetworkActivityComposite.")

    # ── 13. Fee Pressure Ratio ────────────────────────────────────────────
    if "FeeTotNtv" in out.columns:
        fee = safe_numeric(out["FeeTotNtv"])
        if "TxCnt" in out.columns:
            denom_col = safe_numeric(out["TxCnt"]).where(safe_numeric(out["TxCnt"]) > 0, np.nan)
        elif "TxTfrCnt" in out.columns:
            denom_col = safe_numeric(out["TxTfrCnt"]).where(safe_numeric(out["TxTfrCnt"]) > 0, np.nan)
        else:
            denom_col = None
        if denom_col is not None:
            out["FeePressureRatio"] = safe_divide(fee, denom_col)
            derived.append("FeePressureRatio")

    # ── 14. Miner Revenue Estimate ────────────────────────────────────────
    if "FeeTotNtv" in out.columns and "PriceUSD" in out.columns and "IssTotUSD" in out.columns:
        fee_ntv = safe_numeric(out["FeeTotNtv"]).where(safe_numeric(out["FeeTotNtv"]) >= 0, np.nan)
        price = safe_numeric(out["PriceUSD"]).where(safe_numeric(out["PriceUSD"]) > 0, np.nan)
        iss_usd = safe_numeric(out["IssTotUSD"]).where(safe_numeric(out["IssTotUSD"]) >= 0, np.nan)
        out["FeeTotUSD_Est"] = fee_ntv * price
        out["MinerRevenue_Est"] = iss_usd + out["FeeTotUSD_Est"]
        derived.extend(["FeeTotUSD_Est", "MinerRevenue_Est"])

    # ── 15. Hashrate Trend Proxy ──────────────────────────────────────────
    if "HashRate" in out.columns:
        hr = safe_numeric(out["HashRate"]).where(safe_numeric(out["HashRate"]) > 0, np.nan)
        ma30 = rolling_mean(hr, 30).where(rolling_mean(hr, 30) > 0, np.nan)
        ma60 = rolling_mean(hr, 60).where(rolling_mean(hr, 60) > 0, np.nan)
        out["HashrateTrendProxy"] = safe_divide(ma30, ma60)
        derived.append("HashrateTrendProxy")

    # ── Clean up helper merge columns ─────────────────────────────────────
    for tmp in ["_usdt", "_usdc", "_stable_total"]:
        if tmp in out.columns:
            out = out.drop(columns=[tmp])

    # ── Final NaN/inf sweep ───────────────────────────────────────────────
    out = out.replace([np.inf, -np.inf], np.nan)

    return out


# ─── Latest dict ─────────────────────────────────────────────────────────────

_LATEST_KEYS: list[str] = [
    "CapMVRVCur",
    "AdrActCnt",
    "AdrBalCnt",
    "FlowInExNtv",
    "FlowOutExNtv",
    "SplyExNtv",
    "TxCnt",
    "TxTfrCnt",
    "HashRate",
    "FeeTotNtv",
    "ROI30d",
    "ROI1yr",
    "volume_reported_spot_usd_1d",
    "CapMrktCurUSD",
    "PriceUSD",
    "NUPL_Est",
    "CapRealized_Est",
    "RealizedPrice_Est",
    "MVRV_Z_Est",
    "MayerMultiple",
    "PuellMultiple",
    "StablecoinSupplyRatio",
    "ExchangeNetFlow",
    "ExchangeNetFlow_Z",
    "ExchangeReserveRatio",
    "ExchangeInflowStress",
    "ExchangeOutflowStress",
    "NetworkActivityComposite",
    "FeePressureRatio",
    "FeeTotUSD_Est",
    "MinerRevenue_Est",
    "HashrateTrendProxy",
]

_ALIASES = {
    "nupl_estimated": "NUPL_Est",
    "realized_cap_estimated": "CapRealized_Est",
    "mvrv_z_estimated": "MVRV_Z_Est",
}


def _build_latest(df: pd.DataFrame) -> dict:
    out: dict = {}
    for key in _LATEST_KEYS:
        out[key] = _lv(df, key)
    # backward-compat aliases
    for alias, canonical in _ALIASES.items():
        out[alias] = out.get(canonical)
    return out


# Skoru belirleyen kaynak sütunlar (as-of hizalaması bunlar üzerinden yapılır).
_ASOF_COLUMNS: list[str] = [
    "NUPL_Est",
    "MVRV_Z_Est",
    "MayerMultiple",
    "PuellMultiple",
    "StablecoinSupplyRatio",
    "ExchangeNetFlow_Z",
    "ExchangeReserveRatio",
    "ExchangeInflowStress",
    "ExchangeOutflowStress",
    "NetworkActivityComposite",
    "HashrateTrendProxy",
    "MinerRevenue_Est",
]


def _dedupe_calendar_days(df: pd.DataFrame) -> pd.DataFrame:
    """SA-26: Aynı takvim gününe ait birden fazla satır varsa sonuncusu tutulur."""
    if "time" not in df.columns:
        return df
    out = df.copy()
    out["time"] = pd.to_datetime(out["time"], errors="coerce").dt.normalize()
    out = out.dropna(subset=["time"]).sort_values("time", kind="stable")
    return out.drop_duplicates(subset=["time"], keep="last").reset_index(drop=True)


def _align_as_of(df: pd.DataFrame, warnings: list[str]) -> tuple[pd.DataFrame, Optional[str]]:
    """SA-23: Tüm (güncel) skor sütunlarının mevcut olduğu son ortak tarihe kadar keser.

    Son değeri en güncel tarihten >30 gün geride kalan sütunlar ortak tarihe dahil edilmez
    (bu sütunlar eksik sayılır ve kapsamı düşürür).
    """
    if df.empty or "time" not in df.columns:
        return df, None
    times = pd.to_datetime(df["time"], errors="coerce")
    if times.isna().all():
        return df, None
    max_date = times.max()
    last_dates: dict[str, pd.Timestamp] = {}
    stale_columns: list[str] = []
    for col in _ASOF_COLUMNS:
        if col not in df.columns:
            continue
        valid = times[safe_numeric(df[col]).notna()]
        if valid.empty:
            continue
        last = valid.max()
        if (max_date - last).days > _MAX_COLUMN_LAG_DAYS:
            warnings.append(
                f"{col}: son değer {last.date()} ({(max_date - last).days} gün eski); skora dahil edilmedi."
            )
            stale_columns.append(col)
            continue
        last_dates[col] = last
    if stale_columns:
        # K-1: uyarının söylediği gerçek olsun — bayat kolon hizalanmış veriden silinir, kapsam düşer.
        df = df.copy()
        df[stale_columns] = np.nan
    if not last_dates:
        return df, max_date.strftime("%Y-%m-%d")
    as_of = min(last_dates.values())
    if as_of < max_date:
        lagging = sorted(col for col, last in last_dates.items() if last == as_of)
        warnings.append(
            f"As-of hizalama: tüm metriklerin ortak son tarihi {as_of.date()} "
            f"(en güncel satır {max_date.date()}; geciken: {', '.join(lagging)})."
        )
    return df[times <= as_of].reset_index(drop=True), as_of.strftime("%Y-%m-%d")


# ─── Trends dict ─────────────────────────────────────────────────────────────


def _build_trends(df: pd.DataFrame) -> dict:
    trends: dict = {}
    times = pd.to_datetime(df["time"], errors="coerce") if "time" in df.columns else None

    def _change(col: str, periods: int) -> Optional[float]:
        if col not in df.columns:
            return None
        values = safe_numeric(df[col])
        if times is None or times.isna().all():
            # Tarih yoksa eski davranış: gözlem sayısı
            s = values.dropna()
            if len(s) <= periods:
                return None
            val_now, val_prev = float(s.iloc[-1]), float(s.iloc[-1 - periods])
        else:
            # SA-26: "7g" = 7 takvim günü; boşluk/duplicate gözlem sayısını kaydırmaz.
            series = pd.Series(values.values, index=times).dropna()
            series = series[~series.index.isna()]
            if series.empty:
                return None
            series = series[~series.index.duplicated(keep="last")].sort_index()
            now_date = series.index[-1]
            target = now_date - pd.Timedelta(days=periods)
            earlier = series[series.index <= target]
            if earlier.empty:
                return None
            prev_date = earlier.index[-1]
            if (target - prev_date).days > _TREND_DATE_TOLERANCE_DAYS:
                return None
            val_now, val_prev = float(series.iloc[-1]), float(earlier.iloc[-1])
        if val_prev == 0 or math.isnan(val_prev):
            return None
        return round((val_now - val_prev) / abs(val_prev) * 100, 4)

    pairs: list[tuple[str, str, int]] = [
        ("CapMVRVCur", "CapMVRVCur_7d_change", 7),
        ("CapMVRVCur", "CapMVRVCur_30d_change", 30),
        ("AdrActCnt", "AdrActCnt_7d_change", 7),
        ("AdrActCnt", "AdrActCnt_30d_change", 30),
        ("SplyExNtv", "SplyExNtv_7d_change", 7),
        ("SplyExNtv", "SplyExNtv_30d_change", 30),
        ("PriceUSD", "PriceUSD_7d_change", 7),
        ("PriceUSD", "PriceUSD_30d_change", 30),
        ("NUPL_Est", "nupl_est_7d_change", 7),
        ("NUPL_Est", "nupl_est_30d_change", 30),
        ("RealizedPrice_Est", "realized_price_est_30d_change", 30),
        ("MVRV_Z_Est", "mvrv_z_est_7d_change", 7),
        ("MVRV_Z_Est", "mvrv_z_est_30d_change", 30),
        ("MayerMultiple", "mayer_multiple_30d_change", 30),
        ("PuellMultiple", "puell_multiple_30d_change", 30),
        ("StablecoinSupplyRatio", "ssr_30d_change", 30),
        ("ExchangeReserveRatio", "exchange_reserve_ratio_30d_change", 30),
        ("NetworkActivityComposite", "network_activity_composite_30d_change", 30),
        ("MinerRevenue_Est", "miner_revenue_est_30d_change", 30),
        ("HashrateTrendProxy", "hashrate_trend_proxy_30d_change", 30),
    ]
    for col, key, periods in pairs:
        trends[key] = _change(col, periods)

    return trends


# ─── Score logic ─────────────────────────────────────────────────────────────


def _clamp(score: float) -> int:
    return max(0, min(100, int(round(score))))


# Her bileşen simetrik: en iyi durumda +k, en kötü durumda −k (SA-25).
_SCORE_COMPONENTS = 12


def _ladder(value: Optional[float], cuts: tuple[float, float, float], points: tuple[float, float]) -> Optional[float]:
    """Düşük değer = destekleyici: v<c1 → +p_big, v≤c2 → +p_small, v≤c3 → −p_small, aksi → −p_big."""
    if value is None:
        return None
    big, small = points
    if value < cuts[0]:
        return big
    if value <= cuts[1]:
        return small
    if value <= cuts[2]:
        return -small
    return -big


def _symmetric_band(
    value: Optional[float], low: float, high: float, points: float, *, invert: bool = False
) -> Optional[float]:
    """v<low → +p, v>high → −p, arası 0 (invert=True ise işaretler ters)."""
    if value is None:
        return None
    if value < low:
        result = points
    elif value > high:
        result = -points
    else:
        result = 0.0
    return -result if invert else result


def _stress_points(value: Optional[float], points: tuple[float, float]) -> Optional[float]:
    """Stres oranı: >2.0 → büyük, >1.5 → küçük, aksi 0 (işareti çağıran belirler)."""
    if value is None:
        return None
    if value > 2.0:
        return points[0]
    if value > 1.5:
        return points[1]
    return 0.0


def _score_components(latest: dict, trends: dict) -> dict[str, Optional[float]]:
    inflow = _stress_points(latest.get("ExchangeInflowStress"), (6, 3))
    outflow = _stress_points(latest.get("ExchangeOutflowStress"), (6, 3))
    return {
        "nupl": _ladder(latest.get("NUPL_Est"), (0.25, 0.50, 0.70), (6, 2)),
        "mvrv_z": _ladder(latest.get("MVRV_Z_Est"), (2, 5, 7), (6, 2)),
        "mayer": _ladder(latest.get("MayerMultiple"), (1.0, 1.5, 2.4), (6, 2)),
        "puell": _ladder(latest.get("PuellMultiple"), (0.7, 1.5, 3.0), (6, 2)),
        "ssr": _symmetric_band(trends.get("ssr_30d_change"), -5, 5, 5),
        # SA-25: net akış z-skoru (|z|≤1 nötr)
        "netflow": _symmetric_band(latest.get("ExchangeNetFlow_Z"), -1, 1, 5),
        # Rezerv oranı: ±%1 içi nötr (SA-54: sıfır değişim negatif sayılmaz)
        "reserve": _symmetric_band(trends.get("exchange_reserve_ratio_30d_change"), -1, 1, 4),
        "inflow_stress": -inflow if inflow is not None else None,
        "outflow_stress": outflow,
        "network": _symmetric_band(latest.get("NetworkActivityComposite"), -0.5, 0.5, 5, invert=True),
        "hashrate": _symmetric_band(latest.get("HashrateTrendProxy"), 0.95, 1.05, 3, invert=True),
        "miner_revenue": _symmetric_band(trends.get("miner_revenue_est_30d_change"), -5, 5, 2, invert=True),
    }


def score_coverage_pct(latest: dict, trends: dict) -> float:
    """SA-22: Skor bileşenlerinden kaçının verisi var (%)."""
    components = _score_components(latest, trends)
    available = sum(1 for value in components.values() if value is not None)
    return round(100.0 * available / len(components), 1)


# Eksik veri politikası (Faz 4, kullanıcı kararı 2026-12-08: en kötü durum): verisi olmayan bileşen
# alabileceği en düşük puanla girer; eksik ya da bayat kolon skoru yükseltemez (P2). Değerler
# `_score_components` içindeki bantların alt sınırıdır (tests/quant ile eşitliği denetlenir).
MISSING_COMPONENT_POINTS: dict[str, float] = {
    "nupl": -6,
    "mvrv_z": -6,
    "mayer": -6,
    "puell": -6,
    "ssr": -5,
    "netflow": -5,
    "reserve": -4,
    "inflow_stress": -6,
    "outflow_stress": 0,
    "network": -5,
    "hashrate": -3,
    "miner_revenue": -2,
}


def _score_from_metrics(latest: dict, trends: dict) -> int:
    score = float(_SCORE_START)
    for key, value in _score_components(latest, trends).items():
        score += MISSING_COMPONENT_POINTS[key] if value is None else value
    return _clamp(score)


def _regime_label(score: int) -> str:
    if score >= _REGIME_SUPPORTIVE:
        return "ON-CHAIN SUPPORTIVE"
    if score <= _REGIME_FRAGILE:
        return "ON-CHAIN FRAGILE"
    return "ON-CHAIN NEUTRAL / MIXED"


# ─── Driver logic ─────────────────────────────────────────────────────────────


def _build_drivers(latest: dict, trends: dict) -> tuple[list[str], list[str], list[str]]:
    pos: list[str] = []
    neg: list[str] = []
    neu: list[str] = []

    # ── Estimated NUPL ────────────────────────────────────────────────────
    nupl = latest.get("NUPL_Est")
    if nupl is not None:
        if nupl < 0:
            pos.append("Estimated NUPL capitulation / unrealized loss bölgesinde.")
        elif nupl < 0.25:
            pos.append("Estimated NUPL düşük-orta kâr bölgesinde; aşırı ısınma sinyali sınırlı.")
        elif nupl <= 0.50:
            pos.append("Estimated NUPL orta kâr bölgesinde; ısınma sınırlı.")
        elif nupl < 0.70:
            neg.append("Estimated NUPL yüksek kâr bölgesine yaklaşıyor; kâr realizasyonu riski artıyor.")
        else:
            neg.append("Estimated NUPL tarihsel olarak aşırı kâr / ısınma bölgesinde.")

    # ── Estimated MVRV Z-Score ────────────────────────────────────────────
    mz = latest.get("MVRV_Z_Est")
    if mz is not None:
        if mz < 0:
            pos.append("Estimated MVRV Z-Score düşük/değerleme baskısı bölgesinde.")
        elif mz < 2:
            pos.append("Estimated MVRV Z-Score düşük-normal değerleme bölgesinde.")
        elif mz <= 5:
            pos.append("Estimated MVRV Z-Score boğa genişleme bölgesinde; aşırı değerleme yok.")
        elif mz <= 7:
            neg.append("Estimated MVRV Z-Score ısınma bölgesine yaklaşıyor.")
        else:
            neg.append("Estimated MVRV Z-Score tarihsel aşırı değerleme bölgesinde.")

    # ── Mayer Multiple ────────────────────────────────────────────────────
    mm = latest.get("MayerMultiple")
    if mm is not None:
        if mm < 1.0:
            pos.append("Mayer Multiple uzun vadeli ortalamanın altında.")
        elif mm <= 1.5:
            pos.append("Mayer Multiple trend üstü ama aşırı ısınma bölgesinde değil.")
        elif mm <= 2.4:
            neg.append("Mayer Multiple tarihsel ısınma bölgesine yaklaşıyor.")
        else:
            neg.append("Mayer Multiple tarihsel aşırı ısınma bölgesinde.")

    # ── Puell Multiple ────────────────────────────────────────────────────
    pm = latest.get("PuellMultiple")
    if pm is not None:
        if pm < 0.7:
            pos.append("Puell Multiple madenci gelir tarafında tarihsel dip bölgesinde.")
        elif pm <= 1.5:
            pos.append("Puell Multiple normal madenci gelir bölgesinde.")
        elif pm <= 3.0:
            neg.append("Puell Multiple yükselmiş madenci geliri gösteriyor.")
        else:
            neg.append("Puell Multiple madenci gelir tarafında tarihsel ısınma riskine işaret ediyor.")

    # ── Exchange Net Flow ─────────────────────────────────────────────────
    enf_z = latest.get("ExchangeNetFlow_Z")
    if enf_z is not None:
        if enf_z < -1:
            pos.append("Borsalardan olağandışı net BTC çıkışı var (90g z < −1); spot arz baskısı azalıyor.")
        elif enf_z > 1:
            neg.append("Borsalara olağandışı net BTC girişi var (90g z > 1); potansiyel satış baskısı artıyor.")
        else:
            neu.append("Borsa net akışı 90 günlük normal aralıkta.")

    # ── Exchange Reserve Ratio ────────────────────────────────────────────
    err_chg = trends.get("exchange_reserve_ratio_30d_change")
    if err_chg is not None:
        if err_chg < -1:
            pos.append("Exchange reserve ratio 30 günlük bazda düşüyor.")
        elif err_chg > 1:
            neg.append("Exchange reserve ratio 30 günlük bazda artıyor.")
        else:
            neu.append("Exchange reserve ratio 30 günlük bazda yatay.")

    # ── Exchange Inflow Stress ────────────────────────────────────────────
    eis = latest.get("ExchangeInflowStress")
    if eis is not None:
        if eis > 2.0:
            neg.append("Exchange inflow stress çok yükseldi; borsa girişlerinde anormal artış var.")
        elif eis > 1.5:
            neg.append("Exchange inflow stress yükseldi; borsa girişlerinde anormal artış var.")

    # ── Exchange Outflow Stress ───────────────────────────────────────────
    eos = latest.get("ExchangeOutflowStress")
    if eos is not None:
        if eos > 2.0:
            pos.append("Exchange outflow stress çok güçlü; borsalardan belirgin BTC çıkışı var.")
        elif eos > 1.5:
            pos.append("Exchange outflow stress güçlü; borsalardan BTC çıkışı hızlandı.")

    # ── Network Activity Composite ────────────────────────────────────────
    nac = latest.get("NetworkActivityComposite")
    if nac is not None:
        if nac > 0.5:
            pos.append("Network activity composite pozitif bölgede; ağ kullanımı artıyor.")
        elif nac < -0.5:
            neg.append("Network activity composite zayıf bölgede; ağ kullanımı düşük.")
        else:
            neu.append("Network activity composite nötr bölgede.")

    # ── Stablecoin Supply Ratio ───────────────────────────────────────────
    ssr_chg = trends.get("ssr_30d_change")
    if ssr_chg is not None:
        if ssr_chg < -5:
            pos.append("Stablecoin Supply Ratio 30 günlük bazda düşüyor; stablecoin likiditesi artıyor.")
        elif ssr_chg > 5:
            neg.append("Stablecoin Supply Ratio 30 günlük bazda artıyor; stablecoin likiditesi zayıflıyor.")
        else:
            neu.append("Stablecoin Supply Ratio 30 günlük bazda yatay.")

    # ── Hashrate Trend Proxy ──────────────────────────────────────────────
    htp = latest.get("HashrateTrendProxy")
    if htp is not None:
        if htp > 1.05:
            pos.append("Hashrate trend proxy kısa vadeli ağ gücünün toparlandığını gösteriyor.")
        elif htp < 0.95:
            neg.append("Hashrate trend proxy zayıflıyor; kısa vadeli hash gücü düşüşte.")
        else:
            neu.append("Hashrate trend proxy nötr bölgede.")

    # ── Miner Revenue Estimate ────────────────────────────────────────────
    mr_chg = trends.get("miner_revenue_est_30d_change")
    if mr_chg is not None:
        if mr_chg > 5:
            pos.append("Miner revenue estimate 30 günlük bazda toparlanıyor (tek başına yön sinyali değildir).")
        elif mr_chg < -5:
            neg.append("Miner revenue estimate 30 günlük bazda düşüyor.")
        else:
            neu.append("Miner revenue estimate 30 günlük bazda yatay.")

    # ── Fee Pressure Ratio ────────────────────────────────────────────────
    fpr = latest.get("FeePressureRatio")
    if fpr is not None and fpr > 0:
        neu.append("Fee pressure ratio hesaplandı; ağ yoğunluğu takipte.")

    return pos, neg, neu


# ─── Main entrypoint ─────────────────────────────────────────────────────────


def build_onchain_analytics(
    btc_df: pd.DataFrame,
    usdt_df: Optional[pd.DataFrame] = None,
    usdc_df: Optional[pd.DataFrame] = None,
) -> OnchainAnalytics:
    """
    Build full on-chain analytics from Coin Metrics DataFrames.
    Never raises. Empty input → score=None, regime=UNAVAILABLE.
    """
    warnings: list[str] = []
    derived: list[str] = []

    # ── Empty guard ───────────────────────────────────────────────────────
    if btc_df is None or btc_df.empty:
        warnings.append("BTC DataFrame boş; on-chain analytics hesaplanamıyor.")
        return OnchainAnalytics(
            latest={},
            trends={},
            score=None,
            regime="UNAVAILABLE",
            positive_drivers=[],
            negative_drivers=[],
            neutral_drivers=[],
            warnings=warnings,
            derived_columns=[],
        )

    # ── Sort by time ──────────────────────────────────────────────────────
    df = btc_df.copy()
    if "time" in df.columns:
        before = len(df)
        df = _dedupe_calendar_days(df)
        if len(df) < before:
            warnings.append(f"{before - len(df)} duplicate/geçersiz tarih satırı ayıklandı (SA-26).")

    # ── Normalize stable DFs ──────────────────────────────────────────────
    def _norm_stable(sdf: Optional[pd.DataFrame]) -> Optional[pd.DataFrame]:
        if sdf is None or sdf.empty:
            return None
        s = sdf.copy()
        if "time" in s.columns:
            # Always parse to datetime64 so merge keys match BTC df
            s["time"] = pd.to_datetime(s["time"], errors="coerce")
        if "CapMrktCurUSD" in s.columns:
            s["CapMrktCurUSD"] = safe_numeric(s["CapMrktCurUSD"])
        return s

    usdt_norm = _norm_stable(usdt_df)
    usdc_norm = _norm_stable(usdc_df)

    # ── Compute metrics ───────────────────────────────────────────────────
    try:
        df_computed = _compute_metrics(df, usdt_norm, usdc_norm, warnings, derived)
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"Metric computation error: {exc}")
        df_computed = df

    # ── As-of hizalama (SA-23) ─────────────────────────────────────────────
    df_aligned, as_of_date = _align_as_of(df_computed, warnings)

    # ── Latest / trends ───────────────────────────────────────────────────
    latest = _build_latest(df_aligned)
    trends = _build_trends(df_aligned)

    # ── Score & regime ────────────────────────────────────────────────────
    coverage = score_coverage_pct(latest, trends)
    try:
        score = _score_from_metrics(latest, trends)
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"Score calculation error: {exc}")
        score = None
    if score is not None and coverage < MIN_SCORE_COVERAGE_PCT:
        warnings.append(
            f"On-chain skor kapsamı %{coverage:.0f} < %{MIN_SCORE_COVERAGE_PCT:.0f}; skor üretilmedi (UNAVAILABLE)."
        )
        score = None

    regime = _regime_label(score) if score is not None else "UNAVAILABLE"

    # ── Drivers ───────────────────────────────────────────────────────────
    try:
        pos_drivers, neg_drivers, neu_drivers = _build_drivers(latest, trends)
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"Driver build error: {exc}")
        pos_drivers, neg_drivers, neu_drivers = [], [], []

    return OnchainAnalytics(
        latest=latest,
        trends=trends,
        score=score,
        regime=regime,
        positive_drivers=pos_drivers,
        negative_drivers=neg_drivers,
        neutral_drivers=neu_drivers,
        warnings=warnings,
        derived_columns=list(set(derived)),
        coverage_pct=coverage,
        as_of_date=as_of_date,
    )
