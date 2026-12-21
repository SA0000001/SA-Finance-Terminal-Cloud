"""Kontrol Merkezi için skor anlık görüntüsü.

Terminal sekmesindeki "Bugünkü karar" kartı ile Macro sekmesindeki Global Risk On/Off panelinin
gösterdiği değerleri tek bir JSON dosyasına yazar. Kendi hesabı yoktur: uygulamayla aynı yoldan
(`load_terminal_data` → `build_analytics_payload`) gelen payload'u ve karar kartının metin
eşlemelerini (`ui.overview`) kullanır. AI çağrısı ve bildirim yoktur.

Şema v2 (``--full-out``): SA Finance uygulamasının Terminal, Macro, Sinyaller ve Atlas sekmeleri için
uygulamanın kendi çıktıları (data, brief, analytics, alerts, health_summary, rejim geçmişi) olduğu gibi,
JSON'a uygun biçimde ayrı bir dosyaya yazılır. Yeni hesap yoktur; v1 dosyası değişmez.

Kullanım:
    python scripts/export_snapshot.py --out hub_snapshot.json [--full-out terminal_snapshot.json]
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import os
import sys
from datetime import date, datetime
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
FULL_SCHEMA_VERSION = 2
ONCHAIN_SCHEMA_VERSION = 1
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


def jsonable(value):
    """JSON'a uygun kopya. NaN/sonsuz eksik sayılır (None, P1); tarih ISO metin; demet liste; numpy sayısı Python sayısı."""
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [jsonable(v) for v in value]
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if hasattr(value, "item") and not isinstance(value, (int, float)):
        try:
            value = value.item()
        except (TypeError, ValueError):
            return str(value)
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, int):
        return value
    return str(value)


def build_full_snapshot(
    data: dict,
    generated_at: str,
    *,
    regime_history: list | None = None,
    thresholds: dict | None = None,
) -> dict:
    """Uygulamanın ana akışıyla (app.py MAIN) aynı çağrılar; çıktılar olduğu gibi taşınır."""
    from domain.analytics import build_alerts, build_analytics_payload, build_daily_summary_markdown
    from domain.market_brief import build_market_brief
    from services.health import build_health_summary, data_freshness, merge_source_health
    from services.preferences import load_preferences
    from services.reports import load_regime_history

    data = dict(data)
    health = merge_source_health(None, data.pop("_health", {}))
    data["_health"] = health
    if thresholds is None:
        thresholds = load_preferences().get("thresholds", {})
    health_summary = build_health_summary(data.get("_health", {}))
    brief = build_market_brief(data)
    analytics = build_analytics_payload(data)
    alerts = build_alerts(data, thresholds)
    history = load_regime_history() if regime_history is None else regime_history
    return {
        "schema": FULL_SCHEMA_VERSION,
        "generated_at": generated_at,
        "last_updated": data_freshness(health)["updated"],
        "data": jsonable(data),
        "brief": jsonable(brief),
        "analytics": jsonable(analytics),
        "alerts": jsonable(alerts),
        "health_summary": jsonable(health_summary),
        "regime_history": jsonable(history),
        "downloads": {"summary_md": build_daily_summary_markdown(data, brief, analytics, alerts, health_summary)},
    }


def load_onchain():
    """On-Chain sekmesinin kendi yükleme ve hesap yolu (ui.onchain_tab._load_and_compute)."""
    from ui.onchain_tab import _load_and_compute

    return _load_and_compute(force_refresh=False)


def _result_meta(result) -> dict:
    cap_last = None
    df = getattr(result, "df", None)
    if df is not None and not df.empty and "CapMrktCurUSD" in df.columns:
        import pandas as pd

        series = pd.to_numeric(df["CapMrktCurUSD"], errors="coerce").dropna()
        if not series.empty:
            cap_last = float(series.iloc[-1])
    return jsonable(
        {
            "source_status": result.source_status,
            "missing_columns": list(result.missing_columns or []),
            "latest_date": result.latest_date,
            "fetched_at": result.fetched_at,
            "warnings": list(result.warnings or []),
            "data_age_days": result.data_age_days,
            "stale": bool(getattr(result, "stale", False)),
            "cap_last": cap_last,
        }
    )


