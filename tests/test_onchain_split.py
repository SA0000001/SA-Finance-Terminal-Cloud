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
    assert [S.band_label(v, S.VALUATION_LABELS) for v in (0, 19.9, 20, 50, 80, 100)] == [
        "Çok ucuz", "Çok ucuz", "Ucuz", "Normal", "Çok pahalı", "Çok pahalı",
    ]  # fmt: skip
    assert S.band_label(None, S.FLOW_LABELS) is None
