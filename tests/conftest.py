"""Ortak test ayarları.

Hermetiklik (AGENTS.md): hiçbir test gerçek ``reports/`` klasörüne yazmamalı. Rapor, telemetri ve
snapshot yolları her test için geçici klasöre yönlendirilir; ayrıca oturum sonunda gerçek
``reports/`` klasörünün değişmediği doğrulanır.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

REAL_REPORTS = Path(__file__).resolve().parent.parent / "reports"


def _fingerprint(root: Path) -> dict[str, str]:
    if not root.is_dir():
        return {}
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


@pytest.fixture(autouse=True)
def _isolate_report_paths(tmp_path_factory, monkeypatch):
    sandbox = tmp_path_factory.mktemp("reports_sandbox")
    monkeypatch.setenv("SA_REPORTS_DIR", str(sandbox))
    monkeypatch.setenv("SA_TELEMETRY_JSONL", str(sandbox / "telemetry" / "terminal_telemetry.jsonl"))
    monkeypatch.setenv("SA_SNAPSHOT_DIR", str(sandbox / "snapshots"))
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)


@pytest.fixture(autouse=True, scope="session")
def _real_reports_untouched():
    before = _fingerprint(REAL_REPORTS)
    yield
    after = _fingerprint(REAL_REPORTS)
    assert after == before, "Testler gerçek reports/ klasörünü değiştirdi"
