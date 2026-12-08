"""Faz 2 — bülten slotu, arşiv ve kalıcılık (plan K3/K4/K5, D2, P6, P15)."""

import json
import logging
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from services import reports

IST = ZoneInfo("Europe/Istanbul")


def _ist(y, m, d, hh, mm):
    return datetime(y, m, d, hh, mm, tzinfo=IST)


def _payload(slot: str, scheduled: str, generated_at: str, score="40") -> dict:
    return {
        "slot": slot,
        "scheduled_date": scheduled,
        "generated_at": generated_at,
        "timestamp": generated_at,
        "date": scheduled,
        "schema_version": reports.REPORT_SCHEMA_VERSION,
        "regime": {"score": score, "overlay": "Defensive"},
        "market": {"btc_price": "$1"},
        "report": {"terminal_report": "x"},
    }


def _save(tmp_path, slot, now, score="40"):
    scheduled = reports.scheduled_date(slot, now).isoformat()
    return reports.save_report(_payload(slot, scheduled, now.isoformat(), score), reports_dir=tmp_path)


def test_resolve_slot_from_schedule():
    assert reports.resolve_slot("schedule", "15 17 * * *", None) == "2245"
    assert reports.resolve_slot("schedule", "15 12 * * *", None) == "1630"
    # Planlı çalışmada dispatch girdisi (varsayılan 2245) slotu belirlemez.
    assert reports.resolve_slot("schedule", "15 12 * * *", "2245") == "1630"
    assert reports.resolve_slot("workflow_dispatch", "", "1630") == "1630"
    assert reports.resolve_slot("workflow_dispatch", None, "2245") == "2245"
    with pytest.raises(ValueError):
        reports.resolve_slot("schedule", "0 3 * * *", None)
    with pytest.raises(ValueError):
        reports.resolve_slot("workflow_dispatch", None, None)
    with pytest.raises(ValueError):
        reports.resolve_slot(None, None, "0915")


def test_scheduled_date_after_midnight(tmp_path):
    late = _ist(2026, 12, 5, 2, 56)
    assert reports.scheduled_date("2245", late) == date(2026, 12, 4)
    assert reports.scheduled_date("2245", _ist(2026, 12, 4, 20, 40)) == date(2026, 12, 4)
    # UTC verilse de Istanbul gününe çevrilir.
    assert reports.scheduled_date("2245", late.astimezone(ZoneInfo("UTC"))) == date(2026, 12, 4)
    assert reports.scheduled_date("1630", _ist(2026, 12, 4, 15, 40)) == date(2026, 12, 4)
    paths = _save(tmp_path, "2245", late)
    assert paths["archive"].name == "2026-12-04_2245.json"
    with pytest.raises(ValueError):
        reports.scheduled_date("2245", datetime(2026, 12, 5, 2, 56))  # saat dilimsiz


def test_one_archive_record_per_day(tmp_path):
    _save(tmp_path, "2245", _ist(2026, 12, 3, 21, 0), score="30")
    _save(tmp_path, "2245", _ist(2026, 12, 4, 22, 0), score="31")
    archive = tmp_path / "archive"
    other_before = (archive / "2026-12-03_2245.json").read_bytes()

    _save(tmp_path, "2245", _ist(2026, 12, 5, 1, 30), score="35")  # 12-04 için yeniden çalışma
    files = sorted(p.name for p in archive.glob("*.json"))
    assert files == ["2026-12-03_2245.json", "2026-12-04_2245.json"]
    assert json.loads((archive / "2026-12-04_2245.json").read_text(encoding="utf-8"))["regime"]["score"] == "35"
    assert (archive / "2026-12-03_2245.json").read_bytes() == other_before

    _save(tmp_path, "1630", _ist(2026, 12, 5, 15, 40))
    assert sorted(p.name for p in archive.glob("*.json")) == files
    assert (tmp_path / "latest_1630.json").exists()
    assert (tmp_path / "latest_2245.json").exists()


def test_delayed_run_does_not_touch_next_day(tmp_path):
    _save(tmp_path, "2245", _ist(2026, 12, 5, 21, 0), score="50")  # 12-05 kaydı (önceden yazılmış)
    next_day = tmp_path / "archive" / "2026-12-05_2245.json"
    before = next_day.read_bytes()
    paths = _save(tmp_path, "2245", _ist(2026, 12, 5, 2, 56), score="20")  # 12-04 akşamının gecikmeli çalışması
    assert paths["archive"].name == "2026-12-04_2245.json"
    assert next_day.read_bytes() == before


