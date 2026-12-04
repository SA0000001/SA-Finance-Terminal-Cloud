"""
SA Finance Alpha Terminal — Manuel On-Chain Veri Deposu
=======================================================
CryptoQuant / Glassnode gibi kaynaklardan manuel girilen günlük
on-chain değerlerini kalıcı olarak GitHub'a kaydeder.

Depolama Katmanları (öncelik sırasıyla):
  1. st.session_state  — aynı session içinde hızlı erişim (cache)
  2. GitHub API        — kalıcı depo; restart/redeploy'dan etkilenmez
  3. /tmp dosyası      — GitHub erişimi yoksa geçici fallback

Gerekli environment variables (Streamlit Cloud → App Settings → Secrets):
  GITHUB_TOKEN   : GitHub Personal Access Token (repo scope yeterli)
  GITHUB_REPO    : "kullaniciadi/repo-adi"  (örn. "serhat/sa-finance-terminal")
  GITHUB_BRANCH  : branch adı (varsayılan: "main")
"""
from __future__ import annotations

import base64
import json
import math
import os
from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional

import streamlit as st

try:
    import requests as _requests
    _REQUESTS_OK = True
except ImportError:
    _REQUESTS_OK = False

# ── Yapılandırma ──────────────────────────────────────────────────────────────
_GITHUB_TOKEN  = os.getenv("GITHUB_TOKEN", "").strip()
_GITHUB_REPO   = os.getenv("GITHUB_REPO", "").strip()    # "user/repo"
_GITHUB_BRANCH = os.getenv("GITHUB_BRANCH", "main").strip()
_GITHUB_PATH   = "data/onchain_manual_entries.json"       # repo içindeki yol

_GITHUB_ENABLED = bool(_GITHUB_TOKEN and _GITHUB_REPO and _REQUESTS_OK)

# Fallback /tmp
_TMP_FILE = Path("/tmp/sa_onchain_manual/manual_entries.json")
_SS_KEY   = "onchain_manual_store"
_SS_SHA   = "onchain_manual_sha"   # GitHub blob SHA (update için gerekli)

# Boş template
METRIC_KEYS: list[str] = [
    "nupl",
    "sopr",
    "mvrv",
    "mvrv_z_score",
    "lth_cost_basis",
    "sth_cost_basis",
    "realized_price",
    "sth_rpl",
    "exchange_netflow",
    "exchange_reserve",
    "funding_rate",
    "open_interest",
    "long_liquidations",
    "short_liquidations",
    "coinbase_premium",
    "etf_flow_cumulative",
    "notes",
]

METRIC_LABELS: dict[str, str] = {
    "nupl":                "NUPL",
    "sopr":                "SOPR",
    "mvrv":                "MVRV Ratio",
    "mvrv_z_score":        "MVRV Ratio Z-Score",
    "lth_cost_basis":      "BTC Cost Basis — LTH Realized Price (USD)",
    "sth_cost_basis":      "BTC Cost Basis — STH Realized Price (USD)",
    "realized_price":      "Realized Price (USD)",
    "sth_rpl":             "STH Holder Realized P&L (%)",
    "exchange_netflow":    "Exchange Netflow — All Exchanges (BTC)",
    "exchange_reserve":    "Exchange Reserve — All Exchanges (USD milyon)",
    "funding_rate":        "Funding Rates — All Exchanges (%)",
    "open_interest":       "Open Interest — All Exchanges (USD milyar)",
    "long_liquidations":   "Bitcoin Futures Long Liquidations (USD milyon)",
    "short_liquidations":  "Bitcoin Futures Short Liquidations (USD milyon)",
    "coinbase_premium":    "Coinbase Premium Index",
    "etf_flow_cumulative": "Cumulative ETF Flow (USD milyar)",
    "notes":               "Not",
}

