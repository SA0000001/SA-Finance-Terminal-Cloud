import re

from openai import OpenAI

from domain.analytics import etf_flow_if_fresh
from domain.formatting import PLACEHOLDER, fmt_block_score, fmt_score, fmt_value, is_missing
from domain.parsers import parse_number
from domain.thresholds import FUNDING_CAUTION_ABOVE, FUNDING_NEGATIVE_CAUTION_BELOW
from prompts.strategy_report import build_strategy_report_prompt

FALLBACK_HEADER = "> Otomatik sablon: AI ciktisi alinamadi/eksik geldi; bu bolum yalnizca ham verilerden uretildi."


LLM_TIMEOUT_SECONDS = 60  # P13: SDK varsayılanı 600 sn; UI dakikalarca donmasın
LLM_MAX_RETRIES = 1  # her yeniden deneme ücretli olabilir


def build_openrouter_client(api_key: str) -> OpenAI:
    return OpenAI(
        base_url="https://openrouter.ai/api/v1",
        api_key=api_key,
        timeout=LLM_TIMEOUT_SECONDS,
        max_retries=LLM_MAX_RETRIES,
    )


def _safe(value, fallback: str = PLACEHOLDER) -> str:
    return fmt_value(value, fallback)


def _parse_percent(value) -> float | None:
    if is_missing(value) or value == "Veri bekleniyor":
        return None
    return parse_number(value)


def _etf_flow_tone(data: dict) -> tuple[str, float | None]:
    """SA-03: ETF yonu veriden okunur; sabit "destek" cumlesi yok."""
    flow = etf_flow_if_fresh(data)  # O-15: bayat akış yön cümlesi üretmez
    if flow is None:
        if parse_number(data.get("ETF_FLOW_TOTAL")) is not None:
            return (
                f"ETF akis verisi bayat ({_safe(data.get('ETF_FLOW_DATE'))}); spot talep teyidi degerlendirilemiyor",
                None,
            )
        return "ETF akis verisi yok; spot talep teyidi degerlendirilemiyor", None
    if flow > 0:
        return "spot ETF akisi pozitif ve spot talebi destekliyor", flow
    if flow < 0:
        return "spot ETF akisi negatif; spot talep tarafinda baski var", flow
    return "spot ETF akisi yatay; spot talep notr", flow


def _macro_risk_tone(data: dict) -> str:
    dxy = parse_number(data.get("DXY_C"))
    us10y = parse_number(data.get("US10Y_C"))
    vix_c = parse_number(data.get("VIX_C"))
    vix = parse_number(data.get("VIX"))
    observed = [value for value in (dxy, us10y, vix_c) if value is not None]
    if not observed:
        return "makro degisim verisi eksik oldugundan risk istahi yorumu yapilamiyor"
    stress = sum(
        [
            dxy is not None and dxy > 0.3,
            us10y is not None and us10y > 1.0,
            (vix_c is not None and vix_c > 5) or (vix is not None and vix >= 24),
        ]
    )
    relief = sum(
        [
            dxy is not None and dxy < -0.3,
            us10y is not None and us10y < -1.0,
            vix_c is not None and vix_c < -5 and (vix is None or vix < 24),
        ]
    )
    if stress >= 2:
        return "dolar/faiz/oynaklik birlikte sertlesiyor; risk istahi baski altinda"
    if relief >= 2 and stress == 0:
        return "dolar/faiz/oynaklik gevsiyor; risk istahi icin destekleyici"
    return "makro sinyaller karisik; risk istahi icin net bir yon yok"


def _leverage_tone(data: dict) -> str:
    funding = parse_number(data.get("FR"))
    ls_ratio = parse_number(data.get("LS_Ratio"))
    if funding is None and ls_ratio is None:
        return "funding ve L/S verisi eksik; kaldirac yogunlugu degerlendirilemiyor"
    if funding is not None and funding > FUNDING_CAUTION_ABOVE:
        return "funding taban seviyenin belirgin ustunde; long tarafta kaldirac birikimi var"
    if funding is not None and funding < FUNDING_NEGATIVE_CAUTION_BELOW:
        return "funding negatif; short tarafta kalabalik ve squeeze riski var"
    if ls_ratio is not None and (ls_ratio > 1.18 or ls_ratio < 0.84):
        return "L/S orani asiri bolgede; konumlanma tek tarafli"
    return "funding ve L/S normal aralikta; kaldirac asiri gorunmuyor"


