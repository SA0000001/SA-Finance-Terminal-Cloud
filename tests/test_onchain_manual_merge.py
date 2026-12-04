import pandas as pd

from services.onchain_manual import auto_entry_from_computed, merge_auto_manual


def test_auto_entry_takes_last_valid_per_metric():
    df = pd.DataFrame({
        "time": ["2026-12-01", "2026-12-02", "2026-12-03"],
        "PriceUSD": [1, 2, 3.0], "CapMVRVCur": [1, 1.1, None], "NUPL_Est": [0.1, 0.2, None],
        "ExchangeNetFlow": [5, None, None],
    })
    vals, dates = auto_entry_from_computed(df)
    assert vals["btc_price"] == 3.0 and dates["btc_price"] == "2026-12-03"
    assert vals["mvrv"] == 1.1 and dates["mvrv"] == "2026-12-02"
    assert vals["exchange_netflow"] == 5 and dates["exchange_netflow"] == "2026-12-01"
    assert "mvrv_z_score" not in vals            # kolon yok → atlanır
    assert "exchange_reserve" not in vals        # bilerek otomatik değil


def test_auto_entry_empty_is_safe():
    assert auto_entry_from_computed(None) == ({}, {})
    assert auto_entry_from_computed(pd.DataFrame()) == ({}, {})


def test_manual_wins_auto_fills_gaps():
    manual = {"mvrv": 1.05, "nupl": None, "sopr": 0.99, "exchange_reserve": 2.72}
    merged, src = merge_auto_manual(manual, {"mvrv": 1.5, "nupl": 0.33, "btc_price": 64000.0}, {"mvrv": "2026-12-03"})
    assert merged["mvrv"] == 1.05 and src["mvrv"] == "manuel"      # manuel kazanır
    assert merged["nupl"] == 0.33 and src["nupl"] == "api"         # boşluk dolar
    assert merged["btc_price"] == 64000.0 and src["btc_price"] == "api"
    assert src["sopr"] == "manuel" and merged["exchange_reserve"] == 2.72
    assert merged["_auto_dates"] == {"mvrv": "2026-12-03"}


def test_merge_without_manual_entry():
    merged, src = merge_auto_manual(None, {"mvrv": 1.5})
    assert merged["mvrv"] == 1.5 and src == {"mvrv": "api"}
