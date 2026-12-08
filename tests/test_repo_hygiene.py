"""Faz 7 (G9, K13, O-24): bağımlılık kilidi, CI kapsamı, ölü kod, eşiklerin tek yerden gelmesi."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


# ── Bağımlılıklar (P14) ──────────────────────────────────────────────────────


def test_requirements_in_exists_and_lists_direct_deps():
    direct = _read("requirements.in")
    for name in ("streamlit", "requests", "yfinance", "openai", "pandas", "plotly", "websocket-client"):
        assert re.search(rf"^{re.escape(name)}\b", direct, re.MULTILINE | re.IGNORECASE), name


def test_requirements_txt_is_fully_pinned():
    lines = [
        line.split("#", 1)[0].strip()
        for line in _read("requirements.txt").splitlines()
        if line.split("#", 1)[0].strip()
    ]
    assert len(lines) >= 10
    bad = [line for line in lines if not re.fullmatch(r"[A-Za-z0-9_.\-\[\],]+==[A-Za-z0-9_.+\-]+", line)]
    assert bad == []
    names = {line.split("==")[0].lower() for line in lines}
    assert {"websocket-client", "streamlit", "requests", "yfinance", "numpy"} <= names


def test_websocket_client_importable():
    import websocket  # noqa: F401


# ── Repo temizliği ───────────────────────────────────────────────────────────


@pytest.mark.skipif(shutil.which("git") is None, reason="git yok")
def test_no_tracked_pytest_cache_files():
    result = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        pytest.skip("git deposu değil")
    assert [line for line in result.stdout.splitlines() if "pytest-cache-files" in line] == []


def test_gitignore_matches_pytest_cache_files_and_dirs():
    patterns = [line.strip() for line in _read(".gitignore").splitlines()]
    assert "pytest-cache-files-*" in patterns


def test_ci_lints_whole_repo():
    ci = _read(".github/workflows/ci.yml")
    assert "ruff check ." in ci
    assert "black --check ." in ci
    assert "ruff check domain services tests" not in ci


# ── Ölü kod (O-24) ───────────────────────────────────────────────────────────


def test_dead_code_removed():
    assert "_legacy_veri_motoru" not in _read("services/market_data.py")
    assert "build_execution_bridge" not in _read("app.py")


# ── Eşikler tek yerden (yalnızca yer değişikliği, D4) ────────────────────────


def test_ls_and_band_thresholds_live_in_thresholds_module():
    from domain import thresholds as th

    assert th.LS_BALANCE == {"center": 1.0, "caution": 0.10, "danger": 0.55}
    assert th.TAKER_BALANCE == {"center": 1.0, "caution": 0.05, "danger": 0.30}
    assert th.FRAGILITY_LS == {
        "crowded_with_extreme_funding_above": 1.15,
        "imbalance_above": 1.18,
        "imbalance_below": 0.84,
        "momentum_crowded_above": 1.22,
    }
    assert th.FRAGILITY_TAKER == {"imbalance_above": 1.12, "imbalance_below": 0.88, "momentum_crowded_above": 1.10}
    source = _read("domain/analytics.py")
    for literal in ("ls_ratio > 1.15", "ls_ratio > 1.18", "ls_ratio < 0.84", "ls_ratio > 1.22", "1.0, 0.10, 0.55"):
        assert literal not in source, literal


def test_default_funding_alert_is_caution_threshold():
    from domain.thresholds import FUNDING_CAUTION_ABOVE
    from services.preferences import DEFAULT_PREFERENCES

    assert DEFAULT_PREFERENCES["thresholds"]["funding_above"] == FUNDING_CAUTION_ABOVE


# ── Sayı ayrıştırma tek fonksiyondan (parse_number) ──────────────────────────


@pytest.mark.parametrize("rel", ["app.py", "ui/components.py", "services/market_data.py", "services/ai_service.py"])
def test_no_adhoc_number_parsing(rel):
    source = _read(rel)
    assert not re.search(r"float\(.*\.replace\(", source), rel
    assert '.replace("$", "")' not in source and '.replace("%", "")' not in source, rel


def test_oi_notional_uses_parse_number(monkeypatch):
    import services.market_data as md

    monkeypatch.setattr(md, "veri_motoru", lambda fred_api_key="": {"OI": "1,234.5 BTC", "BTC_P": "$100,000"})
    monkeypatch.setattr(md, "turev_cek", lambda: {})
    monkeypatch.setattr(md, "fetch_live_market_cap_segments", lambda: {})
    assert md.load_terminal_data()["OI_NOTIONAL"] == "$0.12B"