def _parse_compact_number(value) -> float | None:
    if is_missing(value) or value == "Veri bekleniyor":
        return None
    text = str(value).strip().upper()
    multiplier = {"T": 1e12, "B": 1e9, "M": 1e6}.get(text[-1:], 1.0)
    number = parse_number(text[:-1] if multiplier != 1.0 else text)
    return None if number is None else number * multiplier


def _change_phrase(value) -> str:
    pct = _parse_percent(value)
    if pct is None:
        return _safe(value)
    direction = "artis" if pct > 0 else "dususte" if pct < 0 else "yatay"
    if pct == 0:
        return "%0.00 yatay"
    return f"%{abs(pct):.2f} {direction}"


def _relative_altcoin_summary(data: dict, period_key: str) -> str:
    btc_move = _parse_percent(data.get(f"BTC_{period_key}"))
    if btc_move is None:
        return PLACEHOLDER
    labels = []
    for sym in ("ETH", "SOL", "BNB", "XRP", "ADA", "AVAX", "DOT", "LINK"):
        alt_move = _parse_percent(data.get(f"{sym}_{period_key}"))
        if alt_move is None:
            continue
        diff = alt_move - btc_move
        tone = "BTC'den guclu" if diff > 0.35 else "BTC'ye yakin" if diff >= -0.35 else "BTC'den zayif"
        labels.append(f"{sym} {data.get(f'{sym}_{period_key}', '-')} ({tone}, {diff:+.2f} puan)")
    return "; ".join(labels) if labels else PLACEHOLDER


def _breadth_ratio_summary(data: dict) -> str:
    total = data.get("TOTAL_CAP_NUM") or _parse_compact_number(data.get("TOTAL_CAP"))
    total2 = data.get("TOTAL2_CAP_NUM") or _parse_compact_number(data.get("TOTAL2_CAP"))
    total3 = data.get("TOTAL3_CAP_NUM") or _parse_compact_number(data.get("TOTAL3_CAP"))
    others = data.get("OTHERS_CAP_NUM") or _parse_compact_number(data.get("OTHERS_CAP"))
    if not total:
        return PLACEHOLDER
    parts = []
    if total2:
        parts.append(f"TOTAL2/TOTAL %{(total2 / total) * 100:.1f}")
    if total3:
        parts.append(f"TOTAL3/TOTAL %{(total3 / total) * 100:.1f}")
    if others is not None:
        parts.append(f"OTHERS/TOTAL %{(others / total) * 100:.1f}")
    return " | ".join(parts) if parts else PLACEHOLDER


def _normalize_content_part(part) -> str:
    if part is None:
        return ""
    if isinstance(part, str):
        return part
    if isinstance(part, dict):
        for key in ("text", "content", "value", "output_text"):
            value = part.get(key)
            if isinstance(value, list):
                normalized = _normalize_content(value)
                if normalized:
                    return normalized
            if value not in (None, ""):
                return str(value)
        return ""
    for attr in ("text", "content", "value", "output_text"):
        value = getattr(part, attr, None)
        if isinstance(value, list):
            normalized = _normalize_content(value)
            if normalized:
                return normalized
        if value not in (None, ""):
            return str(value)
    return ""


def _normalize_content(content) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(part for part in (_normalize_content_part(item) for item in content) if part).strip()
    return _normalize_content_part(content)


def _extract_tagged_section(text, tag: str) -> str:
    normalized_text = _normalize_content(text)
    pattern = re.compile(rf"<{tag}>\s*(.*?)\s*</{tag}>", re.IGNORECASE | re.DOTALL)
    match = pattern.search(normalized_text or "")
    return match.group(1).strip() if match else ""


def _fallback_x_lead(data: dict, analytics: dict) -> str:
    return (
        f"Makro Bulten | BTC {_safe(data.get('BTC_P'))}, 24s {_safe(data.get('BTC_C'))}. "
        f"DXY {_safe(data.get('DXY'))}, US10Y {_safe(data.get('US10Y'))}, VIX {_safe(data.get('VIX'))}; "
        f"ETF {_safe(data.get('ETF_FLOW_TOTAL'))}. Destek {_safe(data.get('Sup_Wall'))}, direnc {_safe(data.get('Res_Wall'))}."
    )[:280]


