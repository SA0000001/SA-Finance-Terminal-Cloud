from __future__ import annotations

import logging
import os
import re
import threading
import time
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

import requests
from requests.adapters import HTTPAdapter

# Retry ayarları (P13, Faz 7)
_RETRY_COUNT = 3  # toplam deneme sayısı (üst sınır; süre bütçesi daha önce keser)
_RETRY_BACKOFF = [1, 3]  # 1. retry öncesi 1s, 2. retry öncesi 3s bekle
# 429 retry edilmez: sunucu "yavaşla" diyor; tekrar denemek sınırı uzatır (P13).
_RETRYABLE_STATUS = {500, 502, 503, 504}
# Çağrı başına toplam süre bütçesi: zaman aşımı + bu pay (sn). Hızlı hatalar (5xx, bağlantı) bekleme ile
# yeniden denenir; zaman aşımına düşen istek ikinci kez tam süre beklemez (P13, O-22).
RETRY_BUDGET_SLACK_SECONDS = 5.0
# Retry-After başlığı en fazla bu kadar dikkate alınır (sn); başlık yoksa varsayılan soğuma.
MAX_COOLDOWN_SECONDS = 600.0
DEFAULT_429_COOLDOWN_SECONDS = 60.0

# Test edilebilir saat ve bekleme (hızlandırılmış saat testleri bunları değiştirir).
_sleep = time.sleep
_monotonic = time.monotonic

_SESSION: requests.Session | None = None
_SESSION_LOCK = threading.Lock()
_COOLDOWNS: dict[str, float] = {}
_COOLDOWN_LOCK = threading.Lock()

LOGGER = logging.getLogger("sa_finance_terminal.data")
if not LOGGER.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    LOGGER.addHandler(handler)
LOGGER.setLevel(logging.INFO)


@dataclass
class FetchResponse:
    payload: object
    latency_ms: float


class FetchError(RuntimeError):
    def __init__(self, source: str, message: str, latency_ms: float | None = None):
        super().__init__(message)
        self.source = source
        self.latency_ms = latency_ms


# SA-48: requests.HTTPError mesajı tam URL'yi (ve dolayısıyla api_key gibi sorgu parametrelerini) içerir.
_SECRET_QUERY_RE = re.compile(r"([?&](?:api_key|apikey|token|access_token|key|secret)=)[^&\s'\"]+", re.IGNORECASE)
# Telegram bot token'ı (<sayı>:<harf/rakam/-/_>) URL yolunda taşınır: /bot<token>/sendMessage —
# istisna metinlerine sızar. Token biçimine bağlı desen "/botanik" gibi sözcüklere dokunmaz.
_TELEGRAM_BOT_PATH_RE = re.compile(r"(/bot)\d+:[A-Za-z0-9_-]+", re.IGNORECASE)


def redact_secrets(value) -> str:
    """Log, hata ve bildirim metinlerindeki gizli sorgu parametrelerini ve bot token'larını maskeler."""
    text = _SECRET_QUERY_RE.sub(r"\1[redacted]", str(value))
    return _TELEGRAM_BOT_PATH_RE.sub(r"\1[redacted]", text)


def _with_provider_auth(url: str, headers: dict | None) -> dict | None:
    """r.jina.ai için JINA_API_KEY varsa Authorization ekler.

    Anahtarsız Jina istekleri en düşük güven havuzunda; Streamlit Cloud'un paylaşılan
    IP'lerinde hızla 429 alıyor. Ücretsiz anahtar (jina.ai) limiti ciddi biçimde yükseltir.
    """
    api_key = os.getenv("JINA_API_KEY", "").strip()
    if not api_key or "r.jina.ai" not in url:
        return headers
    merged = dict(headers or {})
    merged.setdefault("Authorization", f"Bearer {api_key}")
    return merged


def _latency_ms(start_time: float) -> float:
    return (time.perf_counter() - start_time) * 1000


def get_session() -> requests.Session:
    """Süreç genelinde paylaşılan oturum (bağlantı havuzu; Faz 7). Ortam proxy değişkenleri yok sayılır."""
    global _SESSION
    with _SESSION_LOCK:
        if _SESSION is None:
            session = requests.Session()
            session.trust_env = False
            adapter = HTTPAdapter(pool_connections=16, pool_maxsize=32)
            session.mount("https://", adapter)
            session.mount("http://", adapter)
            _SESSION = session
        return _SESSION


def _host(url: str) -> str:
    return urlsplit(url).netloc.lower()


def reset_host_cooldowns() -> None:
    with _COOLDOWN_LOCK:
        _COOLDOWNS.clear()


def _retry_after_seconds(response) -> float:
    raw = (getattr(response, "headers", None) or {}).get("Retry-After")
    if raw is None:
        return DEFAULT_429_COOLDOWN_SECONDS
    try:
        seconds = float(str(raw).strip())
    except ValueError:
        try:
            seconds = parsedate_to_datetime(str(raw)).timestamp() - time.time()
        except (TypeError, ValueError, OverflowError):
            return DEFAULT_429_COOLDOWN_SECONDS
    return max(0.0, min(MAX_COOLDOWN_SECONDS, seconds))


