from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

import requests

from domain.analytics import build_alerts, build_analytics_payload
from domain.formatting import PLACEHOLDER, fmt_score, fmt_value
from domain.market_brief import build_market_brief
from domain.walk_forward import model_snapshot
from services.ai_service import (
    FALLBACK_HEADER,
    build_openrouter_client,
    generate_strategy_report,
    normalize_report_payload,
)
from services.health import build_health_summary
from services.http_utils import redact_secrets
from services.market_data import load_terminal_data
from services.observability import compact_previous_payload, export_production_artifacts
from services.preferences import DEFAULT_PREFERENCES, load_preferences
from services.reports import (
    REPORT_SCHEMA_VERSION,
    load_latest_report,
    resolve_slot,
    save_report,
    scheduled_date,
)

DEFAULT_MODEL = "google/gemini-2.5-flash"
DEFAULT_DEPTH = "Derin"
TELEGRAM_MESSAGE_LIMIT = 2800
ISTANBUL_TZ = ZoneInfo("Europe/Istanbul")
# Hata bildirimi Telegram'a gonderildiyse istisnaya bu bayrak konur; main() ikinci kez gondermez.
FAILURE_NOTIFIED_ATTR = "_sa_failure_notified"


LOGGER = logging.getLogger("sa_finance_terminal.notify")


@dataclass(frozen=True)
class RuntimeConfig:
    openrouter_api_key: str
    telegram_token: str
    telegram_chat_id: str
    fred_api_key: str
    report_depth: str
    openrouter_model: str
    slot: str  # "1630" veya "2245"


def _safe(value, fallback: str = PLACEHOLDER) -> str:
    return fmt_value(value, fallback)


