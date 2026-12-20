"""Kontrol Merkezi için skor anlık görüntüsü.

Terminal sekmesindeki "Bugünkü karar" kartı ile Macro sekmesindeki Global Risk On/Off panelinin
gösterdiği değerleri tek bir JSON dosyasına yazar. Kendi hesabı yoktur: uygulamayla aynı yoldan
(`load_terminal_data` → `build_analytics_payload`) gelen payload'u ve karar kartının metin
eşlemelerini (`ui.overview`) kullanır. AI çağrısı ve bildirim yoktur.

Kullanım:
    python scripts/export_snapshot.py --out hub_snapshot.json
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ui.overview import (  # noqa: E402
    FACTOR_LABELS_TR,
    GLOBAL_SIGNAL_TR,
    QUALITY_VIEW,
    REGIME_BAND_TR,
    VERDICT_VIEW,
    _factor_key,
    confidence_word,
    score_tone,
)

SCHEMA_VERSION = 1
IST = ZoneInfo("Europe/Istanbul")
LOGGER = logging.getLogger("sa_finance_terminal.export_snapshot")


def _decision(analytics: dict) -> dict:
    scores = analytics.get("scores") or {}
    verdict = (analytics.get("decision") or {}).get("verdict") or {}
    quality = analytics.get("data_quality") or {}
    text, tone = VERDICT_VIEW.get(verdict.get("verdict"), ("Karar yok", "muted"))
    reason = verdict.get("summary") or scores.get("summary") or ""
    weakest = scores.get("weakest_driver")
    weakest_name = None
    if weakest and scores.get("available", True):
        weakest_name = FACTOR_LABELS_TR.get(_factor_key(scores, weakest), weakest)
    q_text, q_tone = QUALITY_VIEW.get(quality.get("level", "ok"), QUALITY_VIEW["warning"])
    return {
        "verdict": text,
        "tone": tone,
        "reason": reason,
        "weakest": weakest_name,
        "quality_text": q_text,
        "quality_tone": q_tone,
    }


def _factors(scores: dict) -> list[dict]:
    weakest = scores.get("weakest_driver")
    out = []
    for factor in scores.get("factors", []):
        key = factor.get("key", "")
        available = factor.get("available", True) is not False
        score = factor.get("score") if available else None
        out.append(
            {
                "key": key,
                "name": FACTOR_LABELS_TR.get(key, factor.get("label", key)),
                "score": score,
                "tone": score_tone(score),
                "available": available,
                "weakest": bool(available and factor.get("label") == weakest),
            }
        )
    return out


def _signal(block: dict, score_key: str = "score", signal_key: str = "signal") -> dict:
    available = bool(block) and block.get("available", True) is not False
    return {
        "name": block.get("name"),
        "score": block.get(score_key) if available else None,
        "signal": block.get(signal_key) if available else None,
        "color": block.get("color") if available else None,
        "available": available,
    }


def _risk_on_off(roo: dict) -> dict:
    available = bool(roo) and roo.get("available", True) is not False
    pick = (lambda key: roo.get(key)) if available else (lambda key: None)
    return {
        "available": available,
        "strict_score": pick("strict_score"),
        "strict_signal": pick("strict_signal"),
        "strict_color": pick("strict_color"),
        "live_score": pick("live_score"),
        "global_signal": pick("global_signal"),
        "global_color": pick("global_color"),
        "phase": pick("phase"),
        "side_bias": pick("side_bias"),
        "confidence_tier": pick("confidence_tier"),
        "coverage": pick("coverage"),
        "agree_q": pick("agree_q"),
        "regions": [_signal(r) for r in (roo.get("regions") or [])] if available else [],
        "macro_stress": _signal(roo.get("macro_stress") or {}) if available else _signal({}),
    }


def build_snapshot(analytics: dict, generated_at: str) -> dict:
    scores = analytics.get("scores") or {}
    roo = analytics.get("risk_on_off") or {}
    quality = analytics.get("data_quality") or {}
    regime_ok = scores.get("available", True) is not False
    overall = scores.get("overall") if regime_ok else None
    conf_text, conf_tone = confidence_word(scores.get("confidence") if regime_ok else None)
    g_text, g_tone = GLOBAL_SIGNAL_TR.get(roo.get("global_signal"), ("Bilinmiyor", "muted"))
    return {
        "schema": SCHEMA_VERSION,
        "generated_at": generated_at,
        "decision": _decision(analytics),
        "regime": {
            "available": regime_ok and overall is not None,
            "overall": overall,
            "band": REGIME_BAND_TR.get(scores.get("regime_band"), scores.get("regime_band") or ""),
            "tone": score_tone(overall) if regime_ok else "muted",
        },
        "confidence": {"text": conf_text, "tone": conf_tone},
        "global_risk": {"text": g_text, "tone": g_tone, "agree": roo.get("agree_q")},
        "factors": _factors(scores),
        "risk_on_off": _risk_on_off(roo),
        "data_quality": {
            "level": quality.get("level"),
            "coverage": quality.get("data_coverage", scores.get("data_coverage")),
            "warning_count": quality.get("warning_count"),
            "critical_count": quality.get("critical_count"),
        },
    }


def write_snapshot(snapshot: dict, target: Path) -> None:
    target = Path(target)
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    os.replace(tmp, target)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", default="hub_snapshot.json")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO)

    from domain.analytics import build_analytics_payload
    from services.market_data import load_terminal_data

    data = load_terminal_data(os.getenv("FRED_API_KEY", ""))
    analytics = build_analytics_payload(data)
    snapshot = build_snapshot(analytics, datetime.now(IST).isoformat(timespec="seconds"))
    write_snapshot(snapshot, Path(args.out))
    LOGGER.info(
        "Anlık görüntü yazıldı: %s · karar %s · rejim %s · risk %s",
        args.out,
        snapshot["decision"]["verdict"],
        snapshot["regime"]["overall"],
        snapshot["risk_on_off"]["strict_score"],
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
