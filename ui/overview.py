"""Sadeleştirilmiş Özet (Terminal) görünümü.

Ekranın üstünde tek bir karar ve tek cümlelik gerekçe; altında faktör şeridi.
Hesap detayları (ağırlık, katkı, MQS/EWS, kırılganlık) app.py'de açılır bölümlerde kalır.

Bu modüldeki fonksiyonlar yalnızca HTML üretir (Streamlit çağırmaz); böylece test edilebilir.
"""

from __future__ import annotations

from html import escape

PLACEHOLDER_VALUES = {None, "", "-", "—", "Veri bekleniyor", "N/A"}

# Tek renk skalası: olumlu / dikkat / olumsuz / veri yok
TONE_COLORS = {
    "positive": "var(--positive)",
    "warning": "var(--warning)",
    "negative": "var(--negative)",
    "muted": "var(--text-faint)",
}

VERDICT_VIEW = {
    "EVET": ("Uygun", "positive"),
    "DİKKAT": ("Seçici", "warning"),
    "HAYIR": ("Kenarda kal", "negative"),
    "VERİ YETERSİZ": ("Veri yetersiz", "muted"),
}

REGIME_BAND_TR = {
    "Panic / Risk-Off": "Panik / risk-off",
    "Defensive": "Savunmacı",
    "Neutral / Mixed": "Nötr / karışık",
    "Constructive Risk-On": "Yapıcı risk-on",
    "Strong Risk-On / Euphoric": "Güçlü risk-on / aşırı iyimser",
}

GLOBAL_SIGNAL_TR = {
    "RISK ON": ("Risk-on", "positive"),
    "RISK OFF": ("Risk-off", "negative"),
    "NEUTRAL": ("Nötr", "warning"),
    "UNKNOWN": ("Bilinmiyor", "muted"),
}

FACTOR_LABELS_TR = {
    "liquidity": "Likidite",
    "volatility": "Oynaklık",
    "positioning": "Pozisyonlanma",
    "participation": "Katılım",
}

QUALITY_VIEW = {
    "ok": ("Veri kalitesi iyi", "positive"),
    "warning": ("Veri uyarısı var", "warning"),
    "critical": ("Veri sorunu", "negative"),
}

# Faktör çubuğundaki eşik çizgileri
LOW_BAND = 40
HIGH_BAND = 60


def _present(value) -> bool:
    return value not in PLACEHOLDER_VALUES


def score_tone(score) -> str:
    if score is None:
        return "muted"
    if score >= HIGH_BAND:
        return "positive"
    if score > LOW_BAND:
        return "warning"
    return "negative"


def confidence_word(confidence) -> tuple[str, str]:
    """Rejim güvenini sayı yerine kelimeyle verir (sayı açılır bölümde kalır)."""
    if confidence is None:
        return "Bilinmiyor", "muted"
    if confidence >= 65:
        return "Yüksek", "positive"
    if confidence >= 40:
        return "Orta", "warning"
    return "Düşük", "negative"


def breadth_word(score) -> str:
    if score is None:
        return "veri yok"
    if score >= HIGH_BAND:
        return "geniş"
    if score >= 45:
        return "karışık"
    return "dar"


def _join_present(parts: list[tuple[str, object]]) -> str:
    items = [f"{label} {value}" for label, value in parts if _present(value)]
    return " · ".join(items) if items else "Girdi verisi yok"


def factor_explanation(key: str, factor: dict, data: dict) -> str:
    """Faktör satırı için veriden üretilen tek satır (uydurma cümle yok)."""
    if key == "liquidity":
        return _join_present(
            [("ETF", data.get("ETF_FLOW_TOTAL")), ("DXY", data.get("DXY_C")), ("USDT.D", data.get("USDT_D"))]
        )
    if key == "volatility":
        vix, vix_c = data.get("VIX"), data.get("VIX_C")
        if _present(vix) and _present(vix_c):
            return f"VIX {vix} ({vix_c})"
        return _join_present([("VIX", vix), ("VIX Δ", vix_c)])
    if key == "positioning":
        return _join_present([("Funding", data.get("FR")), ("L/S", data.get("LS_Ratio")), ("Taker", data.get("Taker"))])
    if key == "participation":
        subs = factor.get("subfactors") or {}
        macro, crypto = subs.get("macro", {}), subs.get("crypto", {})
        macro_score = macro.get("score") if macro.get("available", True) else None
        crypto_score = crypto.get("score") if crypto.get("available", True) else None
        macro_txt = f"{breadth_word(macro_score)} ({macro_score})" if macro_score is not None else "veri yok"
        crypto_txt = f"{breadth_word(crypto_score)} ({crypto_score})" if crypto_score is not None else "veri yok"
        return f"Hisse {macro_txt}, kripto {crypto_txt}"
    return escape(str(factor.get("summary", "")))