METRIC_HELP: dict[str, str] = {
    "nupl":                "0 altı: loss zone · 0–0.25: hope · 0.25–0.5: belief · 0.5–0.75: euphoria · 0.75+: greed",
    "sopr":                "1 altı: ortalama zararla satış · 1 üstü: kârlı satış · 1'de desteklenme bullish",
    "mvrv":                "1 altı: ucuz · 1.2–2.4: yapıcı · 2.4–3.0: dikkat · 3.0+: pahalı/aşırı ısınma",
    "mvrv_z_score":        "0 altı: zayıf/dip · 1–4: sağlıklı · 4–6: dikkat · 6+: tepe riski · 7+: aşırı ısınma",
    "lth_cost_basis":      "Long-Term Holder (155+ gün) ortalama alış fiyatı — fiyat üstünde olması yapısal pozitif",
    "sth_cost_basis":      "Short-Term Holder (<155 gün) ortalama alış fiyatı — fiyat altındaysa STH baskısı",
    "realized_price":      "Tüm coin'lerin son hareket fiyatı ortalaması — fiyat üstündeyse piyasa kârlı",
    "sth_rpl":             "STH holderların realize P&L yüzdesi; kontrollü kâr sağlıklı, sert zarar = capitulation",
    "exchange_netflow":    "Pozitif = borsaya giriş (satış baskısı) · Negatif = çıkış (withdrawal/tutma)",
    "exchange_reserve":    "Tüm borsalardaki toplam BTC değeri USD milyon cinsinden — düşüş trendi bullish (örn. CryptoQuant'ta 2.72M görünüyorsa 2.72 gir)",
    "funding_rate":        "Perpetual funding; hafif pozitif nötr · 0.05%+ long overcrowding · negatif short baskısı",
    "open_interest":       "Tüm borsalar açık pozisyon (milyar USD) — fiyatla birlikte artış sağlıklı",
    "long_liquidations":   "24 saatlik long tasfiye hacmi (USD milyon) — yüksek değer = long flush / downside stres",
    "short_liquidations":  "24 saatlik short tasfiye hacmi (USD milyon) — yüksek değer = short squeeze",
    "coinbase_premium":    "Coinbase - Binance fiyat farkı; pozitif = ABD kurumsal alımı · negatif = ABD satımı",
    "etf_flow_cumulative": "Bitcoin spot ETF kümülatif toplam akış (milyar USD) — yükselen trend güçlü kurumsal talep",
    "notes":               "Serbest not; bültene eklenmez",
}



# ── GitHub API helpers ────────────────────────────────────────────────────────

