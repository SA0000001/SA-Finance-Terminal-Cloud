import math
import re

# SA-34: Unicode eksi (U+2212), en dash (U+2013) ve em dash (U+2014) işaret olarak kabul edilir.
_MINUS_CHARS = ("−", "–", "—", "﹣", "－")
_SCIENTIFIC_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)[eE][+-]?\d+$")
_PLACEHOLDERS = {"", "-", "—", "–", "n/a", "na", "none", "null", "nan", "inf", "-inf", "+inf"}


def _normalize_minus(text: str) -> str:
    for char in _MINUS_CHARS:
        text = text.replace(char, "-")
    return text


def parse_number(value):
    """Biçimlendirilmiş metni float'a çevirir; çevrilemeyen veya sonlu olmayan değerler için None.

    Desteklenenler: "%0.0100", "+180.0M $", "$2.40T", "(120.5)" → -120.5, "−12.5" (Unicode eksi),
    "1,234" (binlik), "7,25" ve "0,123" (Türkçe ondalık), "1.234,56", "1e-05" (bilimsel gösterim).
    SA-16: NaN / inf → None.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        return number if math.isfinite(number) else None

    raw_text = _normalize_minus(str(value).strip())
    if raw_text.lower() in _PLACEHOLDERS:
        return None

    negative_by_parens = raw_text.startswith("(") and raw_text.endswith(")")

    # Bilimsel gösterim (birim/simge olmadan)
    compact = raw_text.strip("()").replace(" ", "").lstrip("%$").rstrip("%")
    if _SCIENTIFIC_RE.match(compact):
        number = float(compact)
        if not math.isfinite(number):
            return None
        return -abs(number) if negative_by_parens else number

    cleaned = re.sub(r"[^0-9,.\-+]", "", raw_text)
    if not cleaned or not re.search(r"\d", cleaned):
        return None

    # İşaret yalnızca başta anlamlıdır ("1,234-" gibi kalıntıları temizle)
    sign = ""
    if cleaned[0] in "+-":
        sign, cleaned = cleaned[0], cleaned[1:]
    cleaned = cleaned.replace("+", "").replace("-", "")

    if "," in cleaned and "." in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif cleaned.count(",") == 1 and cleaned.count(".") == 0:
        integer_part, fraction_part = cleaned.split(",")
        if len(fraction_part) == 3 and integer_part not in ("", "0"):
            # "23,450" veya "1,234" — binlik ayırıcı
            cleaned = integer_part + fraction_part
        else:
            # "7,25" veya "0,123" — Türkçe ondalık ayırıcı
            cleaned = f"{integer_part or '0'}.{fraction_part}"
    elif cleaned.count(".") > 1 and "," not in cleaned:
        # "1.234.567" — Avrupa binlik ayırıcı
        cleaned = cleaned.replace(".", "")
    else:
        cleaned = cleaned.replace(",", "")

    try:
        number = float(sign + cleaned)
    except ValueError:
        return None
    if not math.isfinite(number):
        return None
    return -abs(number) if negative_by_parens else number
