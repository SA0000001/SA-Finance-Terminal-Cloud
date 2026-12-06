from __future__ import annotations

import logging
import os
import re
import time
from dataclasses import dataclass

import requests

# Retry ayarları
_RETRY_COUNT = 3  # toplam deneme sayısı
_RETRY_BACKOFF = [1, 3]  # 1. retry öncesi 1s, 2. retry öncesi 3s bekle
_RETRYABLE_STATUS = {429, 500, 502, 503, 504}  # retry yapılacak HTTP kodları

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


def redact_secrets(value) -> str:
    """Log ve hata metinlerindeki gizli sorgu parametrelerini maskeler."""
    return _SECRET_QUERY_RE.sub(r"\1[redacted]", str(value))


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


def safe_fetch_json(source: str, url: str, *, timeout: int = 10, headers: dict | None = None) -> FetchResponse:
    session = requests.Session()
    session.trust_env = False
    headers = _with_provider_auth(url, headers)
    started = time.perf_counter()
    last_exc: Exception | None = None

    for attempt in range(_RETRY_COUNT):
        if attempt > 0:
            wait = _RETRY_BACKOFF[min(attempt - 1, len(_RETRY_BACKOFF) - 1)]
            LOGGER.info("%s retry %d/%d after %ds", source, attempt, _RETRY_COUNT - 1, wait)
            time.sleep(wait)
        try:
            response = session.get(url, headers=headers, timeout=timeout)
            if response.status_code in _RETRYABLE_STATUS and attempt < _RETRY_COUNT - 1:
                LOGGER.warning("%s HTTP %d, will retry", source, response.status_code)
                last_exc = requests.HTTPError(response=response)
                continue
            response.raise_for_status()
            payload = response.json()
            if attempt > 0:
                LOGGER.info("%s succeeded on attempt %d", source, attempt + 1)
            return FetchResponse(payload=payload, latency_ms=_latency_ms(started))
        except requests.Timeout as exc:
            LOGGER.warning("%s timed out (attempt %d)", source, attempt + 1)
            last_exc = exc
        except requests.HTTPError as exc:
            LOGGER.warning("%s HTTP error (attempt %d): %s", source, attempt + 1, redact_secrets(exc))
            last_exc = exc
            if exc.response is not None and exc.response.status_code not in _RETRYABLE_STATUS:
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

    session.close()
    latency = _latency_ms(started)
    LOGGER.error("%s failed after %d attempts (%.0f ms)", source, _RETRY_COUNT, latency)
    raise FetchError(source, redact_secrets(f"Failed after {_RETRY_COUNT} attempts: {last_exc}"), latency) from None


def safe_fetch_text(
    source: str, url: str, *, timeout: int = 10, headers: dict | None = None, accept: str | None = None
) -> FetchResponse:
    session = requests.Session()
    session.trust_env = False
    request_headers = dict(_with_provider_auth(url, headers) or {})
    if accept:
        request_headers["Accept"] = accept

    started = time.perf_counter()
    last_exc: Exception | None = None

    for attempt in range(_RETRY_COUNT):
        if attempt > 0:
            wait = _RETRY_BACKOFF[min(attempt - 1, len(_RETRY_BACKOFF) - 1)]
            LOGGER.info("%s retry %d/%d after %ds", source, attempt, _RETRY_COUNT - 1, wait)
            time.sleep(wait)
        try:
            response = session.get(url, headers=request_headers or None, timeout=timeout)
            if response.status_code in _RETRYABLE_STATUS and attempt < _RETRY_COUNT - 1:
                LOGGER.warning("%s HTTP %d, will retry", source, response.status_code)
                last_exc = requests.HTTPError(response=response)
                continue
            response.raise_for_status()
            if attempt > 0:
                LOGGER.info("%s succeeded on attempt %d", source, attempt + 1)
            return FetchResponse(payload=response.text, latency_ms=_latency_ms(started))
        except requests.Timeout as exc:
            LOGGER.warning("%s timed out (attempt %d)", source, attempt + 1)
            last_exc = exc
        except requests.HTTPError as exc:
            LOGGER.warning("%s HTTP error (attempt %d): %s", source, attempt + 1, redact_secrets(exc))
            last_exc = exc
            if exc.response is not None and exc.response.status_code not in _RETRYABLE_STATUS:
                break
        except requests.ConnectionError as exc:
            LOGGER.warning("%s connection error (attempt %d): %s", source, attempt + 1, redact_secrets(exc))
            last_exc = exc
        except requests.RequestException as exc:
            LOGGER.warning("%s request error (attempt %d): %s", source, attempt + 1, redact_secrets(exc))
            last_exc = exc
            break

    session.close()
    latency = _latency_ms(started)
    LOGGER.error("%s failed after %d attempts (%.0f ms)", source, _RETRY_COUNT, latency)
    raise FetchError(source, redact_secrets(f"Failed after {_RETRY_COUNT} attempts: {last_exc}"), latency) from None