def _history_points(values) -> list[tuple[str | None, int | None]]:
    """Geçmişi (tarih, skor) çiftlerine çevirir; düz sayı listesi ardışık, tarihsiz günler sayılır."""
    points = []
    for item in values or []:
        if isinstance(item, (tuple, list)) and len(item) == 2:
            points.append((item[0], item[1]))
        else:
            points.append((None, item))
    return points


def sparkline_svg(values, width: int = 600, height: int = 40) -> str:
    """Rejim skoru şeridi. x ekseni günlere göre; skoru olmayan gün boşluk bırakır (P1)."""
    points = _history_points(values)
    present = [(i, day, v) for i, (day, v) in enumerate(points) if v is not None]
    last_day = next((day for _, day, _ in reversed(present) if day), None)
    last_txt = f"Son bülten: {last_day}" if last_day else ""
    if len(present) < 2:
        message = "Rejim geçmişi henüz yok; bülten her çalıştığında bir gün eklenir."
        if last_txt:
            message = f"{message} {last_txt}"
        return f"<div class='ov-spark-empty'>{escape(message)}</div>"

    lo = min(v for _, _, v in present)
    hi = max(v for _, _, v in present)
    span = max(hi - lo, 10)
    step = width / max(len(points) - 1, 1)

    def xy(i: int, v: int) -> str:
        return f"{i * step:.1f},{height - 4 - (v - lo) / span * (height - 8):.1f}"

    segments: list[list[str]] = []
    previous = None
    for i, _day, v in present:
        if previous is None or i != previous + 1:
            segments.append([])
        segments[-1].append(xy(i, v))
        previous = i
    shapes = "".join(
        (
            f"<polyline fill='none' stroke='var(--text-muted)' stroke-width='1.5' points='{' '.join(seg)}'/>"
            if len(seg) > 1
            else f"<circle cx='{seg[0].split(',')[0]}' cy='{seg[0].split(',')[1]}' r='1.8' fill='var(--text-muted)'/>"
        )
        for seg in segments
    )
    # Boşluk: iki gerçek nokta arasında soluk, kesikli köprü. Ara güne değer yazılmaz (P1); yalnızca
    # şeridin kopuk görünmemesi ve eksikliğin açıkça okunması için.
    bridges = "".join(
        f"<line x1='{a[-1].split(',')[0]}' y1='{a[-1].split(',')[1]}' x2='{b[0].split(',')[0]}' "
        f"y2='{b[0].split(',')[1]}' stroke='var(--text-muted)' stroke-opacity='0.45' stroke-width='1' "
        "stroke-dasharray='3 4'/>"
        for a, b in zip(segments, segments[1:])
    )
    first_index, last_index = present[0][0], present[-1][0]
    missing_days = [day for i, (day, v) in enumerate(points) if v is None and first_index < i < last_index and day]
    missing_txt = f"Eksik gün: {', '.join(missing_days)}" if missing_days else ""
    first_v, last_v = present[0][2], present[-1][2]
    coverage = f"{len(present)}/{len(points)} gün"
    label = " · ".join(
        part for part in (f"Rejim skoru, {coverage}", f"{first_v} → {last_v}", last_txt, missing_txt) if part
    )
    return (
        f"<svg class='ov-spark' viewBox='0 0 {width} {height}' preserveAspectRatio='none' role='img' "
        f"aria-label='Rejim skoru, {coverage}'>{bridges}{shapes}</svg>"
        f"<div class='ov-spark-label'>{escape(label)}</div>"
    )


def _pill(text: str, tone: str) -> str:
    return f"<span class='ov-pill ov-tone-{tone}'>{escape(text)}</span>"


DECISION_DISCLAIMER = "Kalibre edilmemiş sezgisel skor · yatırım tavsiyesi değildir"


