"""Yedek kaynak kuralı, haber RSS ayrıştırma ve grafik tooltip kontrastı."""

from domain.analytics import _collect_validation_warnings, _failed_sources
from domain.source_fallbacks import split_failures
from services import http_utils
from services.health import build_health_summary
from services.market_data import parse_rss_items

OK = {"ok": True, "latency_ms": 100}
FAIL = {"ok": False, "error": "HTTP 429"}


def _state():
    return {
        "TradingView Market Cap": FAIL,
        "CoinGecko Global (mcap)": OK,
        "CoinGecko Global (usdt)": OK,
        "TradingView USDT.D": FAIL,
        "CoinDesk News": FAIL,
        "CryptoCompare News": FAIL,
        "FRED Net Liquidity": FAIL,
        "Binance Funding": OK,
    }


def test_failed_primary_with_working_backup_is_not_a_failure():
    failed, covered = split_failures(_state())
    assert covered == {
        "TradingView Market Cap": "CoinGecko Global (mcap)",
        "TradingView USDT.D": "CoinGecko Global (usdt)",
    }
    assert failed == ["CoinDesk News", "CryptoCompare News", "FRED Net Liquidity"]


def test_health_summary_marks_backup_rows_and_counts_consistently():
    summary = build_health_summary(_state())
    statuses = {row["Kaynak"]: row["Durum"] for row in summary["rows"]}
    assert statuses["TradingView Market Cap"] == "YEDEK"
    assert statuses["FRED Net Liquidity"] == "FAIL"
    assert set(summary["fallback_sources"]) == {"TradingView Market Cap", "TradingView USDT.D"}
    # Sağlık barı, uyarı bandı ve telemetri aynı arıza listesini görür.
    assert summary["failed_sources"] == _failed_sources({"_health": _state()})


def test_backup_of_other_path_does_not_cover():
    """Faz 3 (K7): USDT.D yolunun CoinGecko başarısı Market Cap hatasını örtmez."""
    state = {"TradingView Market Cap": FAIL, "CoinGecko Global (usdt)": OK}
    failed, covered = split_failures(state)
    assert failed == ["TradingView Market Cap"]
    assert covered == {}


def test_news_failure_is_covered_when_any_news_source_works():
    state = {"CoinDesk News": FAIL, "CryptoCompare News": FAIL, "Cointelegraph News": OK}
    failed, covered = split_failures(state)
    assert failed == []
    assert covered["CoinDesk News"] == "Cointelegraph News"


def test_validation_warning_is_turkish_and_lists_only_uncovered():
    warnings = _collect_validation_warnings({"_health": _state()}, {})
    joined = " ".join(warnings)
    assert "Data health failures" not in joined
    assert "FRED Net Liquidity" in joined
    assert "TradingView Market Cap" not in joined


def test_parse_rss_items_handles_cdata_and_plain_titles():
    payload = (
        "<rss><channel><title>Feed</title>"
        "<item><title><![CDATA[BTC &amp; ETH rally]]></title><link>https://a.example/1</link>"
        "<pubDate>Sun, 06 Dec 2026 10:00:00 GMT</pubDate></item>"
        "<item><title>Plain title</title><link>https://a.example/2</link></item>"
        "</channel></rss>"
    )
    items = parse_rss_items(payload, "Test")
    assert [i["title"] for i in items] == ["BTC & ETH rally", "Plain title"]
    assert items[0]["url"] == "https://a.example/1" and items[0]["time"] == "Sun, 06 Dec 2026"
    assert parse_rss_items("<html>blocked</html>", "Test") == []


def test_jina_key_is_added_only_for_jina(monkeypatch):
    monkeypatch.setenv("JINA_API_KEY", "k")
    assert http_utils._with_provider_auth("https://r.jina.ai/http://x", {})["Authorization"] == "Bearer k"
    assert http_utils._with_provider_auth("https://api.coingecko.com/x", {"A": "1"}) == {"A": "1"}
    monkeypatch.delenv("JINA_API_KEY")
    assert http_utils._with_provider_auth("https://r.jina.ai/http://x", None) is None


def test_chart_tooltip_is_dark_with_light_text():
    from ui.onchain_tab import _HOVERLABEL, _plotly_layout

    layout = _plotly_layout("t", 200)
    assert layout["hovermode"] == "x unified"
    assert layout["hoverlabel"] is _HOVERLABEL
    assert _HOVERLABEL["bgcolor"].startswith("rgba(8,20,34")
    assert _HOVERLABEL["font"]["color"] == "#eef3fa"
