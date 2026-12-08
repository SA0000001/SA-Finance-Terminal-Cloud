"""AI rapor bayraklarının görünür hale getirilmesi (Faz 6, KN-6).

Canlı ve önbellekteki rapor panelleri aynı kuralları kullanır:
- ``fallback_used`` → "Şablon metin" rozeti ve açıklama,
- her ``validation_warning`` → ayrı uyarı,
- (yalnızca önbellekteki son rapor) üretim zamanı 24 saatten eskiyse yaş uyarısı.
"""

from __future__ import annotations

import html
from datetime import datetime, timezone

TEMPLATE_BADGE = "Şablon metin"
STALE_REPORT_HOURS = 24
_REASON_TEXT = {
    "ai_error": "AI çağrısı başarısız oldu",
    "missing_tag": "AI çıktısında beklenen bölüm eksikti",
}
_TAG_TEXT = {"terminal_report": "bülten", "x_lead": "X özeti", "x_thread": "X thread"}


def _parse_time(value) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def report_age_hours(report: dict, now: datetime | None = None) -> float | None:
    """Raporun üretim zamanından bu yana geçen saat; zaman bilinmiyorsa None."""
    produced = _parse_time(report.get("generated_at") or report.get("timestamp"))
    if produced is None:
        return None
    now = now or datetime.now(timezone.utc)
    return max(0.0, (now - produced).total_seconds() / 3600)


def report_flag_notices(
    report: dict | None, *, now: datetime | None = None, check_age: bool = False
) -> list[tuple[str, str]]:
    """(seviye, metin) listesi. Temiz ve taze raporda boş liste."""
    report = report or {}
    notices: list[tuple[str, str]] = []
    if report.get("fallback_used"):
        reason = _REASON_TEXT.get(report.get("fallback_reason") or "", "AI çıktısı kullanılamadı")
        tags = [_TAG_TEXT.get(tag, tag) for tag in report.get("missing_tags") or []]
        detail = f" Şablonla doldurulan: {', '.join(tags)}." if tags else ""
        notices.append(
            ("warning", f"{TEMPLATE_BADGE}: {reason}; ilgili bölümler yalnızca ham veriden otomatik üretildi.{detail}")
        )
    for warning in report.get("validation_warnings") or []:
        notices.append(("warning", f"Doğrulama uyarısı: {warning}"))
    if check_age:
        age = report_age_hours(report, now)
        if age is not None and age > STALE_REPORT_HOURS:
            notices.append(("warning", f"Bu rapor {int(age)} saat önce üretildi; güncel piyasayı yansıtmayabilir."))
    return notices


def report_flags_html(report: dict | None, *, now: datetime | None = None, check_age: bool = False) -> str:
    """Rozet + uyarı satırları (HTML). Bildirim yoksa boş metin."""
    notices = report_flag_notices(report, now=now, check_age=check_age)
    if not notices:
        return ""
    badge = ""
    if (report or {}).get("fallback_used"):
        badge = (
            "<span style='display:inline-flex;padding:3px 10px;border-radius:99px;border:1px solid var(--warning);"
            "font-family:var(--font-mono);font-size:0.68rem;font-weight:700;color:var(--warning);margin-bottom:6px'>"
            f"{html.escape(TEMPLATE_BADGE)}</span>"
        )
    rows = "".join(
        "<div style='font-size:0.78rem;color:var(--warning);line-height:1.5;margin-top:4px'>"
        f"⚠ {html.escape(text)}</div>"
        for _, text in notices
    )
    return (
        "<div class='report-flags' style='padding:10px 12px;margin:0 0 10px 0;border-radius:var(--r-md);"
        "border:1px solid rgba(240,192,80,0.32);background:rgba(240,192,80,0.06)'>"
        f"{badge}{rows}</div>"
    )


def render_report_flags(report: dict | None, *, check_age: bool = False) -> None:
    """Streamlit'e bayrakları basar (rapor gövdesinin hemen üstünde)."""
    import streamlit as st

    block = report_flags_html(report, check_age=check_age)
    if block:
        st.markdown(block, unsafe_allow_html=True)
