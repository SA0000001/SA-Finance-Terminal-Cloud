"""Tek biçimlendirici (plan K10, P1/P16/P17).

Eksik veri her çıktıda aynı yer tutucuyla ("—") gösterilir. Kullanılamaz bir skor sayı olarak
basılmaz. Eski kod yolu "-" ya da "N/A" üretebildiği için bunlar eksik değer olarak tanınır;
ancak "-3.20%" gibi negatif bir değer hiçbir zaman eksik sayılmaz.

Bu modül saf hesap katmanındadır (services/ui import etmez).
"""

from __future__ import annotations

import math

PLACEHOLDER = "—"
UNAVAILABLE_LABEL = "Veri yok"
ESTIMATED_SUFFIX = "(tahmini)"
# Eski kaynaklardan gelebilecek yer tutucular; yalnızca değerin TAMAMI buysa eksik sayılır.
LEGACY_PLACEHOLDERS = frozenset({"", "-", "—", "–", "N/A", "n/a", "NA", "None", "nan", "NaN"})


def is_missing(value) -> bool:
    """None, NaN, boş metin ve tek başına yer tutucu metinler eksiktir. 0 ve negatif değerler değildir."""
    if value is None:
        return True
    if isinstance(value, bool):
        return False
    if isinstance(value, float):
        return math.isnan(value)
    if isinstance(value, str):
        return value.strip() in LEGACY_PLACEHOLDERS
    if isinstance(value, (list, tuple, dict, set)):
        return len(value) == 0
    return False


def fmt_value(value, fallback: str = PLACEHOLDER) -> str:
    """Değeri metne çevirir; eksikse tek yer tutucu."""
    return fallback if is_missing(value) else str(value)


def fmt_score(value, available: bool | None = True, *, suffix: str = "/100") -> str:
    """Skoru "57/100" biçiminde verir. Kullanılamaz ya da eksikse "—"."""
    if available is False or is_missing(value):
        return PLACEHOLDER
    try:
        number = float(value)
    except (TypeError, ValueError):
        return PLACEHOLDER
    if math.isnan(number):
        return PLACEHOLDER
    return f"{int(round(number))}{suffix}"


def score_of(block: dict | None):
    """Bir skor bloğunun (faktör, MQS bileşeni, bölge...) skoru; kullanılamıyorsa None."""
    if not block or block.get("available") is False:
        return None
    value = block.get("score")
    return None if is_missing(value) else value


def fmt_block_score(block: dict | None, *, suffix: str = "/100") -> str:
    """Blok kullanılabilirse skoru, değilse "—" basar."""
    return fmt_score(score_of(block), suffix=suffix)


def fmt_estimated(value) -> str:
    """Tahmini (vekil) değer gösterimi: "≈ <değer> (tahmini)"."""
    if is_missing(value):
        return PLACEHOLDER
    return f"≈ {value} {ESTIMATED_SUFFIX}"


def bar_width(block: dict | None) -> int:
    """İlerleme çubuğu genişliği (%). Kullanılamaz blok için 0; sahte orta değer (50) yok."""
    value = score_of(block)
    if value is None:
        return 0
    try:
        return max(0, min(100, int(round(float(value)))))
    except (TypeError, ValueError):
        return 0


# ── Risk yönlü renk (Faz 7, O-19, P16/P17) ───────────────────────────────────
# Yükselişi risk iştahına KARŞI olan metrikler: bunlarda artış kırmızı, düşüş yeşil gösterilir.
# Diğer metriklerde artış yeşildir. Anahtarlar "_C" son eki olmadan da eşleşir.
RISK_UP_IS_ADVERSE = frozenset({"DXY", "VIX", "US10Y", "MOVE", "USDT_D", "STABLE_C_D", "Stable_C_D"})
RISK_COLOR_LEGEND = "Renkler risk yönlü: yeşil risk iştahını destekler (ör. DXY/VIX düşüşü), kırmızı baskılar."


def _base_key(key: str | None) -> str:
    text = str(key or "")
    return text[:-2] if text.endswith("_C") else text


def delta_tone(delta, *, key: str | None = None) -> str:
    """Değişim için ton: "pos" (risk iştahına olumlu), "neg" (olumsuz) veya "neu" (sıfır/eksik)."""
    from domain.parsers import parse_number

    if is_missing(delta):
        return "neu"
    number = parse_number(delta)
    if number is None or number == 0:
        return "neu"
    favourable = number > 0
    if _base_key(key) in RISK_UP_IS_ADVERSE:
        favourable = not favourable
    return "pos" if favourable else "neg"


# ── Hash rate birimi (Faz 7, P-2) ────────────────────────────────────────────
# Coin Metrics Community "HashRate" belgelenen birimi TH/s'dir. Kaynak birimi değişirse ekranda
# "0.00 EH/s" gibi sahte bir değer görünmemesi için büyüklükten birim çözülür; makul aralık
# dışındaki değer eksik sayılır (P1).
def hashrate_ehs(value) -> float | None:
    """Ham hash rate değerini EH/s'ye çevirir (H/s, TH/s veya EH/s girdisi); çözülemezse None."""
    from domain.parsers import parse_number

    number = parse_number(value)
    if number is None or number <= 0:
        return None
    if number >= 1e15:  # H/s
        return number / 1e18
    if number >= 1e5:  # TH/s
        return number / 1e6
    if number >= 1:  # zaten EH/s
        return number
    return None
