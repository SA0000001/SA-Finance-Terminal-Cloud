"""Faz 3 — sahte değer yasağı ve dürüst kaynak sağlığı (KN-3, P1, P4, P5).

Kural: tanınmayan ya da eksik yanıt = istisna = sağlık kaydında FAIL; değer yer tutucu kalır.
"""

import inspect
import re
import sys
import threading
import types

import pytest
from yfinance.exceptions import YFRateLimitError

from domain.analytics import _failed_sources
from domain.source_fallbacks import split_failures
from services import market_data as md
from services.health import HealthRecorder
from services.http_utils import FetchError, FetchResponse

PH = md.PLACEHOLDER


def _router(routes: dict):
    """Kaynak adına göre sahte yanıt: değer dict/list ise FetchResponse, değilse FetchError."""

    def fake(source, url, **kwargs):
        if source in routes and routes[source] is not None:
            return FetchResponse(payload=routes[source], latency_ms=1.0)
        raise FetchError(source, f"{source} down", 1.0)

    return fake


def _run_turev(monkeypatch, routes):
    monkeypatch.setattr(md, "safe_fetch_json", _router(routes))
    return md.turev_cek()


# --- OKX Long/Short (K-4) ---------------------------------------------------------


def test_okx_ls_unknown_schema_is_missing(monkeypatch):
    data = _run_turev(monkeypatch, {"OKX Long/Short": {"data": [{"ts": "1", "longShortAcctRatio": "2.4"}]}})
    assert data["LS_Ratio"] == PH
    assert data["LS_Signal"] == PH
    assert data["_health"]["OKX Long/Short"]["ok"] is False

    # Gate.io yedeği aynı tanımla (hesap oranı) gelirse onun değeri kullanılır.
    data = _run_turev(
        monkeypatch,
        {
            "OKX Long/Short": {"data": [{"ts": "1", "longShortAcctRatio": "2.4"}]},
            "Gate.io Long/Short": [{"lsr_account": "1.5"}],
        },
    )
    assert data["LS_Ratio"] == "1.500"
    assert data["LS_SOURCE"] == "Gate.io account ratio"
    assert data["_health"]["OKX Long/Short"]["ok"] is False


@pytest.mark.parametrize(
    "payload",
    [
        {"data": [{"longRatio": "0.6", "shortRatio": "0"}]},
        {"data": [{"longRatio": "0.6", "shortRatio": "-0.1"}]},
        {"data": [["1700000000000", "0"]]},
        {"data": [["1700000000000"]]},
        {"data": ["garip"]},
    ],
)
def test_okx_ls_zero_short_is_missing(monkeypatch, payload):
    data = _run_turev(monkeypatch, {"OKX Long/Short": payload})
    assert data["LS_Ratio"] == PH
    assert data["Long_Pct"] == PH
    assert data["_health"]["OKX Long/Short"]["ok"] is False


def test_okx_ls_exactly_one_is_balanced(monkeypatch):
    data = _run_turev(monkeypatch, {"OKX Long/Short": {"data": [["1700000000000", "1.0"]]}})
    assert data["LS_Ratio"] == "1.000"
    assert data["LS_Signal"] == "Dengeli"
    data = _run_turev(monkeypatch, {"OKX Long/Short": {"data": [{"longRatio": "0.4", "shortRatio": "0.6"}]}})
    assert data["LS_Signal"] == "Short ağırlıklı"
    assert data["_health"]["OKX Long/Short"]["ok"] is True


# --- Sağlık adı çakışması (Y-5, K7) -------------------------------------------------