def load_runtime_config() -> RuntimeConfig:
    openrouter_api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
    telegram_token = os.getenv("TELEGRAM_TOKEN", "").strip()
    telegram_chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    fred_api_key = os.getenv("FRED_API_KEY", "").strip()
    report_depth = os.getenv("REPORT_DEPTH", DEFAULT_DEPTH).strip() or DEFAULT_DEPTH
    openrouter_model = os.getenv("OPENROUTER_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL
    # K3: slot planli cron ifadesinden (BULLETIN_SCHEDULE), manuel calismada dispatch girdisinden.
    slot = resolve_slot(os.getenv("GITHUB_EVENT_NAME"), os.getenv("BULLETIN_SCHEDULE"), os.getenv("BULLETIN_SLOT"))

    missing = [
        name
        for name, value in (
            ("OPENROUTER_API_KEY", openrouter_api_key),
            ("TELEGRAM_TOKEN", telegram_token),
            ("TELEGRAM_CHAT_ID", telegram_chat_id),
        )
        if not value
    ]
    if missing:
        raise RuntimeError(f"Eksik zorunlu environment variable: {', '.join(missing)}")

    return RuntimeConfig(
        openrouter_api_key=openrouter_api_key,
        telegram_token=telegram_token,
        telegram_chat_id=telegram_chat_id,
        fred_api_key=fred_api_key,
        report_depth=report_depth,
        openrouter_model=openrouter_model,
        slot=slot,
    )


def build_bulletin_context(config: RuntimeConfig) -> dict:
    preferences = load_preferences()
    thresholds = preferences.get("thresholds") or DEFAULT_PREFERENCES["thresholds"]
    data = load_terminal_data(config.fred_api_key)
    # SA-42: Onceki calismanin ozet payload'u ile karsilastirma (rejim gecisi / degisim tespiti).
    # Faz 2: slottan bagimsiz en yeni rapor (1630 sonrasi 2245, onceki gunun 2245'i sonrasi 1630).
    previous = load_latest_report() or {}
    previous_payload = previous.get("previous_payload") if isinstance(previous, dict) else None
    return {
        "data": data,
        "brief": build_market_brief(data),
        "analytics": build_analytics_payload(data, previous_payload=previous_payload or None),
        "alerts": build_alerts(data, thresholds),
        "health_summary": build_health_summary(data.get("_health", {})),
    }


def _normalize(report, context: dict) -> dict:
    """Tek normalize fonksiyonuna (services.ai_service, K11) bağlam ileten kısayol."""
    return normalize_report_payload(
        report, data=context["data"], brief=context.get("brief"), analytics=context["analytics"]
    )


def generate_bulletin_report(client, context: dict, config: RuntimeConfig) -> tuple[dict, bool]:
    try:
        report = generate_strategy_report(
            client,
            context["data"],
            context["brief"],
            context["analytics"],
            context["alerts"],
            context["health_summary"],
            model=config.openrouter_model,
            depth=config.report_depth,
        )
        normalized = _normalize(report, context)
        return normalized, bool(normalized.get("fallback_used"))
    except Exception as exc:  # noqa: BLE001 — bülten şablonla gider; durum kayda ve loga düşer (P12)
        LOGGER.warning("AI raporu üretilemedi, şablon kullanılıyor: %s", redact_secrets(f"{type(exc).__name__}: {exc}"))
        normalized = _normalize(None, context)
        normalized["ai_error_type"] = type(exc).__name__
        return normalized, True


# --- JSON KAYIT / ARSIV ---


def build_report_payload(report: dict, context: dict, config: RuntimeConfig, now: datetime) -> dict:
    """Kayit JSON'u (schema 3). Tarih planlanan slot gununden gelir, calisma anindan degil (P6)."""
    scores = context["analytics"].get("scores", {})
    planned_day = scheduled_date(config.slot, now).isoformat()
    payload = {
        "slot": config.slot,
        "scheduled_date": planned_day,
        "generated_at": now.isoformat(),
        "timestamp": now.isoformat(),
        "date": planned_day,
        # SA-43: Etiket gercek calisma saatini gosterir (cron gecikmesi gizlenmez).
        "time_label": now.strftime("%H:%M"),
        "slot_label": "16:30" if config.slot == "1630" else "22:45",
        "schema_version": REPORT_SCHEMA_VERSION,
        "regime": {
            "overlay": _safe(scores.get("overlay")),
            "score": fmt_score(scores.get("overall"), scores.get("available"), suffix=""),
            "dominant_driver": _safe(scores.get("dominant_driver")),
            "bias": _safe(scores.get("bias")),
            "fragility": _safe(scores.get("fragility", {}).get("label")),
            "confidence": fmt_score(scores.get("confidence"), scores.get("available"), suffix=""),
        },
        "market": {
            "btc_price": _safe(context["data"].get("BTC_P")),
            "btc_change": _safe(context["data"].get("BTC_C")),
            "support": _safe(context["data"].get("Sup_Wall")),
            "resistance": _safe(context["data"].get("Res_Wall")),
            "etf_flow": _safe(context["data"].get("ETF_FLOW_TOTAL")),
            "funding": _safe(context["data"].get("FR")),
            "fng": _safe(context["data"].get("FNG")),
            "fng_prev": _safe(context["data"].get("FNG_PREV")),
            "stock_fng": _safe(context["data"].get("STOCK_FNG")),
        },
        "report": {
            "terminal_report": report.get("terminal_report", ""),
            "x_lead": report.get("x_lead", ""),
            "x_thread": report.get("x_thread", ""),
        },
        "fallback_used": report.get("fallback_used", False),
        "fallback_reason": report.get("fallback_reason"),
        "ai_error_type": report.get("ai_error_type"),
        "missing_tags": list(report.get("missing_tags") or []),
        "validation_warnings": report.get("validation_warnings", []),
        "data_quality": context["analytics"].get("data_quality", {}),
        "previous_payload": compact_previous_payload(context["analytics"]),
        # Faz 8: walk-forward kalibrasyonu için tam model çıktısı ve sayısal girdiler (eksik → None).
        "model": model_snapshot(context["data"], context["analytics"]),
    }

    return payload


def save_report_to_disk(report: dict, context: dict, config: RuntimeConfig, now: datetime) -> None:
    """latest_<slot>.json her slotta; arsive yalnizca 2245, planlanan gun anahtariyla (D2, K5)."""
    payload = build_report_payload(report, context, config, now)
    paths = save_report(payload)
    print(f"Latest rapor kaydedildi: {paths['latest']}")
    if paths["archive"] is not None:
        print(f"Arsiv raporu kaydedildi: {paths['archive']}")
    write_github_output(slot=config.slot, scheduled_date=payload["scheduled_date"])


def write_github_output(**values: str) -> None:
    """Workflow'un commit mesajı için slot ve planlanan günü adım çıktısına yazar (Actions dışında no-op)."""
    target = os.getenv("GITHUB_OUTPUT", "").strip()
    if not target:
        return
    with open(target, "a", encoding="utf-8") as handle:
        for key, value in values.items():
            handle.write(f"{key}={value}\n")


# --- TELEGRAM ---


def build_telegram_summary(
    context: dict, config: RuntimeConfig | None = None, fallback_used: bool = False, now: datetime | None = None
) -> str:
    now = now or datetime.now(ISTANBUL_TZ)
    data = context["data"]
    scores = context["analytics"].get("scores", {})
    slot_label = ("16:30" if config.slot == "1630" else "22:45") if config else "22:45"
    quality = context["analytics"].get("data_quality", {}) or {}
    invalidate = " | ".join(scores.get("invalidate_conditions", [])[:1]) or _safe(scores.get("weakest_driver"))

    lines = [
        f"*SA Finance Alpha | Gunluk Makro Bulten {slot_label}*",
        now.strftime("%d.%m.%Y %H:%M TRT"),
        f"Rejim: {_safe(scores.get('overlay'))} ({fmt_score(scores.get('overall'), scores.get('available'))})",
        f"BTC: {_safe(data.get('BTC_P'))} | 24s {_safe(data.get('BTC_C'))}",
        f"Ana surucu: {_safe(scores.get('dominant_driver'))}",
        f"Destek / Direnc: {_safe(data.get('Sup_Wall'))} / {_safe(data.get('Res_Wall'))}",
        f"Ana risk: {invalidate}",
        # SA-04: Veri kalitesi okuyucuya acikca bildirilir.
        f"Veri kalitesi: {_safe(quality.get('level'), 'bilinmiyor').upper()} | kapsam %{_safe(quality.get('data_coverage'))}"
        f" | uyari {len(quality.get('warnings', []) or [])}",
    ]
    if scores.get("available") is False:
        lines.append("UYARI: Rejim skoru veri yetersizligi nedeniyle hesaplanamadi.")
    if fallback_used:
        lines.append("Not: AI ciktisi alinamadi; asagidaki bulten otomatik sablondur (veri kosullu).")
    return "\n".join(lines)


def format_terminal_report_for_telegram(report_text: str) -> str:
    formatted_lines = []
    for raw_line in (report_text or "").splitlines():
        line = raw_line.strip()
        if not line:
            formatted_lines.append("")
            continue
        if line.startswith("### "):
            formatted_lines.append(f"*{line[4:].strip()}*")
            continue
        if line.startswith("- "):
            formatted_lines.append(f"- {line[2:].strip()}")
            continue
        formatted_lines.append(line)
    text = "\n".join(formatted_lines).strip()
    while "\n\n\n" in text:
        text = text.replace("\n\n\n", "\n\n")
    return text


def split_telegram_message(text: str, limit: int = TELEGRAM_MESSAGE_LIMIT, reserved: int = 0) -> list[str]:
    remaining = (text or "").strip()
    if not remaining:
        return []
    chunk_limit = max(1, limit - max(reserved, 0))
    parts = []
    while remaining:
        if len(remaining) <= chunk_limit:
            parts.append(remaining)
            break
        split_at = remaining.rfind("\n\n", 0, chunk_limit)
        if split_at == -1:
            split_at = remaining.rfind("\n", 0, chunk_limit)
        if split_at == -1:
            split_at = chunk_limit
        parts.append(remaining[:split_at].strip())
        remaining = remaining[split_at:].strip()
    return parts


def send_telegram_text(token: str, chat_id: str, text: str, *, prefer_markdown: bool = True) -> dict:
    payload = {"chat_id": chat_id, "text": text, "disable_web_page_preview": True}
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    if prefer_markdown:
        response = requests.post(url, json={**payload, "parse_mode": "Markdown"}, timeout=15)
        if response.ok:
            return response.json().get("result", {})
    fallback = requests.post(url, json=payload, timeout=15)
    if fallback.ok:
        return fallback.json().get("result", {})
    raise RuntimeError(f"Telegram sendMessage failed: {fallback.text}")


def delete_telegram_message(token: str, chat_id: str, message_id: int) -> bool:
    url = f"https://api.telegram.org/bot{token}/deleteMessage"
    response = requests.post(url, json={"chat_id": chat_id, "message_id": message_id}, timeout=15)
    return response.ok


def build_failure_notification(error_text: str, now: datetime | None = None) -> str:
    now = now or datetime.now(ISTANBUL_TZ)
    safe_text = redact_secrets(error_text)  # P9: bot token'i istisna metnindeki URL'den sizabilir
    lowered = safe_text.lower()
    reason = (
        "Telegram mesaj limiti asildi."
        if "message is too long" in lowered
        else safe_text.replace("\n", " ").strip()[:180]
    )
    return "\n".join(["Gunluk Makro Bulten gonderilemedi.", now.strftime("%d.%m.%Y %H:%M TRT"), f"Neden: {reason}"])


def send_daily_bulletin(token: str, chat_id: str, summary_text: str, terminal_report: str):
    report_text = format_terminal_report_for_telegram(terminal_report)
    report_parts = split_telegram_message(report_text, reserved=32)
    total_parts = len(report_parts)
    sent_ids: list[int] = []

    if not report_parts:
        empty_error = RuntimeError("Makro Bulten bos uretildi.")
        send_telegram_text(token, chat_id, build_failure_notification(str(empty_error)), prefer_markdown=False)
        setattr(empty_error, FAILURE_NOTIFIED_ATTR, True)
        raise empty_error

    try:
        for index, part in enumerate(report_parts, start=1):
            header = f"*Makro Bulten {index}/{total_parts}*\n\n" if total_parts > 1 else "*Makro Bulten*\n\n"
            result = send_telegram_text(token, chat_id, f"{header}{part}", prefer_markdown=True)
            msg_id = result.get("message_id") if isinstance(result, dict) else None
            if isinstance(msg_id, int):
                sent_ids.append(msg_id)
        send_telegram_text(token, chat_id, summary_text, prefer_markdown=True)
    except Exception as exc:
        for mid in reversed(sent_ids):
            try:
                delete_telegram_message(token, chat_id, mid)
            except Exception:
                pass
        try:
            failure_note = build_failure_notification(f"{type(exc).__name__}: {exc}")
            send_telegram_text(token, chat_id, failure_note, prefer_markdown=False)
            setattr(exc, FAILURE_NOTIFIED_ATTR, True)
        except Exception as note_exc:
            print(f"Hata bildirimi gonderilemedi: {type(note_exc).__name__}")
        raise


# --- MAIN ---


def notify_failure(exc: BaseException) -> None:
    """P12: main() icindeki her hata Telegram'a bildirilir (gonderim yolu zaten bildirdiyse tekrar etmez)."""
    if getattr(exc, FAILURE_NOTIFIED_ATTR, False):
        return
    token = os.getenv("TELEGRAM_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        print("Hata bildirimi gonderilemedi: TELEGRAM_TOKEN / TELEGRAM_CHAT_ID yok.")
        return
    try:
        note = build_failure_notification(f"{type(exc).__name__}: {exc}")
        send_telegram_text(token, chat_id, note, prefer_markdown=False)
    except Exception as note_exc:
        print(f"Hata bildirimi gonderilemedi: {type(note_exc).__name__}")


def main():
    try:
        run_bulletin()
    except Exception as exc:
        print(redact_secrets(f"Bulten hatasi: {type(exc).__name__}: {exc}"))
        notify_failure(exc)
        raise


def run_bulletin():
    config = load_runtime_config()
    now = datetime.now(ISTANBUL_TZ)
    print(f"Slot: {config.slot} | {now.strftime('%d.%m.%Y %H:%M TRT')}")

    print("Terminal verileri yukleniyor...")
    context = build_bulletin_context(config)

    print("Makro Bulten uretiliyor...")
    client = build_openrouter_client(config.openrouter_api_key)
    report, fallback_used = generate_bulletin_report(client, context, config)
    report["fallback_used"] = fallback_used
    # Şablon başlığını normalize_report_payload yalnızca terminal raporu şablonsa ekler.
    template_bulletin = FALLBACK_HEADER in report["terminal_report"]

    print("Rapor diske kaydediliyor...")
    save_report_to_disk(report, context, config, now)

    # SA-42: Telemetri (JSONL) ve ham snapshot arsivi; hata bulteni engellemez.
    artifacts = export_production_artifacts(context["data"], context["analytics"])
    for warning in artifacts.get("warnings", []):
        print(f"Observability uyarisi: {warning}")

    print("Telegram ozeti hazirlaniyor...")
    summary_text = build_telegram_summary(context, config, fallback_used=template_bulletin, now=now)

    print("Telegram gonderimi basliyor...")
    send_daily_bulletin(config.telegram_token, config.telegram_chat_id, summary_text, report["terminal_report"])
    print("Tamamlandi.")


if __name__ == "__main__":
    main()