def _fallback_x_thread(data: dict, analytics: dict) -> str:
    scores = analytics.get("scores", {})
    weekly_alt_summary = _relative_altcoin_summary(data, "7D")
    items = [
        f"1/5 Rejim {fmt_score(scores.get('overall'), scores.get('available'))}. Ana cikarim: {_safe(scores.get('summary'))}. Bias {_safe(scores.get('bias'))}.",
        f"2/5 Makro: SP500 {_safe(data.get('SP500'))} ({_safe(data.get('SP500_C'))}), NASDAQ {_safe(data.get('NASDAQ'))} ({_safe(data.get('NASDAQ_C'))}), DXY {_safe(data.get('DXY'))}, US10Y {_safe(data.get('US10Y'))}, VIX {_safe(data.get('VIX'))}.",
        f"3/5 BTC ve turev: BTC {_safe(data.get('BTC_P'))} | 24s {_safe(data.get('BTC_C'))} | 7g {_safe(data.get('BTC_7D'))}; funding {_safe(data.get('FR'))}, OI {_safe(data.get('OI'))}, L/S {_safe(data.get('LS_Ratio'))}, Taker {_safe(data.get('Taker'))}.",
        f"4/5 Flow ve breadth: ETF {_safe(data.get('ETF_FLOW_TOTAL'))}, Stable.C.D {_safe(data.get('STABLE_C_D'))}, USDT.D {_safe(data.get('USDT_D'))}; {_breadth_ratio_summary(data)}. Altcoinlerin BTC'ye gore 7g dagilimi: {weekly_alt_summary}.",
        f"5/5 Seviyeler: destek {_safe(data.get('Sup_Wall'))}, direnc {_safe(data.get('Res_Wall'))}. Invalidate: {_safe(' | '.join(scores.get('invalidate_conditions', [])[:1]))}",
    ]
    return "\n".join(items)


