"""Birincil veri kaynağı → yedek kaynak eşlemesi (tek doğruluk kaynağı).

Birincil kaynak düşüp yedeği veriyi getirdiyse bu bir "arıza" değil, "yedekten geldi"
durumudur. Sağlık barı, kenar çubuğu, veri kalitesi bandı ve doğrulama uyarıları aynı
kuralı buradan okur; böylece ekranda farklı yerlerde farklı sayılar görünmez.

Saf fonksiyonlar; Streamlit veya ağ çağrısı yok.
"""

from __future__ import annotations

SOURCE_FALLBACKS: dict[str, tuple[str, ...]] = {
    # K7: sağlık adları çağrı yolu başına benzersiz; başka yolun başarısı bu yolun hatasını örtmez.
    # P5: Market Cap yedeği yalnızca aynı tanımı (TOTAL/TOTAL2/TOTAL3/OTHERS) üreten CoinGecko yoludur.
    "TradingView Market Cap": ("CoinGecko Global (mcap)",),
    "TradingView USDT.D": ("CoinGecko Global (usdt)", "Coinpaprika USDT"),
    "TradingView Indices": ("yFinance Indices (fallback)",),
    "TradingView Commodities": ("yFinance Commodities (fallback)",),
    "TradingView FX": ("yFinance FX (fallback)",),
    "CoinDesk News": ("CryptoCompare News", "Cointelegraph News"),
    "CryptoCompare News": ("CoinDesk News", "Cointelegraph News"),
    "Cointelegraph News": ("CoinDesk News", "CryptoCompare News"),
}


def covering_fallback(source: str, health_state: dict) -> str | None:
    """Başarısız `source` için veriyi getiren ilk yedek kaynağın adı; yoksa None."""
    for fallback in SOURCE_FALLBACKS.get(source, ()):
        entry = (health_state or {}).get(fallback) or {}
        if entry.get("ok") and not entry.get("stale"):
            return fallback
    return None


def split_failures(health_state: dict) -> tuple[list[str], dict[str, str]]:
    """(gerçek arızalar, {yedeğe düşen kaynak: yedek}) döndürür."""
    failed: list[str] = []
    covered: dict[str, str] = {}
    for source in sorted(health_state or {}):
        entry = health_state[source] or {}
        if entry.get("ok"):
            continue
        fallback = covering_fallback(source, health_state)
        if fallback:
            covered[source] = fallback
        else:
            failed.append(source)
    return failed, covered