def test_mcap_fallback_not_yedek_when_mcap_path_failed(monkeypatch):
    global_payload = {
        "data": {
            "total_market_cap": {"usd": 3.0e12},
            "market_cap_percentage": {"btc": 55.0, "eth": 12.0, "usdt": 5.1},
        }
    }
    # Market cap yolu: TradingView düşük, CoinGecko global geldi ama top10 düştü → yol başarısız.
    mcap_routes = {name: global_payload for name in ("CoinGecko Global", "CoinGecko Global (mcap)")}
    monkeypatch.setattr(md, "safe_fetch_text", _router({}))
    monkeypatch.setattr(md, "safe_fetch_json", _router(mcap_routes))
    mcap = md.fetch_live_market_cap_segments()
    assert mcap["TOTAL_CAP"] == PH

    # USDT.D yolu: TradingView düşük, CoinGecko global başarılı.
    usdt_routes = {name: global_payload for name in ("CoinGecko Global", "CoinGecko Global (usdt)")}
    monkeypatch.setattr(md, "safe_fetch_json", _router(usdt_routes))
    usdt = md.fetch_live_usdt_d()
    assert usdt["USDT_D"] == "%5.10"

    # load_terminal_data birleştirme sırası: base (usdt) → market_cap.
    health = md._merge_health_maps(usdt["_health"], mcap["_health"])
    failed, covered = split_failures(health)
    assert "TradingView Market Cap" in failed
    assert "TradingView Market Cap" not in covered
    assert covered.get("TradingView USDT.D", "").startswith("CoinGecko Global")


def test_health_names_unique_per_path():
    source = inspect.getsource(md.fetch_live_usdt_d) + inspect.getsource(md.fetch_live_market_cap_segments)
    assert '"CoinGecko Global"' not in source
    assert "CoinGecko Global (usdt)" in inspect.getsource(md.fetch_live_usdt_d)
    assert "CoinGecko Global (mcap)" in inspect.getsource(md.fetch_live_market_cap_segments)


def test_mcap_fallback_rejects_missing_dominance(monkeypatch):
    payload = {"data": {"total_market_cap": {"usd": 3.0e12}, "market_cap_percentage": {}}}
    top10 = [{"market_cap": 1.0e12}] * 10
    monkeypatch.setattr(md, "safe_fetch_text", _router({}))
    monkeypatch.setattr(md, "safe_fetch_json", _router({"CoinGecko Global (mcap)": payload, "CoinGecko Top10": top10}))
    result = md.fetch_live_market_cap_segments()
    assert result.get("TOTAL2_CAP", PH) == PH  # btc yüzdesi yokken 0 varsayılıp TOTAL2 = TOTAL yazılmaz
    assert result["_health"].get("CoinGecko Global (mcap)", {}).get("ok") is not True


# --- yfinance rate limit ve paralel görev istisnaları (Y-6) -------------------------


def test_yf_ratelimit_records_health_fail(monkeypatch):
    def limited(symbol, *, period):
        raise YFRateLimitError()

    monkeypatch.setattr(md, "_history_with_latency", limited)
    data, recorder = {}, HealthRecorder()
    md._load_yfinance_change_group(
        data, recorder, "yFinance Breadth Proxies", {"SPY": "SPY", "RSP": "RSP"}, period="5d", value_template="{value}"
    )
    entry = recorder.export()["yFinance Breadth Proxies"]
    assert entry["ok"] is False
    assert "YFRateLimitError" in entry["error"] or "Rate" in entry["error"]
    assert data["SPY"] == PH and data["SPY_C"] == PH
    assert "yFinance Breadth Proxies" in _failed_sources({"_health": recorder.export()})


def test_yf_etfs_ratelimit_records_health_fail(monkeypatch):
    monkeypatch.setattr(
        md, "_history_with_latency", lambda symbol, *, period: (_ for _ in ()).throw(YFRateLimitError())
    )
    data, recorder = {}, HealthRecorder()
    md._load_yfinance_etfs(data, recorder)
    assert recorder.export()["yFinance ETFs"]["ok"] is False
    assert data["IBIT_P"] == PH


def test_parallel_task_exception_becomes_health_failure():
    recorder = HealthRecorder()

    def boom():
        raise RuntimeError("beklenmeyen")

    results = md._run_parallel_tasks({"breadth": boom, "fine": lambda: None})
    md._record_task_failures(results, recorder, {"breadth": "yFinance Breadth Proxies"})
    entry = recorder.export()["yFinance Breadth Proxies"]
    assert entry["ok"] is False and "RuntimeError" in entry["error"]
    assert "fine" not in recorder.export()


