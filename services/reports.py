"""Bülten raporlarının kaydı, okunması ve arşivi (plan Faz 2: K3, K5, D2, P6, P12, P15).

- Slot planlı cron ifadesinden gelir, çalışma saatinden değil (K3).
- Arşiv anahtarı slotun planlanan Istanbul günüdür; günde tek akşam (2245) kaydı tutulur (D2).
- Yazmalar geçici dosya + ``os.replace`` ile atomiktir (K5).
- Okuma hataları sessizce yutulmaz; loglanır ve kayıt atlanır (P12).
"""

from __future__ import annotations

import copy
import json
import logging
import os
import tempfile
import threading
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from domain.parsers import parse_number

LOGGER = logging.getLogger("sa_finance_terminal.reports")

ISTANBUL_TZ = ZoneInfo("Europe/Istanbul")
REPORT_SCHEMA_VERSION = 4  # v4 (Faz 8): walk-forward için tam model çıktısı (`model`)
SLOTS = ("1630", "2245")
ARCHIVED_SLOT = "2245"
# Workflow'daki cron ifadeleri (UTC) → slot. Workflow değişirse burası da değişmeli (tests/test_workflow.py).
SCHEDULE_TO_SLOT = {"15 12 * * *": "1630", "15 17 * * *": "2245"}
# Slotun "günü" bu Istanbul saatinde başlar. Cron 15:15 / 20:15 TRT'de tetiklenir ve saatlerce
# gecikebilir; 2245 için gün öğlen başlar (02:56'daki gecikmeli çalışma önceki akşama aittir).
SLOT_DAY_START_HOUR = {"1630": 6, "2245": 12}

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_REPORTS_DIR = PROJECT_ROOT / "reports"
REPORTS_DIR_ENV = "SA_REPORTS_DIR"


def resolve_reports_dir(reports_dir: str | Path | None = None) -> Path:
    if reports_dir is not None:
        return Path(reports_dir)
    override = os.getenv(REPORTS_DIR_ENV, "").strip()
    return Path(override) if override else DEFAULT_REPORTS_DIR


def resolve_slot(event_name: str | None, schedule: str | None, dispatch_slot: str | None) -> str:
    """Planlı çalışmada slotu cron ifadesinden, manuel çalışmada dispatch girdisinden alır."""
    if (event_name or "").strip() == "schedule":
        cron = " ".join((schedule or "").split())
        slot = SCHEDULE_TO_SLOT.get(cron)
        if slot is None:
            raise ValueError(f"Bilinmeyen bülten cron ifadesi: {schedule!r}")
        return slot
    slot = (dispatch_slot or "").strip()
    if slot in SLOTS:
        return slot
    raise ValueError(
        f"Bülten slotu belirlenemedi (event={event_name!r}, slot={dispatch_slot!r}); "
        "BULLETIN_SLOT=1630 veya 2245 verin."
    )


def scheduled_date(slot: str, now: datetime) -> date:
    """Çalışmanın ait olduğu planlanan Istanbul günü (P6)."""
    if slot not in SLOTS:
        raise ValueError(f"Bilinmeyen slot: {slot!r}")
    if now.tzinfo is None:
        raise ValueError("scheduled_date saat dilimli bir zaman ister")
    local = now.astimezone(ISTANBUL_TZ)
    return (local - timedelta(hours=SLOT_DAY_START_HOUR[slot])).date()


def atomic_write_json(path: Path, payload: dict) -> None:
    """Önce aynı klasörde geçici dosyaya yazar, sonra ``os.replace`` ile yerine koyar."""
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def save_report(payload: dict, *, reports_dir: str | Path | None = None) -> dict:
    """``latest_<slot>.json`` her slotta; yalnızca 2245 arşive, planlanan gün anahtarıyla yazılır."""
    slot = payload.get("slot")
    if slot not in SLOTS:
        raise ValueError(f"Rapor slotu geçersiz: {slot!r}")
    day = date.fromisoformat(str(payload.get("scheduled_date")))
    root = resolve_reports_dir(reports_dir)
    paths: dict[str, Path | None] = {"latest": root / f"latest_{slot}.json", "archive": None}
    if slot == ARCHIVED_SLOT:
        paths["archive"] = root / "archive" / f"{day.isoformat()}_{ARCHIVED_SLOT}.json"
        atomic_write_json(paths["archive"], payload)
    atomic_write_json(paths["latest"], payload)
    return paths


# Faz 7: arşiv/son rapor okumaları (path, mtime, boyut) anahtarıyla önbellekte; dosya değişince yeniden okunur.
_READ_CACHE: dict[str, tuple[tuple[int, int], dict | None]] = {}
_READ_CACHE_LOCK = threading.Lock()
_READ_CACHE_MAX = 512


