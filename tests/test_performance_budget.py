"""Faz 7 (O-22, O-23, P13): ağ süre bütçesi, 429 davranışı, paylaşılan oturum ve önbellekler.

Hızlandırılmış saat: her mock ağ çağrısı kendi zaman aşımının ``SCALE`` katı kadar gerçekten bekler.
Ölçülen duvar saati ``SCALE``'e bölünerek gerçek dünyadaki en kötü süre bulunur.
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest
import requests

import services.market_data as md
from services import http_utils
from services import reports as reports_module

SCALE = 0.02  # 1 sn simülasyon = 20 ms gerçek
_REAL_SLEEP = time.sleep


@pytest.fixture(autouse=True)
def _reset_http_state():
    http_utils.reset_host_cooldowns()
    yield
    http_utils.reset_host_cooldowns()


def _all_upstreams_time_out(monkeypatch):
    def _request(self, method, url, *args, timeout=None, **kwargs):
        wait = timeout if isinstance(timeout, (int, float)) else (timeout or (30,))[0]
        _REAL_SLEEP(float(wait or 30) * SCALE)
        raise requests.Timeout(f"mock timeout: {url}")

    monkeypatch.setattr(requests.Session, "request", _request)
    monkeypatch.setattr(http_utils, "_sleep", lambda seconds: _REAL_SLEEP(seconds * SCALE))
    # Süre bütçesi de aynı hızlandırılmış saatle ölçülür.
    monkeypatch.setattr(http_utils, "_monotonic", lambda: time.monotonic() / SCALE)

    class _SlowTicker:
        def __init__(self, symbol):
            self.symbol = symbol

        def history(self, *args, **kwargs):
            _REAL_SLEEP(md.YF_TIMEOUT_SECONDS * SCALE)
            raise requests.Timeout(f"mock yfinance timeout: {self.symbol}")

    def _slow_download(*args, **kwargs):
        _REAL_SLEEP(md.YF_TIMEOUT_SECONDS * SCALE)
        raise requests.Timeout("mock yfinance download timeout")

    monkeypatch.setattr(md.yf, "Ticker", _SlowTicker)
    monkeypatch.setattr(md.yf, "download", _slow_download)

    def _slow_ws(symbol, n_bars=3):
        _REAL_SLEEP((md.TV_WS_TIMEOUT_SECONDS + 2) * SCALE)
        return []

    monkeypatch.setattr(md, "_tv_fetch_daily_bars", _slow_ws)


def test_cold_cache_worst_case_under_60s(monkeypatch):
    _all_upstreams_time_out(monkeypatch)
    started = time.perf_counter()
    data = md.load_terminal_data()
    simulated = (time.perf_counter() - started) / SCALE
    assert simulated <= 60, f"en kötü durum ≈ {simulated:.0f} sn"
    # Tüm kaynaklar düşünce değerler eksik (P1) ve sağlık FAIL olur (P4).
    assert data["BTC_P"] == md.PLACEHOLDER
    assert any(entry.get("ok") is False for entry in data["_health"].values())


def test_parallel_tasks_deadline_cuts_hanging_task():
    started = time.perf_counter()
    results = md._run_parallel_tasks(
        {"fast": lambda: 1, "hang": lambda: _REAL_SLEEP(3) or 2},
        deadline=time.monotonic() + 0.3,
    )
    elapsed = time.perf_counter() - started
    assert results["fast"] == 1
    assert isinstance(results["hang"], TimeoutError)
    assert elapsed < 1.5


def test_load_terminal_data_respects_budget(monkeypatch):
    monkeypatch.setattr(md, "LOAD_BUDGET_SECONDS", 0.3)
    monkeypatch.setattr(md, "veri_motoru", lambda fred_api_key="": _REAL_SLEEP(3) or {})
    monkeypatch.setattr(md, "turev_cek", lambda: {"_health": {}})
    monkeypatch.setattr(md, "fetch_live_market_cap_segments", lambda: {"_health": {}})
    started = time.perf_counter()
    data = md.load_terminal_data()
    assert time.perf_counter() - started < 1.5
    assert any(entry.get("ok") is False for entry in data["_health"].values())


# ── 429: retry yok, Retry-After dikkate alınır (P13) ─────────────────────────


class _Response:
    def __init__(self, status: int, headers: dict | None = None, text: str = "{}"):
        self.status_code = status
        self.headers = headers or {}
        self.text = text

    def json(self):
        return {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}", response=self)


def test_429_is_not_retried_and_honours_retry_after(monkeypatch):
    calls = []
    sleeps = []

    def _request(self, method, url, *args, **kwargs):
        calls.append(url)
        return _Response(429, {"Retry-After": "120"})

    monkeypatch.setattr(requests.Session, "request", _request)
    monkeypatch.setattr(http_utils, "_sleep", sleeps.append)
    with pytest.raises(http_utils.FetchError) as excinfo:
        http_utils.safe_fetch_json("Kaynak", "https://api.example.com/a")
    assert len(calls) == 1 and sleeps == []
    assert "429" in str(excinfo.value)
    # Aynı host Retry-After süresince ağa çıkmadan FAIL olur.
    with pytest.raises(http_utils.FetchError) as second:
        http_utils.safe_fetch_text("Kaynak", "https://api.example.com/b")
    assert len(calls) == 1
    assert "Retry-After" in str(second.value)


def test_5xx_retry_stays_within_call_budget(monkeypatch):
    calls = []
    monkeypatch.setattr(requests.Session, "request", lambda self, m, u, *a, **k: calls.append(u) or _Response(503))
    monkeypatch.setattr(http_utils, "_sleep", lambda seconds: None)
    with pytest.raises(http_utils.FetchError):
        http_utils.safe_fetch_json("Kaynak", "https://api.example.com/x", timeout=5)
    assert 1 <= len(calls) <= 3


def test_shared_session_is_reused():
    assert http_utils.get_session() is http_utils.get_session()
    assert http_utils.get_session().trust_env is False


def test_farside_sources_fetched_in_parallel_with_short_timeout(monkeypatch):
    timeouts = []

    def _slow_fail(source, url, *, timeout=10, headers=None, accept=None):
        timeouts.append(timeout)
        _REAL_SLEEP(0.3)
        raise http_utils.FetchError(source, "down")

    monkeypatch.setattr(md, "safe_fetch_text", _slow_fail)
    started = time.perf_counter()
    data: dict = {}
    md._load_farside_flows(data, md.HealthRecorder())
    assert time.perf_counter() - started < 0.9  # 4 × 0.3 sn ardışık olsaydı 1.2 sn
    assert timeouts and max(timeouts) <= md.FARSIDE_TIMEOUT_SECONDS <= 10
    assert data["ETF_FLOW_SOURCE"] == md.PLACEHOLDER


def test_farside_prefers_first_source_in_order(monkeypatch):
    rows = {
        0: ("08 Dec 2026", ["10.0"] * len(md.ETF_FLOW_COLUMNS)),
        1: ("05 Dec 2026", ["99.0"] * len(md.ETF_FLOW_COLUMNS)),
    }
    order = [url for url, _ in md.FARSIDE_FLOW_SOURCES]

    def _fetch(source, url, *, timeout=10, headers=None, accept=None):
        idx = order.index(url)
        if idx not in rows:
            raise http_utils.FetchError(source, "down")
        if idx == 0:
            _REAL_SLEEP(0.1)  # ilk kaynak daha yavaş gelse bile öncelik onun
        return http_utils.FetchResponse(payload=idx, latency_ms=1.0)

    monkeypatch.setattr(md, "safe_fetch_text", _fetch)
    monkeypatch.setattr(md, "parse_latest_etf_flow_row", lambda payload: rows[payload])
    data: dict = {}
    md._load_farside_flows(data, md.HealthRecorder())
    assert data["ETF_FLOW_DATE"] == "08 Dec 2026"


def test_market_cap_segments_ttl_is_300s():
    source = Path(md.__file__).read_text(encoding="utf-8")
    head = source.split("def fetch_live_market_cap_segments", 1)[0].rstrip().splitlines()[-1]
    assert "ttl=MARKET_TTL" in head and md.MARKET_TTL == 300


def test_market_data_network_timeouts_are_short():
    assert md.TV_WS_TIMEOUT_SECONDS <= 10
    source = Path(md.__file__).read_text(encoding="utf-8")
    assert "timeout=20" not in source


# ── Arşiv okuması mtime ile önbellekte ───────────────────────────────────────


def test_archive_reads_cached_by_mtime(monkeypatch, tmp_path):
    archive = tmp_path / "archive"
    archive.mkdir()
    path = archive / "2026-12-07_2245.json"
    path.write_text('{"generated_at": "2026-12-07T22:45:00+03:00", "regime": {"score": "40"}}', encoding="utf-8")
    reports_module.clear_read_cache()
    reads = []
    original = Path.read_text

    def _counting_read(self, *args, **kwargs):
        if self.suffix == ".json":
            reads.append(self.name)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", _counting_read)
    reports_module.list_archive_reports(reports_dir=tmp_path)
    reports_module.list_archive_reports(reports_dir=tmp_path)
    assert reads == ["2026-12-07_2245.json"]
    path.write_text('{"generated_at": "2026-12-07T22:45:00+03:00", "regime": {"score": "41"}}', encoding="utf-8")
    import os

    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
    rows = reports_module.list_archive_reports(reports_dir=tmp_path)
    assert len(reads) == 2
    assert rows[0]["regime"]["score"] == "41"