def test_atomic_write_survives_crash(tmp_path, monkeypatch):
    _save(tmp_path, "2245", _ist(2026, 12, 4, 21, 0), score="40")
    latest = tmp_path / "latest_2245.json"
    before = latest.read_bytes()

    def boom(_fd):
        raise OSError("disk dolu")

    monkeypatch.setattr(reports.os, "fsync", boom)
    with pytest.raises(OSError):
        _save(tmp_path, "2245", _ist(2026, 12, 5, 21, 0), score="99")
    assert latest.read_bytes() == before
    leftovers = [p.name for p in tmp_path.rglob("*") if p.is_file() and p.suffix != ".json"]
    assert leftovers == []


def test_previous_payload_is_newest_any_slot(tmp_path):
    _save(tmp_path, "2245", _ist(2026, 12, 4, 22, 0), score="31")
    _save(tmp_path, "1630", _ist(2026, 12, 5, 15, 30), score="44")
    newest = reports.load_latest_report(reports_dir=tmp_path)
    assert newest["slot"] == "1630"
    assert newest["regime"]["score"] == "44"
    assert reports.load_latest_report("2245", reports_dir=tmp_path)["regime"]["score"] == "31"
    assert reports.load_latest_report(reports_dir=tmp_path / "missing") is None


def test_corrupt_archive_logged_and_skipped(tmp_path, caplog):
    _save(tmp_path, "2245", _ist(2026, 12, 4, 22, 0))
    (tmp_path / "archive" / "2026-12-05_2245.json").write_text("{bozuk", encoding="utf-8")
    (tmp_path / "latest_1630.json").write_text("[]", encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger=reports.LOGGER.name):
        archive = reports.list_archive_reports(reports_dir=tmp_path)
        latest = reports.load_latest_report("1630", reports_dir=tmp_path)
    assert [r["date"] for r in archive] == ["2026-12-04"]
    assert latest is None
    assert "2026-12-05_2245.json" in caplog.text
    assert "latest_1630.json" in caplog.text


def test_archive_date_is_file_key_for_legacy_records(tmp_path):
    archive = tmp_path / "archive"
    archive.mkdir()
    # Eski kayıt: date alanı çalışma gününden yazılmış (gece yarısı sonrası).
    legacy = {"date": "2026-12-06", "timestamp": "2026-12-06T02:16:30+03:00", "regime": {"score": "33"}}
    (archive / "2026-12-06_2245.json").write_text(json.dumps(legacy), encoding="utf-8")
    rows = reports.list_archive_reports(reports_dir=tmp_path)
    assert rows[0]["date"] == "2026-12-06"
    assert rows[0]["scheduled_date"] == "2026-12-06"


def test_regime_history_by_date_with_gaps(tmp_path):
    archive = tmp_path / "archive"
    archive.mkdir()
    for day, score in (("2026-12-01", "40"), ("2026-12-02", "45"), ("2026-12-04", "-"), ("2026-12-05", "50")):
        (archive / f"{day}_2245.json").write_text(json.dumps({"regime": {"score": score}}), encoding="utf-8")
    history = reports.load_regime_history(days=7, today=date(2026, 12, 6), reports_dir=tmp_path)
    # 12-06 kaydı henüz yok: pencere dünde (12-05) biter, bugün eksik gün sayılmaz.
    assert history == [
        ("2026-11-29", None),
        ("2026-11-30", None),
        ("2026-12-01", 40),
        ("2026-12-02", 45),
        ("2026-12-03", None),
        ("2026-12-04", None),  # skor yok → boşluk, 50'ye benzemez
        ("2026-12-05", 50),
    ]
    assert reports.load_regime_history(days=7, today=date(2026, 12, 6), reports_dir=tmp_path / "x") == [
        (d, None) for d, _ in history
    ]


def test_default_reports_dir_is_project_anchored():
    assert reports.DEFAULT_REPORTS_DIR.is_absolute()
    assert reports.DEFAULT_REPORTS_DIR.name == "reports"
    assert (reports.DEFAULT_REPORTS_DIR.parent / "notify.py").exists()