def test_veri_motoru_task_exception_is_recorded(monkeypatch):
    def boom():
        raise RuntimeError("market çöktü")

    for name in (
        "_fetch_orderbook_snapshot",
        "_fetch_stablecoin_snapshot",
        "fetch_live_usdt_d",
        "_fetch_onchain_snapshot",
        "_fetch_sentiment_snapshot",
        "_fetch_economic_calendar_snapshot",
    ):
        monkeypatch.setattr(md, name, lambda: {"_health": {}})
    monkeypatch.setattr(md, "_fetch_macro_snapshot", lambda key="": {"_health": {}})
    monkeypatch.setattr(md, "_fetch_market_snapshot", boom)
    data = md.veri_motoru("")
    failing = [entry for entry in data["_health"].values() if not entry["ok"]]
    assert len(failing) == 1
    assert "market çöktü" in failing[0]["error"]
    assert failing[0]["source"] in _failed_sources(data)


# --- FRED "." (D-1) -----------------------------------------------------------------


def test_fred_dot_value_is_missing(monkeypatch):
    m2 = {"observations": [{"value": str(21000 - i * 10)} for i in range(13)]}

    def fake_fred(*, series_id, api_key, limit, source):
        if series_id == "FEDFUNDS":
            return FetchResponse(payload={"observations": [{"value": "."}]}, latency_ms=1.0)
        return FetchResponse(payload=m2, latency_ms=1.0)

    monkeypatch.setattr(md, "_load_fred_series", fake_fred)
    data = md._fetch_macro_snapshot("key")
    assert data["FED"] == PH
    assert data["_health"]["FRED FEDFUNDS"]["ok"] is False
    assert data["_health"]["FRED M2"]["ok"] is True


# --- TradingView WebSocket (O-2, P-3, D3) -------------------------------------------


def test_tv_websocket_import_error_is_fail(monkeypatch):
    monkeypatch.setitem(sys.modules, "websocket", None)  # import → ImportError
    target, recorder = {}, HealthRecorder()
    md._load_tv_group(target, recorder, "TradingView FX", ["DXY", "EURUSD"], "{value:.4f}")
    entry = recorder.export()["TradingView FX"]
    assert entry["ok"] is False
    assert "websocket-client" in entry["error"]
    assert target["DXY"] == PH


def test_tv_websocket_closed_on_timeout(monkeypatch):
    closed = threading.Event()

    class FakeApp:
        def __init__(self, *args, **kwargs):
            pass

        def run_forever(self, **kwargs):
            closed.wait(5)  # series_completed hiç gelmez

        def close(self):
            closed.set()

    monkeypatch.setitem(sys.modules, "websocket", types.SimpleNamespace(WebSocketApp=FakeApp))
    monkeypatch.setattr(md, "TV_WS_TIMEOUT_SECONDS", 0.2)
    assert md._tv_fetch_daily_bars("TVC:DXY") == []
    assert closed.is_set()


def test_websocket_client_pinned():
    lines = md.__file__.rsplit("services", 1)[0] + "requirements.txt"
    pinned = [line.strip() for line in open(lines, encoding="utf-8")]
    assert any(re.fullmatch(r"websocket-client==\d+\.\d+\.\d+", line) for line in pinned)


# --- Sabit varsayılan yasağı (grep kriteri) -------------------------------------------

PARSERS = (
    "turev_cek",
    "fetch_live_usdt_d",
    "fetch_live_market_cap_segments",
    "_fetch_market_snapshot",
    "_fetch_stablecoin_snapshot",
    "_fetch_macro_snapshot",
)


@pytest.mark.parametrize("name", PARSERS)
def test_no_constant_fallback_values_in_parsers(name):
    source = inspect.getsource(getattr(md, name))
    assert not re.search(r"\belse\s+[01](?:\.0)?\b", source), name
    assert not re.search(r"\.get\([^()]*,\s*0(?:\.0)?\)", source), name
    assert not re.search(r"\bor\s+0\)", source), name


def test_stablecoin_missing_coin_is_not_zero(monkeypatch):
    payload = {
        "peggedAssets": [
            {"symbol": "USDT", "circulating": {"peggedUSD": 150e9}},
            {"symbol": "USDC", "circulating": {"peggedUSD": 60e9}},
        ]
    }
    monkeypatch.setattr(md, "safe_fetch_json", _router({"DeFiLlama Stablecoins": payload}))
    data = md._fetch_stablecoin_snapshot()
    assert data["USDT_MCap"] == "$150.0B"
    assert data["DAI_MCap"] == PH  # listede yok → $0.0B değil
