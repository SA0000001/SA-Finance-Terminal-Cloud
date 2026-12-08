from __future__ import annotations

import copy
import json
import math
from pathlib import Path

from domain.thresholds import FUNDING_CAUTION_ABOVE

PREFERENCES_PATH = Path(__file__).resolve().parents[1] / ".local_state" / "preferences.json"
DEFAULT_PREFERENCES = {
    "view_mode": "Pro",
    "pinned_metrics": ["BTC_P", "BTC_C", "FNG", "FR", "VIX", "ETF_FLOW_TOTAL"],
    "thresholds": {
        "funding_above": FUNDING_CAUTION_ABOVE,  # Faz 7: bildirim tercihi; skoru etkilemez
        "vix_above": 25.0,
        "etf_flow_below": 0.0,
        "dxy_above": 103.0,
    },
    "report_depth": "Orta",
}
REPORT_DEPTHS = ("Kisa", "Kısa", "Orta", "Derin")
MAX_PINNED_METRICS = 24


def _defaults() -> dict:
    return copy.deepcopy(DEFAULT_PREFERENCES)


def _valid_threshold(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _validated(stored: dict) -> dict:
    """Dosyadaki değerleri şemaya göre süzer; geçersiz alan varsayılana döner (tek kullanıcı, K12)."""
    preferences = _defaults()

    view_mode = stored.get("view_mode")
    if isinstance(view_mode, str) and 0 < len(view_mode) <= 32:
        preferences["view_mode"] = view_mode

    pinned = stored.get("pinned_metrics")
    if isinstance(pinned, list) and all(isinstance(item, str) and 0 < len(item) <= 64 for item in pinned):
        preferences["pinned_metrics"] = list(pinned[:MAX_PINNED_METRICS])

    depth = stored.get("report_depth")
    if depth in REPORT_DEPTHS:
        preferences["report_depth"] = depth

    thresholds = stored.get("thresholds")
    if isinstance(thresholds, dict):
        for key in preferences["thresholds"]:
            if _valid_threshold(thresholds.get(key)):
                preferences["thresholds"][key] = float(thresholds[key])
    return preferences


def load_preferences() -> dict:
    if not PREFERENCES_PATH.exists():
        return _defaults()
    try:
        stored = json.loads(PREFERENCES_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return _defaults()
    if not isinstance(stored, dict):
        return _defaults()
    return _validated(stored)


def save_preferences(preferences: dict):
    PREFERENCES_PATH.parent.mkdir(parents=True, exist_ok=True)
    PREFERENCES_PATH.write_text(json.dumps(preferences, ensure_ascii=True, indent=2), encoding="utf-8")