def build_onchain_snapshot(oc, btc_r, usdt_r, usdc_r, df_computed, generated_at: str) -> dict:
    """On-Chain sekmesi ve Atlas'taki on-chain bölümü için: analiz sonucu, kaynak durumu ve grafik serileri.

    Grafik serileri uygulamanın grafik penceresiyle (_CHART_START sonrası, yalnızca grafik kolonları) aynıdır.
    """
    from dataclasses import asdict

    import pandas as pd

    from ui.onchain_tab import _CHART_START, _COL_LABELS

    charts: dict = {"time": []}
    if df_computed is not None and not df_computed.empty and "time" in df_computed.columns:
        cols = [c for c in _COL_LABELS if c in df_computed.columns]
        frame = df_computed[["time"] + cols].copy()
        frame["time"] = pd.to_datetime(frame["time"], errors="coerce")
        frame = frame[frame["time"] >= _CHART_START].dropna(subset=["time"]).sort_values("time")
        charts["time"] = [t.strftime("%Y-%m-%d") for t in frame["time"]]
        for col in cols:
            charts[col] = jsonable([None if pd.isna(v) else v for v in pd.to_numeric(frame[col], errors="coerce")])
    return {
        "schema": ONCHAIN_SCHEMA_VERSION,
        "generated_at": generated_at,
        "oc": jsonable(asdict(oc)),
        "results": {"btc": _result_meta(btc_r), "usdt": _result_meta(usdt_r), "usdc": _result_meta(usdc_r)},
        "charts": charts,
    }


def write_snapshot(snapshot: dict, target: Path) -> None:
    target = Path(target)
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2, default=str, allow_nan=False), encoding="utf-8")
    os.replace(tmp, target)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", default="hub_snapshot.json")
    parser.add_argument("--full-out", default=None, help="Şema v2 dosyası (Terminal sekmeleri)")
    parser.add_argument("--onchain-out", default=None, help="On-chain dosyası (On-Chain sekmesi)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO)

    from domain.analytics import build_analytics_payload
    from services.market_data import load_terminal_data

    data = load_terminal_data(os.getenv("FRED_API_KEY", ""))
    generated_at = datetime.now(IST).isoformat(timespec="seconds")
    if args.full_out:
        # v2 önce: v1 için payload aşağıda ayrıca hesaplanır, böylece v1 bugünküyle aynı yoldan üretilir.
        # v2'deki bir hata Kontrol Merkezi'nin v1 dosyasını engellememeli; hata loglanır (P12), v1 yine yazılır.
        try:
            full = build_full_snapshot(dict(data), generated_at)
            write_snapshot(full, Path(args.full_out))
            LOGGER.info("Tam anlık görüntü yazıldı: %s", args.full_out)
        except Exception:  # noqa: BLE001
            LOGGER.exception("Tam anlık görüntü (v2) yazılamadı; v1 devam ediyor")
    if args.onchain_out:
        # On-chain hatası diğer dosyaları engellemez; hata loglanır (P12).
        try:
            oc, btc_r, usdt_r, usdc_r, df_computed = load_onchain()
            write_snapshot(
                build_onchain_snapshot(oc, btc_r, usdt_r, usdc_r, df_computed, generated_at), Path(args.onchain_out)
            )
            LOGGER.info("On-chain anlık görüntü yazıldı: %s", args.onchain_out)
        except Exception:  # noqa: BLE001
            LOGGER.exception("On-chain anlık görüntü yazılamadı; diğerleri devam ediyor")
    analytics = build_analytics_payload(data)
    snapshot = build_snapshot(analytics, generated_at)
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