def clear_read_cache() -> None:
    with _READ_CACHE_LOCK:
        _READ_CACHE.clear()


def _read_json_uncached(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        LOGGER.warning("Rapor dosyası okunamadı, atlandı: %s (%s)", path.name, type(exc).__name__)
        return None
    if not isinstance(data, dict):
        LOGGER.warning("Rapor dosyası beklenen yapıda değil, atlandı: %s", path.name)
        return None
    return data


def _read_json(path: Path) -> dict | None:
    """Dosyayı okur; aynı mtime/boyuttaki tekrar okumalar önbellekten gelir (kopya döner)."""
    try:
        stat = path.stat()
    except OSError as exc:
        LOGGER.warning("Rapor dosyası okunamadı, atlandı: %s (%s)", path.name, type(exc).__name__)
        return None
    key = str(path.resolve())
    signature = (stat.st_mtime_ns, stat.st_size)
    with _READ_CACHE_LOCK:
        cached = _READ_CACHE.get(key)
    if cached is not None and cached[0] == signature:
        return copy.deepcopy(cached[1])
    data = _read_json_uncached(path)
    with _READ_CACHE_LOCK:
        if len(_READ_CACHE) >= _READ_CACHE_MAX:
            _READ_CACHE.clear()
        _READ_CACHE[key] = (signature, data)
    return copy.deepcopy(data)


def _generated_at(report: dict) -> datetime | None:
    raw = report.get("generated_at") or report.get("timestamp")
    try:
        value = datetime.fromisoformat(str(raw))
    except (TypeError, ValueError):
        return None
    return value if value.tzinfo else value.replace(tzinfo=ISTANBUL_TZ)


def load_latest_report(slot: str | None = None, *, reports_dir: str | Path | None = None) -> dict | None:
    """Slot verilirse o slotun son raporu; verilmezse slottan bağımsız en yeni rapor."""
    root = resolve_reports_dir(reports_dir)
    slots = (slot,) if slot else SLOTS
    candidates = []
    for name in slots:
        path = root / f"latest_{name}.json"
        if path.exists():
            report = _read_json(path)
            if report is not None:
                candidates.append(report)
    if not candidates:
        return None
    floor = datetime.min.replace(tzinfo=ISTANBUL_TZ)
    return max(candidates, key=lambda r: _generated_at(r) or floor)


def _archive_files(root: Path) -> list[tuple[str, Path]]:
    directory = root / "archive"
    if not directory.is_dir():
        return []
    files = []
    for path in directory.glob(f"*_{ARCHIVED_SLOT}.json"):
        key = path.stem.split("_")[0]
        try:
            date.fromisoformat(key)
        except ValueError:
            LOGGER.warning("Arşiv dosya adı tarih değil, atlandı: %s", path.name)
            continue
        files.append((key, path))
    return sorted(files)


def list_archive_reports(*, reports_dir: str | Path | None = None) -> list[dict]:
    """Arşivdeki 22:45 raporları, planlanan gün azalan sırada. Tarih dosya anahtarından gelir."""
    rows = []
    for key, path in reversed(_archive_files(resolve_reports_dir(reports_dir))):
        data = _read_json(path)
        if data is None:
            continue
        rows.append(
            {
                "date": key,
                "scheduled_date": key,
                "timestamp": data.get("generated_at") or data.get("timestamp", ""),
                "time_label": data.get("time_label", "22:45"),
                "regime": data.get("regime") or {},
                "market": data.get("market") or {},
                "report": data.get("report") or {},
                "model": data.get("model"),
            }
        )
    return rows


def load_regime_history(
    days: int = 14, *, today: date | None = None, reports_dir: str | Path | None = None
) -> list[tuple[str, int | None]]:
    """Son ``days`` günün rejim skoru; günde bir nokta, kayıt veya skor yoksa ``None`` (P1).

    Bugünün akşam kaydı henüz yoksa pencere dünde biter: bülten koşmadan bugün "eksik gün" sayılmaz.
    """
    today = today or datetime.now(ISTANBUL_TZ).date()
    files = list(_archive_files(resolve_reports_dir(reports_dir)))
    if today.isoformat() not in {key for key, _ in files}:
        today = today - timedelta(days=1)
    window = [(today - timedelta(days=offset)).isoformat() for offset in range(days - 1, -1, -1)]
    wanted = set(window)
    scores: dict[str, int | None] = {}
    for key, path in files:
        if key not in wanted:
            continue
        data = _read_json(path)
        score = parse_number((data.get("regime") or {}).get("score")) if data else None
        scores[key] = int(round(score)) if score is not None else None
    return [(day, scores.get(day)) for day in window]