def decision_card_html(analytics: dict, history: list | None = None) -> str:
    scores = analytics.get("scores", {})
    verdict = (analytics.get("decision") or {}).get("verdict") or {}
    roo = analytics.get("risk_on_off") or {}
    quality = analytics.get("data_quality") or {}

    verdict_text, verdict_tone = VERDICT_VIEW.get(verdict.get("verdict"), ("Karar yok", "muted"))
    regime_ok = scores.get("available", True)
    weakest = scores.get("weakest_driver")
    reason = verdict.get("summary") or scores.get("summary") or ""
    if weakest and regime_ok:
        reason = f"{reason} Zayıf halka: {FACTOR_LABELS_TR.get(_factor_key(scores, weakest), weakest)}."
    # "Uygun" kararı ile düşük sinyal uyumu yan yana geldiğinde çelişkiyi açıkça söyle.
    # Karar mantığı değişmez (eşik kalibre edilmediği için kapı yok); yalnızca uyarı gösterilir.
    divergence_note = ""

    q_text, q_tone = QUALITY_VIEW.get(quality.get("level", "ok"), QUALITY_VIEW["warning"])
    coverage = quality.get("data_coverage", scores.get("data_coverage"))
    if coverage is not None:
        q_text = f"{q_text} · %{coverage}"

    overall = scores.get("overall")
    band = REGIME_BAND_TR.get(scores.get("regime_band"), scores.get("regime_band") or "")
    conf_text, conf_tone = confidence_word(scores.get("confidence") if regime_ok else None)
    if verdict.get("verdict") == "EVET" and conf_tone == "negative":
        divergence_note = "Karar uygun, ama sinyaller ayrışıyor; teyit gelmeden agresif olma."
    conf_sub = {
        "positive": "Sinyaller uyumlu",
        "warning": "Kısmi uyum",
        "negative": "Sinyaller ayrışıyor",
    }.get(conf_tone, "")

    g_text, g_tone = GLOBAL_SIGNAL_TR.get(roo.get("global_signal"), ("Bilinmiyor", "muted"))
    agree = roo.get("agree_q")
    g_sub = f"Bölgesel uyum %{agree}" if agree is not None else ""

    regime_value = f"{overall}<span class='ov-of'>/100</span>" if regime_ok and overall is not None else "—"
    regime_sub = band if regime_ok else "Veri yetersiz"

    stats = [
        ("Rejim", regime_value, regime_sub, score_tone(overall) if regime_ok else "muted"),
        ("Sinyal uyumu", escape(conf_text), conf_sub, conf_tone),
        ("Global risk", escape(g_text), g_sub, g_tone),
    ]
    stats_html = "".join(
        f"<div class='ov-stat'><div class='ov-stat-label'>{label}</div>"
        f"<div class='ov-stat-value'>{value}</div>"
        f"<div class='ov-stat-sub ov-text-{tone}'>{escape(sub)}</div></div>"
        for label, value, sub, tone in stats
    )
    spark = sparkline_svg(history or []) if history is not None else ""

    return (
        "<div class='ov-card'>"
        "<div class='ov-head'>"
        "<div>"
        "<div class='ov-label'>Bugünkü karar</div>"
        f"<div class='ov-verdict ov-text-{verdict_tone}'>{escape(verdict_text)}</div>"
        f"<div class='ov-reason'>{escape(reason)}</div>"
        + (f"<div class='ov-note'>{escape(divergence_note)}</div>" if divergence_note else "")
        + "</div>"
        f"{_pill(q_text, q_tone)}"
        "</div>"
        f"<div class='ov-stats'>{stats_html}</div>"
        f"{spark}"
        # Faz 6 (Y-10): kartın ne olduğu her zaman açıkça yazılır.
        "<div class='ov-disclaimer' style='margin-top:8px;font-size:0.7rem;color:var(--text-muted)'>"
        f"{escape(DECISION_DISCLAIMER)}</div>"
        "</div>"
    )


def _factor_key(scores: dict, label: str) -> str:
    for factor in scores.get("factors", []):
        if factor.get("label") == label:
            return factor.get("key", label)
    return label


def factor_strip_html(scores: dict, data: dict) -> str:
    weakest = scores.get("weakest_driver")
    rows = []
    for factor in scores.get("factors", []):
        key = factor.get("key", "")
        name = FACTOR_LABELS_TR.get(key, factor.get("label", key))
        available = factor.get("available", True)
        score = factor.get("score") if available else None
        tone = score_tone(score)
        width = max(0, min(100, score)) if score is not None else 0
        source = scores.get("participation", factor) if key == "participation" else factor
        explanation = factor_explanation(key, source, data) if available else "Veri yok; skora katılmadı"
        weak_tag = (
            " <span class='ov-text-warning'>· zayıf halka</span>"
            if available and factor.get("label") == weakest
            else ""
        )
        rows.append(
            "<div class='ov-row'>"
            f"<div class='ov-row-name{'' if available else ' ov-text-muted'}'>{escape(name)}</div>"
            "<div class='ov-row-mid'>"
            "<div class='ov-bar'>"
            f"<div class='ov-fill ov-bg-{tone}' style='width:{width}%'></div>"
            f"<div class='ov-tick' style='left:{LOW_BAND}%'></div>"
            f"<div class='ov-tick' style='left:{HIGH_BAND}%'></div>"
            "</div>"
            f"<div class='ov-row-note'>{escape(explanation)}{weak_tag}</div>"
            "</div>"
            f"<div class='ov-row-score ov-text-{tone}'>{score if score is not None else '—'}</div>"
            "</div>"
        )
    return (
        "<div class='ov-section'>"
        f"<div class='ov-section-label'>Faktörler <span>· çizgiler {LOW_BAND} ve {HIGH_BAND} eşikleri</span></div>"
        f"{''.join(rows)}"
        "</div>"
    )