def _fallback_terminal_report(data: dict, brief: dict, analytics: dict) -> str:
    scores = analytics.get("scores", {})
    participation = scores.get("participation", {})
    macro_breadth = participation.get("subfactors", {}).get("macro", {})
    crypto_breadth = participation.get("subfactors", {}).get("crypto", {})
    news = data.get("NEWS", [])
    top_news = news[0].get("title") if news else None
    weekly_alt_summary = _relative_altcoin_summary(data, "7D")
    daily_alt_summary = _relative_altcoin_summary(data, "C")
    breadth_ratio_summary = _breadth_ratio_summary(data)
    return "\n".join(
        [
            FALLBACK_HEADER,
            "",
            "### SA Finance Alpha Makro Bülteni Giriş",
            f"Gunun ana cercevesinde BTC {_safe(data.get('BTC_P'))} seviyesinde islem gorurken, piyasa resmi tek bir etikete indirgenmek yerine likidite, oynaklik ve katilim uzerinden okunmali. Bu not, makro ortam ile kripto internallerini ayni karar akisinda birlestirir.",
            "",
            "### Gunluk Harita ve Ana Cikarim",
            f"Gunun ana surucusu {_safe(scores.get('dominant_driver'))}; zayif halka ise {_safe(scores.get('weakest_driver'))}. Temel davranis cizgisi {_safe(scores.get('bias'))}. Neden onemli: ana surucu ile zayif halka ayni anda bozulursa gorus hizla kirilganlasir.",
            "",
            "### Makro Ortam ve Risk Istahi",
            f"Makro tarafta DXY {_safe(data.get('DXY'))} ({_change_phrase(data.get('DXY_C'))}), ABD 10Y {_safe(data.get('US10Y'))} ({_change_phrase(data.get('US10Y_C'))}) ve VIX {_safe(data.get('VIX'))} ({_change_phrase(data.get('VIX_C'))}) birlikte okundugunda: {_macro_risk_tone(data)}. SP500 {_safe(data.get('SP500'))} ({_safe(data.get('SP500_C'))}) ve NASDAQ {_safe(data.get('NASDAQ'))} ({_safe(data.get('NASDAQ_C'))}) hisse tarafinin yonunu gosterirken, DAX {_safe(data.get('DAX'))} ve NIKKEI {_safe(data.get('NIKKEI'))} tarafindaki ayrisma global teyidin ne kadar guclu oldugunu belirliyor. Emtia tarafinda altin {_safe(data.get('GOLD'))} ({_safe(data.get('GOLD_C'))}), gumus {_safe(data.get('SILVER'))} ({_safe(data.get('SILVER_C'))}) ve petrol {_safe(data.get('OIL'))} ({_safe(data.get('OIL_C'))}) fiyatlamasi; hem enflasyon beklentisi hem de buyume algisi icin ikinci kontrol alani olmaya devam ediyor. Neden onemli: dolar, faiz ve vol ayni anda sertlesirse kriptodaki yapici zemin hizla incelir.",
            "",
            "### BTC, Turev ve Order Book Analizi",
            f"BTC {_safe(data.get('BTC_P'))} seviyesinde; son 24 saatte {_safe(data.get('BTC_C'))}, son 7 gunde ise {_safe(data.get('BTC_7D'))} performans sergiledi. BTC dominansi {_safe(data.get('Dom'))}, ETH dominansi {_safe(data.get('ETH_Dom'))} ile birlikte okundugunda liderligin ne kadar genele yayildigi daha netlesiyor. Turev tarafta OI {_safe(data.get('OI'))}, funding {_safe(data.get('FR'))}, taker {_safe(data.get('Taker'))}, L/S {_safe(data.get('LS_Ratio'))}, long %{_safe(data.get('Long_Pct'))} ve short %{_safe(data.get('Short_Pct'))} birlikte okundugunda: {_leverage_tone(data)}. Order book tarafinda destek {_safe(data.get('Sup_Wall'))}, direnc {_safe(data.get('Res_Wall'))}; birlesik sinyal {_safe(data.get('ORDERBOOK_SIGNAL'))} ve detay {_safe(data.get('ORDERBOOK_SIGNAL_DETAIL'))}. Neden onemli: yuksek OI ile daralan alan, hem squeeze hem de likidasyon zinciri riskini buyutur.",
            "",
            "### ETF, Stablecoin ve Altcoinler",
            f"ETF tarafinda {_safe(data.get('ETF_FLOW_DATE'))} tarihli toplam net akim {_safe(data.get('ETF_FLOW_TOTAL'))} ve kaynak {_safe(data.get('ETF_FLOW_SOURCE'))}. Stablecoin tarafinda toplam buyukluk {_safe(data.get('Total_Stable'))}, USDT {_safe(data.get('USDT_MCap'))}, USDC {_safe(data.get('USDC_MCap'))}, DAI {_safe(data.get('DAI_MCap'))}; Stable.C.D {_safe(data.get('STABLE_C_D'))}, USDT.D {_safe(data.get('USDT_D'))}, USDT'nin stablecoin icindeki payi {_safe(data.get('USDT_Dom_Stable'))}. Altcoin akiminda 7 gunluk tabloda BTC'ye gore goreli performans: {weekly_alt_summary}. Son 24 saatlik tabloda goreli dagilim: {daily_alt_summary}. Okuma: {_etf_flow_tone(data)[0]}. Neden onemli: spot ETF talebi ve stablecoin likiditesi ile altcoinlerin BTC'ye gore dagilimi risk istahinin ne kadar yayildigini gosterir.",
            "",
            "### Macro Breadth ve Crypto Breadth",
            f"Makro katilim tarafinda macro breadth {fmt_block_score(macro_breadth)} ile buyuk endekslerin ve proxy ETF'lerin harekete ne kadar genis tabanli katildigini olcuyor. Kripto tarafinda crypto breadth {fmt_block_score(crypto_breadth)} ve composite participation {fmt_block_score(participation)}; sermayenin BTC disina yayilip yayilmadigini gosteriyor. Ham oranlara bakildiginda {breadth_ratio_summary}; BTC dominansi {_safe(data.get('Dom'))}, ETH dominansi {_safe(data.get('ETH_Dom'))}. Neden onemli: fiyat yukselirken katilim daralirsa hareket daha kirilgan ve daha secici hale gelir.",
            "",
            "### Ekonomik Takvim ve Olasi Etkiler",
            f"Takvim kaynagi {_safe(data.get('ECONOMIC_CALENDAR_SOURCE'))}. En yakin yuksek etkili veriler, faiz ve dolar beklentileri uzerinden once DXY/VIX'i, ardindan da BTC oynakligini etkileyebilir. Neden onemli: veri surprizi, spot akim ve turev konumlanmasinin yonunu ayni gun icinde degistirebilir.",
            "",
            "### Onemli Haberler ve Piyasa Yorumu",
            f"Haber akisinin ana basligi: {_safe(top_news)}. Burada onemli olan, haberin tek basina pozitif ya da negatif olmasindan cok ETF akisi, stablecoin buyuklugu ve order book teyidiyle birlikte okunmasi. Neden onemli: haber destekli ama akis teyitsiz hareketler daha kisa omurlu olur.",
            "",
            "### Long / Short / Bekle ve Kritik Riskler",
            f"Long yalnizca destek bolgesi korunur, ETF akisi zayiflamaz ve funding/OI dengesi daha da tasmazsa anlamli. Short yalnizca {_safe(scores.get('weakest_driver'))} tarafindaki bozulma derinlesir, VIX/DXY sertlesir ve fiyat destek altina sarkarsa daha temizlesir. Bekle modu ise fiyat kritik seviyeler arasinda sikisiyor, order book teyidi dagiliyor ve invalidate kosullari yakina geliyorsa daha sagliklidir. Kritik riskler: ETF akisinin zayiflamasi, volatilitenin yeniden yukselmesi, BTC dominansinin sert toparlanmasi ve altcoinlerde goreli zayifligin derinlesmesi.",
            "",
            "### Kritik Seviyeler, Invalidation ve Bugun Ne Izlenmeli",
            f"Destek {_safe(data.get('Sup_Wall'))}, direnc {_safe(data.get('Res_Wall'))}. Invalidate: {_safe(' | '.join(scores.get('invalidate_conditions', [])[:2]))}. Watch next: {_safe(' | '.join(scores.get('watch_next', [])[:3]))}",
        ]
    )


