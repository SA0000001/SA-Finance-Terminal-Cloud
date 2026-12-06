"""Coin Metrics Community API client + onchain_data entegrasyonu (ağ yok, mock)."""

from __future__ import annotations

import os
import time
from unittest.mock import MagicMock, patch

import pandas as pd

from services import coinmetrics_api as cm


def _resp(payload, status=200):
    r = MagicMock()
    r.status_code = status
    r.json.return_value = payload
    r.raise_for_status.side_effect = None if status < 400 else Exception(f"HTTP {status}")
    return r


CATALOG = {
    "data": [
        {
            "asset": "btc",
            "metrics": [
                {"metric": "PriceUSD", "frequencies": [{"frequency": "1d"}]},
                {"metric": "CapMVRVCur", "frequencies": [{"frequency": "1d"}, {"frequency": "1b"}]},
                {"metric": "OnlyHourly", "frequencies": [{"frequency": "1h"}]},
            ],
        }
    ]
}


def _ts(rows, next_url=None):
    d = {"data": rows}
    if next_url:
        d["next_page_url"] = next_url
    return d


def test_list_daily_metrics_filters_1d():
    with patch.object(cm.requests, "get", return_value=_resp(CATALOG)):
        assert cm.list_daily_metrics("btc") == {"PriceUSD", "CapMVRVCur"}


def test_fetch_requests_only_available_metrics_and_follows_paging():
    calls = []

    def fake_get(url, params=None, timeout=None):
        calls.append((url, params))
        if "catalog" in url:
            return _resp(CATALOG)
        if params is not None:  # ilk sayfa
            assert params["metrics"] == "PriceUSD,CapMVRVCur"  # OnlyHourly/Bilinmeyen yok
            return _resp(
                _ts(
                    [
                        {
                            "asset": "btc",
                            "time": "2026-12-01T00:00:00.000000000Z",
                            "PriceUSD": "70000.5",
                            "CapMVRVCur": "1.2",
                        }
                    ],
                    "https://x/next",
                )
            )
        return _resp(
            _ts([{"asset": "btc", "time": "2026-12-02T00:00:00.000000000Z", "PriceUSD": "71000", "CapMVRVCur": "1.3"}])
        )

    with patch.object(cm.requests, "get", side_effect=fake_get):
        df = cm.fetch_asset_daily("btc", ["PriceUSD", "CapMVRVCur", "OnlyHourly", "Nope"])
    assert list(df["time"]) == ["2026-12-01", "2026-12-02"]
    assert df["PriceUSD"].dtype.kind == "f" and df["PriceUSD"].iloc[0] == 70000.5


def test_incremental_overrides_overlap_and_keeps_history():
    cached = pd.DataFrame(
        {
            "time": ["2026-11-01", "2026-11-20", "2026-11-30"],
            "PriceUSD": [1.0, 2.0, 3.0],
            "CapMVRVCur": [1.0, 1.0, 1.0],
        }
    )
    seen = {}

    def fake_get(url, params=None, timeout=None):
        if "catalog" in url:
            return _resp(CATALOG)
        seen["start"] = params["start_time"]
        return _resp(
            _ts(
                [
                    {"asset": "btc", "time": "2026-11-30T00:00:00Z", "PriceUSD": "30", "CapMVRVCur": "9"},
                    {"asset": "btc", "time": "2026-12-01T00:00:00Z", "PriceUSD": "40", "CapMVRVCur": "9"},
                ]
            )
        )

    with patch.object(cm.requests, "get", side_effect=fake_get):
        df = cm.fetch_asset_daily("btc", ["PriceUSD", "CapMVRVCur"], cached)
    assert seen["start"] == "2026-11-23"  # son tarih - 7 gün
    assert list(df["time"]) == ["2026-11-01", "2026-11-20", "2026-11-30", "2026-12-01"]
    assert df.loc[df["time"] == "2026-11-30", "PriceUSD"].iloc[0] == 30  # yeni değer kazanır
    assert df.loc[df["time"] == "2026-11-01", "PriceUSD"].iloc[0] == 1.0  # eski geçmiş korunur