def levels_html(data: dict, scores: dict) -> str:
    support, resistance = data.get("Sup_Wall"), data.get("Res_Wall")
    if _present(support) or _present(resistance):
        levels = (
            f"Destek {support if _present(support) else '—'} · Direnç {resistance if _present(resistance) else '—'}"
        )
    else:
        levels = "Order book seviyesi yok"
    invalidate = (scores.get("invalidate_conditions") or ["Belirgin bir bozulma koşulu yok"])[0]
    return (
        "<div class='ov-boxes'>"
        f"<div class='ov-box'><div class='ov-label'>Seviyeler</div><div class='ov-box-value'>{escape(levels)}</div></div>"
        f"<div class='ov-box'><div class='ov-label'>Görüşü bozar</div><div class='ov-box-value'>{escape(invalidate)}</div></div>"
        "</div>"
    )


OVERVIEW_CSS = """
<style>
.ov-card { border:1px solid var(--border); border-radius:var(--r-md); background:var(--bg-raised); padding:18px 22px; }
.ov-head { display:flex; justify-content:space-between; align-items:flex-start; gap:12px; flex-wrap:wrap; }
.ov-label { font-size:0.78rem; color:var(--text-muted); }
.ov-verdict { font-size:2rem; font-weight:700; line-height:1.15; margin-top:2px; }
.ov-note { font-size:0.84rem; color:var(--warning); margin-top:6px; }
.ov-reason { font-size:0.92rem; color:var(--text-primary); line-height:1.55; margin-top:6px; max-width:640px; }
.ov-pill { font-size:0.76rem; padding:4px 11px; border-radius:99px; border:1px solid currentColor; white-space:nowrap; }
.ov-stats { display:grid; grid-template-columns:repeat(auto-fit, minmax(160px, 1fr)); gap:10px; margin-top:16px; }
.ov-stat { background:rgba(255,255,255,0.025); border:1px solid var(--border-soft); border-radius:var(--r-sm); padding:10px 14px; }
.ov-stat-label { font-size:0.74rem; color:var(--text-muted); }
.ov-stat-value { font-size:1.35rem; font-weight:600; color:var(--text-primary); }
.ov-of { font-size:0.8rem; color:var(--text-muted); font-weight:400; }
.ov-stat-sub { font-size:0.74rem; }
.ov-spark { width:100%; height:40px; margin-top:12px; display:block; }
.ov-spark-label, .ov-spark-empty { font-size:0.7rem; color:var(--text-faint); margin-top:2px; }
.ov-spark-empty { margin-top:12px; }
.ov-section { margin-top:18px; }
.ov-section-label { font-size:0.78rem; color:var(--text-muted); margin-bottom:2px; }
.ov-section-label span { color:var(--text-faint); }
.ov-row { display:grid; grid-template-columns:130px minmax(0,1fr) 48px; align-items:center; gap:14px; padding:11px 0; border-top:1px solid var(--border-soft); }
.ov-row-name { font-size:0.9rem; color:var(--text-primary); }
.ov-row-mid { display:flex; flex-direction:column; gap:5px; }
.ov-bar { position:relative; height:6px; border-radius:3px; background:rgba(255,255,255,0.06); }
.ov-fill { position:absolute; left:0; top:0; height:6px; border-radius:3px; }
.ov-tick { position:absolute; top:-3px; width:1px; height:12px; background:var(--border-strong); }
.ov-row-note { font-size:0.76rem; color:var(--text-muted); }
.ov-row-score { font-family:var(--font-mono); font-size:0.95rem; text-align:right; }
.ov-boxes { display:grid; grid-template-columns:repeat(auto-fit, minmax(240px, 1fr)); gap:10px; margin:18px 0 6px; }
.ov-box { border:1px solid var(--border); border-radius:var(--r-sm); padding:10px 14px; }
.ov-box-value { font-size:0.88rem; color:var(--text-primary); margin-top:4px; }
.ov-text-positive { color:var(--positive); } .ov-text-warning { color:var(--warning); }
.ov-text-negative { color:var(--negative); } .ov-text-muted { color:var(--text-faint); }
.ov-bg-positive { background:var(--positive); } .ov-bg-warning { background:var(--warning); }
.ov-bg-negative { background:var(--negative); } .ov-bg-muted { background:transparent; }
.ov-tone-positive { color:var(--positive); } .ov-tone-warning { color:var(--warning); }
.ov-tone-negative { color:var(--negative); } .ov-tone-muted { color:var(--text-faint); }
@media (max-width: 760px) { .ov-row { grid-template-columns:96px minmax(0,1fr) 40px; } .ov-verdict { font-size:1.6rem; } }
</style>
"""