def _cooldown_remaining(host: str) -> float:
    with _COOLDOWN_LOCK:
        until = _COOLDOWNS.get(host)
    if until is None:
        return 0.0
    return max(0.0, until - _monotonic())


def _start_cooldown(host: str, seconds: float) -> None:
    if seconds <= 0:
        return
    with _COOLDOWN_LOCK:
        _COOLDOWNS[host] = max(_COOLDOWNS.get(host, 0.0), _monotonic() + seconds)


def _fetch(
    source: str,
    url: str,
    *,
    timeout: float,
    headers: dict | None,
    parse,
    budget_seconds: float | None,
) -> FetchResponse:
    """Ortak GET döngüsü: sınırlı retry, çağrı başına süre bütçesi, 429'da retry yok (P13)."""
    host = _host(url)
    started = time.perf_counter()
    remaining = _cooldown_remaining(host)
    if remaining > 0:
        message = f"{host} Retry-After soğuması sürüyor ({remaining:.0f} sn kaldı); istek gönderilmedi"
        LOGGER.warning("%s %s", source, message)
        raise FetchError(source, redact_secrets(message), _latency_ms(started))

    budget = float(timeout) + RETRY_BUDGET_SLACK_SECONDS if budget_seconds is None else budget_seconds
    budget = max(budget, float(timeout))  # ilk deneme her zaman tam zaman aşımını kullanabilir
    deadline = _monotonic() + budget
    session = get_session()
    last_exc: Exception | None = None
    attempts = 0

    for attempt in range(_RETRY_COUNT):
        if attempt > 0:
            wait = _RETRY_BACKOFF[min(attempt - 1, len(_RETRY_BACKOFF) - 1)]
            if _monotonic() + wait + float(timeout) > deadline:
                LOGGER.info("%s retry atlandı: süre bütçesi (%.0f sn) yetmiyor", source, budget)
                break
            LOGGER.info("%s retry %d/%d after %ds", source, attempt, _RETRY_COUNT - 1, wait)
            _sleep(wait)
        attempts += 1
        try:
            response = session.get(url, headers=headers or None, timeout=timeout)
            if response.status_code == 429:
                cooldown = _retry_after_seconds(response)
                _start_cooldown(host, cooldown)
                LOGGER.warning("%s HTTP 429; retry yok, %s için %.0f sn soğuma", source, host, cooldown)
                last_exc = requests.HTTPError(f"HTTP 429 Too Many Requests (Retry-After {cooldown:.0f} sn)")
                break
            if response.status_code in _RETRYABLE_STATUS:
                LOGGER.warning("%s HTTP %d (attempt %d)", source, response.status_code, attempt + 1)
                last_exc = requests.HTTPError(f"HTTP {response.status_code}", response=response)
                continue
            response.raise_for_status()
            payload = parse(response)
            if attempt > 0:
                LOGGER.info("%s succeeded on attempt %d", source, attempt + 1)
            return FetchResponse(payload=payload, latency_ms=_latency_ms(started))
        except requests.Timeout as exc:
            LOGGER.warning("%s timed out (attempt %d)", source, attempt + 1)
            last_exc = exc
        except requests.HTTPError as exc:
            LOGGER.warning("%s HTTP error (attempt %d): %s", source, attempt + 1, redact_secrets(exc))
            last_exc = exc
            break  # 404 gibi kalıcı hatalar için retry yapma
        except requests.ConnectionError as exc:
            LOGGER.warning("%s connection error (attempt %d): %s", source, attempt + 1, redact_secrets(exc))
            last_exc = exc
        except requests.RequestException as exc:
            LOGGER.warning("%s request error (attempt %d): %s", source, attempt + 1, redact_secrets(exc))
            last_exc = exc
            break
        except ValueError as exc:
            LOGGER.warning("%s invalid JSON (attempt %d): %s", source, attempt + 1, redact_secrets(exc))
            raise FetchError(source, redact_secrets(f"Invalid JSON: {exc}"), _latency_ms(started)) from None

    latency = _latency_ms(started)
    LOGGER.error("%s failed after %d attempt(s) (%.0f ms)", source, attempts, latency)
    raise FetchError(source, redact_secrets(f"Failed after {attempts} attempt(s): {last_exc}"), latency) from None


def safe_fetch_json(
    source: str,
    url: str,
    *,
    timeout: float = 10,
    headers: dict | None = None,
    budget_seconds: float | None = None,
) -> FetchResponse:
    return _fetch(
        source,
        url,
        timeout=timeout,
        headers=_with_provider_auth(url, headers),
        parse=lambda response: response.json(),
        budget_seconds=budget_seconds,
    )


def safe_fetch_text(
    source: str,
    url: str,
    *,
    timeout: float = 10,
    headers: dict | None = None,
    accept: str | None = None,
    budget_seconds: float | None = None,
) -> FetchResponse:
    request_headers = dict(_with_provider_auth(url, headers) or {})
    if accept:
        request_headers["Accept"] = accept
    return _fetch(
        source,
        url,
        timeout=timeout,
        headers=request_headers,
        parse=lambda response: response.text,
        budget_seconds=budget_seconds,
    )