def test_http_error_returns_none_without_raising():
    with patch.object(cm.requests, "get", return_value=_resp({}, status=500)):
        assert cm.fetch_asset_daily("btc", ["PriceUSD"]) is None


def test_429_is_retried():
    seq = [_resp({}, 429), _resp(CATALOG)]
    with patch.object(cm.requests, "get", side_effect=seq), patch.object(cm.time, "sleep") as sl:
        assert cm.list_daily_metrics("btc") == {"PriceUSD", "CapMVRVCur"}
    sl.assert_called_once()


# ── onchain_data entegrasyonu ────────────────────────────────────────────────


def test_stale_csv_never_overwrites_cache_when_api_down(tmp_path):
    from services import onchain_data as od

    cache = tmp_path / "btc.csv"
    pd.DataFrame({"time": ["2026-12-01"], "CapMVRVCur": [1.5]}).to_csv(cache, index=False)
    old = time.time() - 10 * 3600
    os.utime(cache, (old, old))  # TTL'i aşmış cache
    with (
        patch.object(od, "fetch_asset_daily", return_value=None),
        patch.object(od, "_fetch_remote", return_value="time,CapMVRVCur\n2020-01-01,9\n") as remote,
        patch.object(od, "_CACHE_DIR", tmp_path),
    ):
        r = od._fetch_one("u", cache, ["time", "CapMVRVCur"], True, api_asset="btc", api_metrics=["CapMVRVCur"])
    remote.assert_not_called()  # bayat CSV'ye hiç gidilmedi
    assert r.source_status == od.SOURCE_STATUS_FALLBACK
    assert pd.read_csv(cache)["CapMVRVCur"].iloc[0] == 1.5


def test_api_success_is_live_and_saved(tmp_path):
    from services import onchain_data as od

    cache = tmp_path / "btc.csv"
    df = pd.DataFrame({"time": ["2026-12-02"], "CapMVRVCur": [1.7]})
    with patch.object(od, "fetch_asset_daily", return_value=df), patch.object(od, "_CACHE_DIR", tmp_path):
        r = od._fetch_one("u", cache, ["time", "CapMVRVCur"], False, api_asset="btc", api_metrics=["CapMVRVCur"])
    assert r.source_status == od.SOURCE_STATUS_LIVE and r.latest_date == "2026-12-02"
    assert cache.exists()


def test_fresh_file_but_stale_data_still_calls_api(tmp_path):
    """Eski kodun indirdiği bayat CSV: dosya zamanı yeni, içerik aylık eski."""
    from services import onchain_data as od

    cache = tmp_path / "btc.csv"
    pd.DataFrame({"time": ["2026-05-24"], "CapMVRVCur": [1.4]}).to_csv(cache, index=False)  # mtime = şimdi
    new = pd.DataFrame({"time": ["2026-12-03"], "CapMVRVCur": [1.1]})
    with patch.object(od, "fetch_asset_daily", return_value=new) as api, patch.object(od, "_CACHE_DIR", tmp_path):
        r = od._fetch_one("u", cache, ["time", "CapMVRVCur"], False, api_asset="btc", api_metrics=["CapMVRVCur"])
    api.assert_called_once()
    assert r.source_status == od.SOURCE_STATUS_LIVE and r.latest_date == "2026-12-03"


def test_fresh_cache_skips_api(tmp_path):
    from services import onchain_data as od

    cache = tmp_path / "btc.csv"
    recent = (pd.Timestamp.now(tz="UTC").tz_localize(None) - pd.Timedelta(days=1)).strftime("%Y-%m-%d")
    pd.DataFrame({"time": [recent], "CapMVRVCur": [1.5]}).to_csv(cache, index=False)
    with patch.object(od, "fetch_asset_daily") as api, patch.object(od, "_CACHE_DIR", tmp_path):
        r = od._fetch_one("u", cache, ["time", "CapMVRVCur"], False, api_asset="btc", api_metrics=["CapMVRVCur"])
    api.assert_not_called()
    assert r.source_status == od.SOURCE_STATUS_CACHED
