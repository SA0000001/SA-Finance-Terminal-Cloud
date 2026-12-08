"""Faz 7 UI (O-19, O-21, D-13, P-2, Faz 5 D-1): risk yönlü renk, işaret, kontrast, yer tutucu, birim."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from domain.formatting import PLACEHOLDER, delta_tone, hashrate_ehs
from ui import components

ROOT = Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


# ── Risk yönlü renk (O-19, P16/P17) ──────────────────────────────────────────


@pytest.mark.parametrize(
    ("delta", "key", "tone"),
    [
        ("+0.50%", "SP500_C", "pos"),
        ("-0.50%", "SP500_C", "neg"),
        ("+0.50%", "DXY_C", "neg"),  # dolar güçlenmesi risk iştahına karşı
        ("+7.0%", "VIX_C", "neg"),
        ("-3.0%", "VIX_C", "pos"),
        ("+1.0%", "US10Y_C", "neg"),
        ("0.00%", "SP500_C", "neu"),  # sıfır değişim renksiz (D-13)
        ("-0.00%", "DXY_C", "neu"),
        (PLACEHOLDER, "DXY_C", "neu"),
        ("+0.5%", None, "pos"),
    ],
)
def test_delta_tone_is_risk_directional(delta, key, tone):
    assert delta_tone(delta, key=key) == tone


def test_table_card_uses_risk_direction_and_has_legend():
    html = components.build_data_table_card_html(
        "Risk", [("DXY", "104", "+0.50%", "DXY"), ("S&P 500", "6000", "+0.50%", "SP500")], show_delta=True
    )
    rows = re.findall(r"dc-delta (dc-\w+)", html)
    assert rows == ["dc-neg", "dc-pos"]
    assert "risk yönlü" in html.lower()


def test_app_table_rows_carry_metric_key():
    """Tablo satırları renk yönü için metrik anahtarını taşır (kaynak denetimi; app.py bir Streamlit betiği)."""
    source = _read("app.py")
    assert 'data.get(f"{key}_C", "-"), key)' in source


def test_metric_card_has_no_double_sign():
    for delta in ("-0.00%", "+1.20%", "-1.20%", "0.00%"):
        html = components.metric_card_html("BTC", "$1", delta)
        assert "+-" not in html and "++" not in html and "+−" not in html, delta
    assert "mc-delta-neu" in components.metric_card_html("BTC", "$1", "0.00%")
    assert "mc-delta-neu" in components.metric_card_html("BTC", "$1", "-0.00%")


# ── Kontrast (D-13) ──────────────────────────────────────────────────────────


def _luminance(hex_color: str) -> float:
    hex_color = hex_color.lstrip("#")
    channels = [int(hex_color[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrast(a: str, b: str) -> float:
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def test_faint_text_meets_wcag_aa():
    theme = _read("ui/theme.py")
    faint = re.search(r"--text-faint:\s*(#[0-9a-fA-F]{6})", theme).group(1)
    for bg in ("--bg-base", "--bg-elevated"):
        background = re.search(rf"{bg}:\s*(#[0-9a-fA-F]{{6}})", theme).group(1)
        assert _contrast(faint, background) >= 4.5, (bg, faint)


@pytest.mark.parametrize(
    "rel", ["ui/theme.py", "app.py", "ui/onchain_tab.py", "ui/components.py", "ui/overview.py", "ui/layout.py"]
)
def test_no_tiny_labels_below_0_62rem(rel):
    assert not re.search(r"font-size:\s*0\.(5\d|6|60|61)rem", _read(rel)), rel


# ── Dar ekran grid'leri (D-13) ───────────────────────────────────────────────


def test_risk_panel_has_no_fixed_width_grids():
    source = _read("app.py")
    assert "grid-template-columns:220px 1fr 220px" not in source
    assert "grid-template-columns:repeat(5,minmax(0,1fr))" not in source
    assert "grid-template-columns:repeat(4,minmax(0,1fr))" not in source


# ── On-Chain (O-21, Faz 5 D-1, P-2) ──────────────────────────────────────────


def test_onchain_has_no_na_placeholder():
    source = _read("ui/onchain_tab.py")
    assert '"N/A"' not in source and "'N/A'" not in source


def test_onchain_formatters_use_placeholder():
    from ui import onchain_tab

    for fmt in (onchain_tab._fmt_usd, onchain_tab._fmt_btc, onchain_tab._fmt_ratio, onchain_tab._fmt_num):
        assert fmt(None) == PLACEHOLDER
        assert fmt(float("nan")) == PLACEHOLDER


def test_onchain_refresh_clears_cache():
    source = _read("ui/onchain_tab.py")
    assert "_load_and_compute.clear()" in source


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (6.5e8, 650.0),  # Coin Metrics HashRate: TH/s
        (6.5e20, 650.0),  # H/s gelirse de aynı EH/s
        (650.0, 650.0),  # zaten EH/s
        (None, None),
        (float("nan"), None),
        (-5.0, None),
    ],
)
def test_hashrate_unit_normalised_to_ehs(raw, expected):
    result = hashrate_ehs(raw)
    assert result == (pytest.approx(expected) if expected is not None else None)


def test_atlas_and_onchain_use_hashrate_helper():
    assert "v/1e18" not in _read("app.py")
    assert "hashrate_ehs" in _read("app.py")
    assert "hashrate_ehs" in _read("ui/onchain_tab.py")