def _parse_report_payload(content, data: dict, brief: dict, analytics: dict) -> dict:
    normalized_content = _normalize_content(content)
    terminal_report = _extract_tagged_section(content, "terminal_report")
    x_lead = _extract_tagged_section(content, "x_lead")
    x_thread = _extract_tagged_section(content, "x_thread")

    # SA-03: Etiket eksikse sablon kullanildigi acikca isaretlenir (sessiz fallback yok).
    missing_tags = [
        tag
        for tag, value in (("terminal_report", terminal_report), ("x_lead", x_lead), ("x_thread", x_thread))
        if not value
    ]
    fallback_used = bool(missing_tags)
    validation_warnings = _validate_report_against_data(terminal_report, data) if terminal_report else []

    return {
        "terminal_report": terminal_report or _fallback_terminal_report(data, brief, analytics),
        "x_lead": x_lead or _fallback_x_lead(data, analytics),
        "x_thread": x_thread or _fallback_x_thread(data, analytics),
        "raw": normalized_content.strip(),
        "fallback_used": fallback_used,
        "fallback_reason": "missing_tag" if fallback_used else None,
        "missing_tags": missing_tags,
        "validation_warnings": validation_warnings,
    }


def normalize_report_payload(report, *, data: dict, brief: dict | None, analytics: dict) -> dict:
    """Tek rapor normalize fonksiyonu (K11). UI ve notify yalnızca bunu kullanır.

    - Bayraklar (``fallback_used``, ``fallback_reason``, ``missing_tags``, ``validation_warnings``) korunur.
    - Eksik bölüm şablonla doldurulur ve ``fallback_used`` işaretlenir (sessiz fallback yok, SA-03).
    - Şablon başlığı yalnızca terminal raporunun kendisi şablonsa eklenir; gerçek AI metnine eklenmez.
    """
    brief = brief or {}
    if not isinstance(report, dict):
        return {
            "terminal_report": f"{FALLBACK_HEADER}\n\n{_fallback_terminal_report(data, brief, analytics)}",
            "x_lead": _fallback_x_lead(data, analytics),
            "x_thread": _fallback_x_thread(data, analytics),
            "raw": str(report or "").strip(),
            "fallback_used": True,
            "fallback_reason": "ai_error",
            "missing_tags": ["terminal_report", "x_lead", "x_thread"],
            "validation_warnings": [],
        }

    missing = [str(tag) for tag in (report.get("missing_tags") or [])]
    sections = {}
    for tag, builder in (
        ("terminal_report", lambda: _fallback_terminal_report(data, brief, analytics)),
        ("x_lead", lambda: _fallback_x_lead(data, analytics)),
        ("x_thread", lambda: _fallback_x_thread(data, analytics)),
    ):
        text = str(report.get(tag) or "").strip()
        if not text:
            text = builder()
            if tag not in missing:
                missing.append(tag)
        sections[tag] = text

    fallback_used = bool(report.get("fallback_used")) or bool(missing)
    terminal = sections["terminal_report"]
    if "terminal_report" in missing and FALLBACK_HEADER not in terminal:
        terminal = f"{FALLBACK_HEADER}\n\n{terminal}"
    return {
        "terminal_report": terminal,
        "x_lead": sections["x_lead"],
        "x_thread": sections["x_thread"],
        "raw": str(report.get("raw") or "").strip(),
        "fallback_used": fallback_used,
        "fallback_reason": report.get("fallback_reason") or ("missing_tag" if fallback_used else None),
        "missing_tags": missing,
        "validation_warnings": [str(w) for w in (report.get("validation_warnings") or [])],
    }


