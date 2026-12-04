"""
SA Finance Alpha Terminal — Coin Metrics Community API client
=============================================================
Ücretsiz (API anahtarsız) Community API'den günlük (1d) metrikleri çeker.
GitHub'daki coinmetrics/data CSV deposu güncellenmediğinde bu kaynak kullanılır.

Tasarım:
  - Yalnızca `requests` kullanır (ek bağımlılık yok).
  - Katalogu (catalog-v2) çalışma anında okur ve istek listesini katalogla
    kesiştirir; planda olmayan bir metrik tüm isteği 403'e düşürmesin diye.
  - Cache DataFrame verilirse sadece son tarihten ~7 gün öncesinden itibaren
    çeker (artımlı güncelleme); yoksa tüm geçmişi çeker.
  - Hiçbir koşulda raise etmez; hata → None (çağıran taraf fallback yapar).
"""
from __future__ import annotations

import logging
import time
from datetime import timedelta
from typing import Iterable, Optional

import pandas as pd
import requests

LOGGER = logging.getLogger(__name__)

BASE_URL = "https://community-api.coinmetrics.io/v4"

# BTC için panelin / analytics'in kullandığı günlük metrikler.
BTC_METRICS: list[str] = [
    "PriceUSD", "CapMrktCurUSD", "CapMVRVCur", "SplyCur", "IssTotUSD",
    "FeeTotNtv", "TxCnt", "TxTfrCnt", "AdrActCnt", "AdrBalCnt", "HashRate",
    "FlowInExNtv", "FlowOutExNtv", "SplyExNtv",
    "ROI30d", "ROI1yr", "volume_reported_spot_usd_1d",
]
STABLE_METRICS: list[str] = ["CapMrktCurUSD"]

_FIRST_DATE      = "2009-01-03"
_OVERLAP_DAYS    = 7        # artımlı çekimde geri bindirme (son günler revize olabilir)
_CHUNK           = 12       # istek başına metrik sayısı (URL kısa kalsın)
_PAGE_SIZE       = 10000
_TIMEOUT         = 30
_MAX_RETRIES     = 3
_RETRY_SLEEP_SEC = 6.5      # Community limit: 10 istek / 6 sn


def _get_json(url: str, params: Optional[dict] = None) -> Optional[dict]:
    """GET + 429 retry. Hata → None."""
    for attempt in range(_MAX_RETRIES):
        try:
            resp = requests.get(url, params=params, timeout=_TIMEOUT)
            if resp.status_code == 429:
                time.sleep(_RETRY_SLEEP_SEC)
                continue
            resp.raise_for_status()
            return resp.json()
        except Exception as exc:  # noqa: BLE001
            LOGGER.warning("Coin Metrics API error (%s): %s", url, exc)
            return None
    LOGGER.warning("Coin Metrics API rate-limited: %s", url)
    return None


def list_daily_metrics(asset: str) -> Optional[set[str]]:
    """Varlık için community planında açık olan 1d metriklerin kümesi. Hata → None."""
    payload = _get_json(f"{BASE_URL}/catalog-v2/asset-metrics", {"assets": asset})
    if not payload:
        return None
    try:
        entries = payload.get("data") or []
        if not entries:
            return None
        out: set[str] = set()
        for m in entries[0].get("metrics", []):
            if any(f.get("frequency") == "1d" for f in m.get("frequencies", [])):
                out.add(m["metric"])
        return out or None
    except Exception as exc:  # noqa: BLE001
        LOGGER.warning("Coin Metrics catalog parse error: %s", exc)
        return None


def _fetch_chunk(asset: str, metrics: list[str], start_time: str) -> Optional[pd.DataFrame]:
    """Tek metrik grubunu sayfalayarak çek. Hata → None."""
    params: Optional[dict] = {
        "assets": asset,
        "metrics": ",".join(metrics),
        "frequency": "1d",
        "start_time": start_time,
        "page_size": _PAGE_SIZE,
        "paging_from": "start",
    }
    url: Optional[str] = f"{BASE_URL}/timeseries/asset-metrics"
    rows: list[dict] = []
    guard = 0
    while url and guard < 50:
        payload = _get_json(url, params)
        if payload is None:
            return None
        rows.extend(payload.get("data") or [])
        url    = payload.get("next_page_url")
        params = None            # next_page_url sorguyu zaten içerir
        guard += 1
    if not rows:
        return pd.DataFrame(columns=["time", *metrics])
    df = pd.DataFrame(rows).drop(columns=["asset"], errors="ignore")
    df["time"] = pd.to_datetime(df["time"], errors="coerce", utc=True).dt.strftime("%Y-%m-%d")
    for c in df.columns:
        if c != "time":
            df[c] = pd.to_numeric(df[c], errors="coerce")
    return df.dropna(subset=["time"])


def fetch_asset_daily(
    asset: str,
    wanted: Iterable[str],
    cached_df: Optional[pd.DataFrame] = None,
) -> Optional[pd.DataFrame]:
    """
    Günlük metrikleri çek ve (varsa) cache ile birleştir.

    Döndürür: 'time' + metrik kolonlarını içeren DataFrame (time artan sıralı),
              hata/boş sonuçta None.
    """
    available = list_daily_metrics(asset)
    if not available:
        return None
    metrics = [m for m in dict.fromkeys(wanted) if m in available]
    if not metrics:
        return None

    # Artımlı mı, tam çekim mi?
    start = _FIRST_DATE
    base: Optional[pd.DataFrame] = None
    if (
        cached_df is not None and not cached_df.empty
        and "time" in cached_df.columns
        and all(m in cached_df.columns for m in metrics)
    ):
        last = pd.to_datetime(cached_df["time"], errors="coerce").max()
        if pd.notna(last):
            start = (last - timedelta(days=_OVERLAP_DAYS)).strftime("%Y-%m-%d")
            base = cached_df

    merged: Optional[pd.DataFrame] = None
    for i in range(0, len(metrics), _CHUNK):
        part = _fetch_chunk(asset, metrics[i:i + _CHUNK], start)
        if part is None:
            return None
        merged = part if merged is None else merged.merge(part, on="time", how="outer")
    if merged is None or merged.empty:
        return None

    if base is not None:
        base = base.copy()
        base["time"] = pd.to_datetime(base["time"], errors="coerce").dt.strftime("%Y-%m-%d")
        keep = base[base["time"] < start]
        merged = pd.concat([keep, merged], ignore_index=True, sort=False)

    return merged.drop_duplicates(subset="time", keep="last").sort_values("time").reset_index(drop=True)
