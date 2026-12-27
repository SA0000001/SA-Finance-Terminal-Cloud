"""On-chain iki okuma denemesi: canlı skordan bağımsız, geleceğe bakmayan, eksik veride susan hesap."""

import numpy as np
import pandas as pd
import pytest

from domain import onchain_split as S


def frame(days: int = 1200, seed: int = 3) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    price = 100 * np.exp(np.cumsum(rng.normal(0, 0.02, days)))
    stable = 1e9 * np.exp(np.cumsum(rng.normal(0.0005, 0.002, days)))
    netflow = rng.normal(0, 100, days)
    return pd.DataFrame(
        {
            "time": pd.date_range("2020-01-01", periods=days),
            "CapMVRVCur": price / 100,
            "MayerMultiple": price / 100,
            "PuellMultiple": price / 100,
            "CapMrktCurUSD": price * 1e6,
            "StablecoinSupplyRatio": price * 1e6 / stable,
            "NetworkActivityComposite": rng.normal(0, 1, days),
            "HashrateTrendProxy": 1 + rng.normal(0, 0.02, days),
            "ExchangeNetFlow": netflow,
            "SplyExNtv": 2e6 + np.cumsum(netflow),
            "SplyCur": 2e7,
        }
    )


def test_ranges_and_input_untouched():
    df = frame()
    before = df.copy(deep=True)
    out = S.build_onchain_split(df)
    pd.testing.assert_frame_equal(df, before)
    for name in ("valuation", "flow", *S.VALUATION_COLUMNS, *S.FLOW_COLUMNS):
        assert out[name].dropna().between(0, 100).all()
    assert out[["valuation", "flow"]].iloc[-1].notna().all()


def test_no_lookahead():
    df = frame()
    full, cut = S.build_onchain_split(df), S.build_onchain_split(df.iloc[:900])
    pd.testing.assert_frame_equal(full.iloc[:900], cut, check_freq=False)


def test_valuation_extremes():
    df = frame()
    cols = ["CapMVRVCur", "MayerMultiple", "PuellMultiple"]
    for value, expected in ((1e-6, 0.0), (1e6, 100.0)):
        changed = df.copy()
        changed.loc[changed.index[-7:], cols] = value
        got = S.build_onchain_split(changed).iloc[-1]
        assert got["valuation_mayer"] == pytest.approx(expected, abs=1)
        assert got["valuation"] == pytest.approx(expected, abs=1)


def test_price_crash_alone_does_not_raise_stablecoin_component():
    """Canlı skordaki hata: fiyat düşünce SSR düşer ve 'stablecoin likiditesi artıyor' puanı gelir."""
    df = frame()
    crashed = df.copy()
    crashed.loc[crashed.index[-20:], ["CapMrktCurUSD", "StablecoinSupplyRatio"]] *= 0.6
    a, b = S.build_onchain_split(df).iloc[-1], S.build_onchain_split(crashed).iloc[-1]
    assert b["flow_stablecoin"] == pytest.approx(a["flow_stablecoin"])


def test_flow_sign_and_neutral():
    change = pd.Series(np.tile([1.0, -1.0], 300))
    change.iloc[-1] = 0.0
    assert S.signed_score(change).iloc[-1] == 50
    df = frame()
    df["StablecoinSupplyRatio"] = df["CapMrktCurUSD"] / np.linspace(2e9, 1e9, len(df))
    assert (S.build_onchain_split(df)["flow_stablecoin"].dropna() < 50).all()


@pytest.mark.parametrize(
    "column, reading",
    [
        ("CapMVRVCur", "valuation"),
        ("MayerMultiple", "valuation"),
        ("PuellMultiple", "valuation"),
        ("StablecoinSupplyRatio", "flow"),
        ("NetworkActivityComposite", "flow"),
        ("HashrateTrendProxy", "flow"),
    ],
)
def test_missing_input_gives_no_reading(column, reading):
    df = frame()
    df.loc[df.index[-1], column] = np.nan
    assert pd.isna(S.build_onchain_split(df)[reading].iloc[-1])
    assert pd.isna(S.build_onchain_split(df.drop(columns=column))[reading].iloc[-1])