def _gh_headers() -> dict[str, str]:
    return {
        "Authorization": f"Bearer {_GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }

def _gh_api_url() -> str:
    return f"https://api.github.com/repos/{_GITHUB_REPO}/contents/{_GITHUB_PATH}"


def _github_read() -> tuple[dict[str, Any], Optional[str]]:
    """GitHub'dan JSON oku. Döndürür: (store_dict, blob_sha)"""
    try:
        resp = _requests.get(
            _gh_api_url(),
            headers=_gh_headers(),
            params={"ref": _GITHUB_BRANCH},
            timeout=10,
        )
        if resp.status_code == 404:
            return {}, None
        resp.raise_for_status()
        data    = resp.json()
        sha     = data.get("sha")
        content = base64.b64decode(data["content"]).decode("utf-8")
        return json.loads(content), sha
    except Exception:  # noqa: BLE001
        return {}, None


def _github_write(store: dict[str, Any], sha: Optional[str]) -> Optional[str]:
    """JSON'u GitHub'a yaz. Döndürür: yeni blob SHA (başarısızsa None)"""
    try:
        content_b64 = base64.b64encode(
            json.dumps(store, ensure_ascii=False, indent=2).encode("utf-8")
        ).decode("ascii")
        now_ts = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
        payload: dict[str, Any] = {
            "message": f"chore: on-chain manual entry update {now_ts}",
            "content": content_b64,
            "branch":  _GITHUB_BRANCH,
        }
        if sha:
            payload["sha"] = sha
        resp = _requests.put(
            _gh_api_url(),
            headers=_gh_headers(),
            json=payload,
            timeout=15,
        )
        resp.raise_for_status()
        return resp.json()["content"]["sha"]
    except Exception:  # noqa: BLE001
        return None


# ── /tmp fallback helpers ─────────────────────────────────────────────────────

def _tmp_read() -> dict[str, Any]:
    try:
        if _TMP_FILE.exists():
            return json.loads(_TMP_FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        pass
    return {}


def _tmp_write(store: dict[str, Any]) -> None:
    try:
        _TMP_FILE.parent.mkdir(parents=True, exist_ok=True)
        _TMP_FILE.write_text(json.dumps(store, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


# ── Session state bootstrap ───────────────────────────────────────────────────

def _ensure_store() -> dict[str, Any]:
    """İlk çağrıda GitHub'dan (veya /tmp'den) yükler."""
    if _SS_KEY not in st.session_state:
        if _GITHUB_ENABLED:
            store, sha = _github_read()
            st.session_state[_SS_SHA] = sha
        else:
            store = _tmp_read()
            st.session_state[_SS_SHA] = None
        if store:
            _tmp_write(store)
        st.session_state[_SS_KEY] = store
    return st.session_state[_SS_KEY]


def _today_key() -> str:
    return date.today().isoformat()


# ── Public API ────────────────────────────────────────────────────────────────

def storage_status() -> dict[str, Any]:
    """Storage durumunu döndür."""
    return {
        "github_enabled": _GITHUB_ENABLED,
        "github_repo":    _GITHUB_REPO or "—",
        "github_branch":  _GITHUB_BRANCH,
    }


def save_entry(entry: dict[str, Any], entry_date: Optional[str] = None) -> bool:
    """Günlük on-chain girdiyi depola. True = başarılı."""
    store = _ensure_store()
    key   = entry_date or _today_key()
    cleaned: dict[str, Any] = {}
    for k, v in entry.items():
        if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
            cleaned[k] = None
        else:
            cleaned[k] = v
    cleaned["_saved_at"] = datetime.utcnow().isoformat(timespec="seconds") + "Z"
    store[key] = cleaned
    st.session_state[_SS_KEY] = store
    _tmp_write(store)
    if _GITHUB_ENABLED:
        sha     = st.session_state.get(_SS_SHA)
        new_sha = _github_write(store, sha)
        if new_sha:
            st.session_state[_SS_SHA] = new_sha
            return True
        return False
    return True


def reload_from_github() -> bool:
    """GitHub'dan zorla yeniden yükle."""
    if not _GITHUB_ENABLED:
        return False
    store, sha = _github_read()
    if store is not None:
        st.session_state[_SS_KEY] = store
        st.session_state[_SS_SHA] = sha
        _tmp_write(store)
        return True
    return False


def load_entry(entry_date: Optional[str] = None) -> Optional[dict[str, Any]]:
    """Belirli tarihin girişini döndür. Yoksa None."""
    return _ensure_store().get(entry_date or _today_key())


def load_latest_entry() -> Optional[dict[str, Any]]:
    """En son kaydedilen girişi döndür."""
    store = _ensure_store()
    if not store:
        return None
    return store[max(store.keys())]


def load_all_entries() -> dict[str, dict]:
    """Tüm kayıtları {tarih: entry} olarak döndür."""
    return dict(_ensure_store())


def delete_entry(entry_date: str) -> bool:
    """Belirli tarihin girişini sil."""
    store = _ensure_store()
    if entry_date not in store:
        return False
    del store[entry_date]
    st.session_state[_SS_KEY] = store
    _tmp_write(store)
    if _GITHUB_ENABLED:
        sha     = st.session_state.get(_SS_SHA)
        new_sha = _github_write(store, sha)
        if new_sha:
            st.session_state[_SS_SHA] = new_sha
    return True


def has_today_entry() -> bool:
    return _today_key() in _ensure_store()


def entry_count() -> int:
    return len(_ensure_store())


def get_metric_safe(entry: Optional[dict], key: str) -> Optional[float]:
    """Girdiden float metrik çek; None / non-numeric → None."""
    if entry is None:
        return None
    v = entry.get(key)
    if v is None:
        return None
    try:
        f = float(v)
        return None if (math.isnan(f) or math.isinf(f)) else f
    except (TypeError, ValueError):
        return None


# ── Otomatik (Coin Metrics API) + manuel birleştirme ──────────────────────────
# Otomatik kaynaktan gelen alanlar → (hesaplanmış df kolonu).
# exchange_reserve BİLEREK yok: eşikler CryptoQuant ölçeğine göre ayarlı,
# Coin Metrics'in borsa kümesi farklı olduğundan seriler karıştırılmaz.
AUTO_COLUMNS: dict[str, str] = {
    "btc_price":        "PriceUSD",
    "mvrv":             "CapMVRVCur",
    "nupl":             "NUPL_Est",
    "mvrv_z_score":     "MVRV_Z_Est",
    "realized_price":   "RealizedPrice_Est",
    "exchange_netflow": "ExchangeNetFlow",
}


def auto_entry_from_computed(df: Any) -> tuple[dict[str, float], dict[str, str]]:
    """
    Hesaplanmış on-chain DataFrame'inden her alan için SON geçerli değeri çıkar.
    Döndürür: ({alan: değer}, {alan: 'YYYY-MM-DD'}). Veri yoksa ({}, {}).
    """
    values: dict[str, float] = {}
    dates: dict[str, str] = {}
    try:
        if df is None or len(df) == 0 or "time" not in df.columns:
            return values, dates
        import pandas as _pd
        times = _pd.to_datetime(df["time"], errors="coerce")
        for key, col in AUTO_COLUMNS.items():
            if col not in df.columns:
                continue
            s = _pd.to_numeric(df[col], errors="coerce").replace([float("inf"), float("-inf")], float("nan"))
            valid = s.dropna()
            if valid.empty:
                continue
            idx = valid.index[-1]
            t = times.loc[idx]
            if _pd.isna(t):
                continue
            values[key] = float(valid.iloc[-1])
            dates[key] = t.strftime("%Y-%m-%d")
    except Exception:  # noqa: BLE001
        return {}, {}
    return values, dates


def merge_auto_manual(
    manual: Optional[dict[str, Any]],
    auto_values: dict[str, float],
    auto_dates: Optional[dict[str, str]] = None,
) -> tuple[dict[str, Any], dict[str, str]]:
    """
    Manuel girdi + otomatik değerleri tek girdide birleştir.
    Kural: manuelde DOLU (None olmayan) alan kazanır; otomatik yalnızca boşluğu doldurur.
    Döndürür: (birleşik_entry, {alan: 'manuel' | 'api'}).
    """
    merged: dict[str, Any] = dict(manual or {})
    sources: dict[str, str] = {}
    for key in METRIC_KEYS:
        if key == "notes":
            continue
        if merged.get(key) is not None:
            sources[key] = "manuel"
    for key, val in auto_values.items():
        if merged.get(key) is None:
            merged[key] = val
            sources[key] = "api"
    if auto_dates:
        merged["_auto_dates"] = dict(auto_dates)
    return merged, sources