_ETF_POSITIVE_WORDS = ("giris", "giriş", "pozitif", "inflow", "destek")
_ETF_NEGATIVE_WORDS = ("cikis", "çıkış", "negatif", "outflow", "baski", "baskı")


def _validate_report_against_data(report: str, data: dict) -> list[str]:
    """Hafif cikti dogrulamasi: ETF cumlelerinin yonu veriyle celisiyor mu?"""
    warnings: list[str] = []
    flow = etf_flow_if_fresh(data)
    if flow is None or flow == 0:
        return warnings
    etf_sentences = [s.lower() for s in re.split(r"(?<=[.!?])\s+", report or "") if "etf" in s.lower()]
    for sentence in etf_sentences:
        has_pos = any(word in sentence for word in _ETF_POSITIVE_WORDS)
        has_neg = any(word in sentence for word in _ETF_NEGATIVE_WORDS)
        if flow < 0 and has_pos and not has_neg:
            warnings.append("AI raporu ETF akisini pozitif anlatiyor, veri negatif.")
            break
        if flow > 0 and has_neg and not has_pos:
            warnings.append("AI raporu ETF akisini negatif anlatiyor, veri pozitif.")
            break
    return warnings


def generate_strategy_report(
    client: OpenAI,
    data: dict,
    *args,
    brief: dict | None = None,
    analytics: dict | None = None,
    alerts: list[dict] | None = None,
    health_summary: dict | None = None,
    model: str = "google/gemini-2.5-flash",
    depth: str = "Orta",
) -> dict:
    if args:
        remaining = list(args)
        if remaining and isinstance(remaining[0], dict):
            brief = remaining.pop(0)
        if remaining and isinstance(remaining[0], dict):
            analytics = remaining.pop(0)
        if remaining and isinstance(remaining[0], list):
            alerts = remaining.pop(0)
        if remaining and isinstance(remaining[0], dict):
            health_summary = remaining.pop(0)
        if remaining and isinstance(remaining[0], str):
            model = remaining.pop(0)
        if remaining and isinstance(remaining[0], str):
            depth = remaining.pop(0)

    brief = brief or {}
    analytics = analytics or {}
    alerts = alerts or []
    health_summary = health_summary or {}

    prompt = build_strategy_report_prompt(
        data,
        brief=brief,
        analytics=analytics,
        alerts=alerts,
        health_summary=health_summary,
        depth=depth,
    )
    response = client.chat.completions.create(
        model=model,
        messages=[
            {
                "role": "system",
                "content": "You are a macro-crypto bulletin writer. Follow the requested tags exactly and avoid extra prefacing text.",
            },
            {"role": "user", "content": prompt},
        ],
        max_tokens=8000,
    )
    content = _normalize_content(response.choices[0].message.content)
    return _parse_report_payload(content, data, brief, analytics)