def test_exchange_data_is_reported_not_scored():
    df = frame()
    broken = df.copy()
    broken.loc[broken.index[-5:], "SplyExNtv"] += 300_000
    a, b = S.build_onchain_split(df), S.build_onchain_split(broken)
    assert a["exchange_consistent"].iloc[-1] == 1.0
    assert b["exchange_consistent"].iloc[-1] == 0.0
    pd.testing.assert_frame_equal(a[["valuation", "flow"]], b[["valuation", "flow"]])


def test_calendar_gap_counts_days_not_rows():
    df = frame()
    gap = df.drop(index=df.index[-20:-10])
    out = S.build_onchain_split(gap)
    assert out["stablecoin_change_pct"].iloc[-1] == pytest.approx(
        S.build_onchain_split(df)["stablecoin_change_pct"].iloc[-1]
    )


def test_labels():
    assert [S.band_label(v, S.VALUATION_LABELS) for v in (0, 19.4, 20, 50, 80, 100)] == [
        "Çok ucuz", "Çok ucuz", "Ucuz", "Normal", "Çok pahalı", "Çok pahalı",
    ]  # fmt: skip
    assert S.band_label(None, S.FLOW_LABELS) is None


def test_label_matches_the_number_on_screen():
    assert S.band_label(19.6, S.VALUATION_LABELS) == "Ucuz"  # ekranda 20 yazar
    assert S.band_label(19.4, S.VALUATION_LABELS) == "Çok ucuz"


def test_summary_reads_the_as_of_day_and_never_guesses():
    df = frame()
    split = S.build_onchain_split(df)
    day = split.index[-3]
    got = S.split_summary(split, day.strftime("%Y-%m-%d"))
    assert got["valuation"] == split.loc[day, "valuation"] and got["flow"] == split.loc[day, "flow"]
    assert got["exchange_consistent"] is True
    for empty in (
        S.split_summary(None, "2026-12-26"),
        S.split_summary(split, None),
        S.split_summary(split, "2030-01-01"),
    ):
        assert empty["valuation"] is None and empty["flow_label"] is None and empty["exchange_consistent"] is None
        assert set(empty["components"].values()) == {None}


def test_tab_attaches_split_without_touching_old_score(monkeypatch):
    import ui.onchain_tab as tab
    from domain.onchain_analytics import OnchainAnalytics

    df = frame()
    old = OnchainAnalytics({}, {}, 81, "ON-CHAIN SUPPORTIVE", [], [], [], [], [], 100.0, "2023-04-14")
    oc, out = tab._attach_split(old, df)
    assert (oc.score, oc.regime, oc.coverage_pct) == (81, "ON-CHAIN SUPPORTIVE", 100.0)
    assert oc.split["valuation"] == pytest.approx(out["OnchainValuation"].iloc[-1])
    assert "OnchainValuation" not in df.columns

    monkeypatch.setattr(tab, "build_onchain_split", lambda *_args: 1 / 0)
    broken, same = tab._attach_split(old, df)
    assert broken.score == 81 and broken.split["valuation"] is None and same is df
    assert all("—" in html for html in tab.split_cards_html(broken.split))


@pytest.mark.parametrize("missing", ["usdt", "usdc"])
def test_single_stablecoin_gives_no_flow_reading(monkeypatch, missing):
    """USDT ya da USDC gelmezse eski skor tek seriye düşer; toplam miktar okuması üretilmez."""
    from types import SimpleNamespace

    import domain.onchain_analytics as analytics
    import ui.onchain_tab as tab

    df = frame()
    btc = df.drop(columns=["StablecoinSupplyRatio"])
    coin = pd.DataFrame({"time": df["time"], "CapMrktCurUSD": df["CapMrktCurUSD"] / df["StablecoinSupplyRatio"]})
    monkeypatch.setattr(analytics, "_compute_metrics", _with_ssr(df))

    def load(**frames):
        full = {"btc": btc, "usdt": coin, "usdc": coin, **frames}
        monkeypatch.setattr(
            tab, "load_all_onchain", lambda force_refresh: {k: SimpleNamespace(df=v) for k, v in full.items()}
        )
        return tab._load_and_compute.__wrapped__()[0].split

    assert load()["flow"] is not None
    for bad in (pd.DataFrame(), coin.drop(columns=["CapMrktCurUSD"])):
        split = load(**{missing: bad})
        assert split["flow"] is None and split["components"]["flow_stablecoin"] is None
        assert split["stablecoin_change_pct"] is None
        assert split["valuation"] is not None


def _with_ssr(df):
    return lambda *_args, **_kwargs: df.copy()
