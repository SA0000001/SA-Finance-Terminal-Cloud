"""Uygulama parola kapısı ve ücretli çağrılar için hız sınırı (plan D1 / K2 / P10).

Uygulama şimdilik tek kullanıcılıdır, ama Streamlit Cloud URL'sini bilen herkes erişebilir.
Bu yüzden uygulamanın tamamı tek bir parolanın (``APP_PASSWORD``) arkasındadır:
parola doğrulanmadan hiçbir veri çekilmez ve hiçbir ekran render edilmez.
Parola tanımlı değilse uygulama açılmaz (güvenli varsayılan).
"""

from __future__ import annotations

import hmac
import logging
import os
import threading
import time
from collections import deque
from typing import Callable, TypeVar

import streamlit as st

LOGGER = logging.getLogger("sa_finance_terminal.auth")

SECRET_NAME = "APP_PASSWORD"
SESSION_KEY = "sa_authenticated"
PASSWORD_LABEL = "Parola"
WRONG_PASSWORD_MESSAGE = "Parola hatalı."
NOT_CONFIGURED_MESSAGE = "Uygulama yapılandırılmamış: APP_PASSWORD tanımlı değil."

LLM_MAX_CALLS_PER_HOUR = 6

T = TypeVar("T")


def get_configured_password() -> str:
    """Parolayı önce Streamlit secrets'tan, sonra ortam değişkeninden okur. Boşluk = tanımsız."""
    value = ""
    try:
        value = str(st.secrets.get(SECRET_NAME, "") or "")
    except Exception:  # secrets.toml yoksa Streamlit istisna fırlatır
        value = ""
    if not value.strip():
        value = os.getenv(SECRET_NAME, "") or ""
    return value if value.strip() else ""


def check_password(candidate: str, expected: str) -> bool:
    """Sabit zamanlı karşılaştırma; boş parola hiçbir zaman eşleşmez."""
    if not candidate or not expected:
        return False
    return hmac.compare_digest(candidate.encode("utf-8"), expected.encode("utf-8"))


def require_password() -> None:
    """Oturum doğrulanmadıysa parola ister ve script'i durdurur.

    ``app.py`` içinde ``st.set_page_config`` sonrasında, veri çeken her koddan önce çağrılır.
    """
    if st.session_state.get(SESSION_KEY) is True:
        return

    expected = get_configured_password()
    if not expected:
        st.error(NOT_CONFIGURED_MESSAGE)
        st.caption("Streamlit Cloud → App settings → Secrets bölümüne APP_PASSWORD ekleyin.")
        st.stop()

    candidate = st.text_input(PASSWORD_LABEL, type="password", key="sa_password_input")
    if candidate:
        if check_password(candidate, expected):
            st.session_state[SESSION_KEY] = True
            st.rerun()
        LOGGER.warning("Hatalı parola denemesi.")
        st.error(WRONG_PASSWORD_MESSAGE)
    st.stop()


class RateLimitExceeded(RuntimeError):
    """Pencere içindeki çağrı hakkı doldu."""


class RateLimiter:
    """Kayan pencereli, iş parçacığı güvenli çağrı sayacı."""

    def __init__(self, max_calls: int, window_seconds: float, clock: Callable[[], float] = time.monotonic):
        self.max_calls = max_calls
        self.window_seconds = window_seconds
        self._clock = clock
        self._calls: deque[float] = deque()
        self._lock = threading.Lock()

    def try_acquire(self) -> bool:
        with self._lock:
            now = self._clock()
            while self._calls and now - self._calls[0] >= self.window_seconds:
                self._calls.popleft()
            if len(self._calls) >= self.max_calls:
                return False
            self._calls.append(now)
            return True

    def remaining(self) -> int:
        with self._lock:
            now = self._clock()
            active = sum(1 for ts in self._calls if now - ts < self.window_seconds)
            return max(0, self.max_calls - active)


def run_rate_limited(limiter: RateLimiter, fn: Callable[[], T]) -> T:
    """Hak varsa ``fn``'i çağırır; yoksa çağırmadan ``RateLimitExceeded`` fırlatır.

    Hata veren çağrı da maliyet doğurmuş olabileceği için hak iade edilmez.
    """
    if not limiter.try_acquire():
        raise RateLimitExceeded(f"Saatlik AI çağrı sınırı ({limiter.max_calls}) doldu.")
    return fn()


@st.cache_resource
def get_llm_limiter() -> RateLimiter:
    """Süreç genelinde tek LLM sayacı (tüm oturumlar ortak)."""
    return RateLimiter(max_calls=LLM_MAX_CALLS_PER_HOUR, window_seconds=3600)
