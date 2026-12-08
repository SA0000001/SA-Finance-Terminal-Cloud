# Denetim Raporu — SA Finance Terminal (Cloud) · Faz 7 diff

- **Tarih:** 2026-12-08
- **Kapsam:** diff. Faz 7 değişiklikleri (Faz 1–6 üzerine, commit edilmemiş).
  - **7a — bağımlılık, temizlik, CI, ayrıştırıcı, eşik:**
    - `requirements.in` (yeni) ve kilitli `requirements.txt`; `requirements-dev.txt` sabitlendi.
    - `.github/workflows/ci.yml`, `.gitignore`.
    - `pytest-cache-files-*` iki dosya repodan çıkarıldı.
    - `domain/thresholds.py`, `domain/analytics.py`, `services/preferences.py`, `services/ai_service.py`.
    - `README.md`, `AGENTS.md`.
  - **7b — performans:** `services/http_utils.py` (yeniden yazıldı), `services/market_data.py`, `services/reports.py`.
  - **7c — veri tanımı ve UI:**
    - `domain/formatting.py` (`delta_tone`, `hashrate_ehs`).
    - `ui/components.py`, `ui/onchain_tab.py`, `ui/theme.py`, `app.py`.
    - `notify.py` (Faz 6 D-1).
  - **Yeni testler:** `tests/test_performance_budget.py`, `tests/test_market_data_defs.py`, `tests/test_repo_hygiene.py`, `tests/test_ui_faz7.py`, `tests/test_ai_report_flags.py::test_notify_ai_error_is_logged_not_printed`.
- **Denetlenen boyutlar:** performans, veri, mantık, test, ux, güvenlik (sır maskeleme, bağımlılık).
- **Atlananlar:**
  - quant: skor formülü değişmedi. Eşikler yalnızca `thresholds.py`'ye taşındı, değerler aynı (D4); altın test yeşil.
- **Genel karar:** **Hazır.** Kritik ya da Yüksek bulgu yok.
- **Açık kalan iki madde (kullanıcı izni gerekir):**
  - Temiz venv'de `pip install` teyidi: indirme gerektiriyor. Aynı kontrol CI'da temiz bir Ubuntu koşucusunda yapılıyor.
  - Hash rate biriminin canlı CSV ile teyidi.

## Özet

| Önem | Kök neden | Tekil bulgu |
|---|---|---|
| Kritik | 0 | 0 |
| Yüksek | 0 | 0 |
| Orta | 0 | 1 |
| Düşük | – | 3 |
| Olası | – | 1 |

## Çalıştırılan kontroller

| Komut | Sonuç |
|---|---|
| `pytest` | 2180 geçti, 7 xfail (Faz 8), 0 başarısız. Faz 6 sonunda 2114 idi. |
| `pytest tests/test_decision_freeze.py` | Yeşil (D4) |
| `ruff check .` / `black --check .` | Temiz, 73 dosya (tüm repo) |
| `pytest --cov=.` | Toplam %87. `services/market_data.py` %69, `services/http_utils.py` %83, `ui/onchain_tab.py` %19 (UI çizimi; AppTest kapsamı dar). |
| Kırmızı aşama | Önce 20 başarısız ve 11 kurulum hatası (eksik `YF_INDEX_FALLBACK`, `_load_farside_flows`, `get_session`, `delta_tone`…). |
| Soğuk önbellek ölçümü | Tüm upstream'ler mock ile kendi zaman aşımına düşerken `load_terminal_data` hızlandırılmış saatle ≈ **33 sn**. Denetim tahmini ≈ 412 sn idi. Bu süreye iç bütçe kesmesi dahil değil; yapısal en kötü durum. |
| `git ls-files \| grep pytest-cache-files` | Boş |
| Kilit üretimi | Mevcut venv'in paket metadata'sından bağımlılık kapanışı çıkarıldı; ağ kullanılmadı. 57 paket; Linux işaretleriyle değerlendirildi; eksik paket yok. |

## Kabul kriterleri eşlemesi

| Kriter | Kanıt |
|---|---|
| `ruff check .` ve `black --check .` temiz; CI tüm repoyu tarar | Komut çıktıları; `test_ci_lints_whole_repo` |
| Temiz venv `pip install -r requirements.txt` + pytest; `import websocket` | `test_websocket_client_importable`, `test_requirements_txt_is_fully_pinned`. Temiz kurulum CI'da yapılır (aşağıda) |
| Soğuk önbellek ≤ 60 sn | `test_cold_cache_worst_case_under_60s`, `test_load_terminal_data_respects_budget`, `test_parallel_tasks_deadline_cuts_hanging_task` |
| NASDAQ yedeği ^NDX; TV bar tekrarı | `test_nasdaq_fallback_is_ndx`, `test_tv_bars_deduplicated` |
| Coverage ≥ %65; `market_data` ≥ %40 | %87 / %69 |
| `pytest-cache-files` repoda yok | `test_no_tracked_pytest_cache_files`, `test_gitignore_matches_pytest_cache_files_and_dirs` |
| Altın test yeşil (D4) | `tests/test_decision_freeze.py` |

Teslimlerin ek kanıtları:
- **429 ve Retry-After:** `test_429_is_not_retried_and_honours_retry_after`, `test_5xx_retry_stays_within_call_budget`.
- **Paylaşılan oturum:** `test_shared_session_is_reused`.
- **Farside:** `test_farside_sources_fetched_in_parallel_with_short_timeout`, `test_farside_prefers_first_source_in_order`.
- **Market-cap TTL:** `test_market_cap_segments_ttl_is_300s`.
- **Kısa zaman aşımları:** `test_market_data_network_timeouts_are_short`.
- **Arşiv önbelleği:** `test_archive_reads_cached_by_mtime`.
- **Veri tanımları:**
  - `test_yfinance_duplicate_bars_removed`, `test_commodity_fallback_is_close_to_close`.
  - `test_stable_c_d_source_reflects_total_cap_source`, `test_tv_stale_last_bar_is_rejected`, `test_tv_weekend_gap_is_not_stale`.
- **Hisse F&G:** `test_stock_fng_fallback_requests_one_year`.
- **Ölü kod:** `test_dead_code_removed`.
- **Eşikler:** `test_ls_and_band_thresholds_live_in_thresholds_module`, `test_default_funding_alert_is_caution_threshold`.
- **Ayrıştırıcılar:** `test_no_adhoc_number_parsing[*]`, `test_oi_notional_uses_parse_number`.
- **UI:** `tests/test_ui_faz7.py` (risk yönlü renk, legend, işaret, kontrast, küçük etiketler, grid'ler, On-Chain "—", `.clear()`, hash rate).

## Davranış değişiklikleri

1. **HTTP katmanı (P13, O-22):**
   - Paylaşılan `requests.Session` (bağlantı havuzu 32).
   - 429 yeniden denenmez. `Retry-After` süresi (en fazla 600 sn; başlık yoksa 60 sn) boyunca aynı host'a istek gönderilmez ve istek doğrudan FAIL olur.
   - Çağrı başına bütçe `timeout + 5 sn`:
     - Hızlı hatalar (5xx, bağlantı) beklemeyle en fazla 3 kez denenir.
     - Zaman aşımına düşen istek ikinci kez tam süre beklemez.
2. **Süre bütçesi:**
   - `_run_parallel_tasks(deadline=…)`: süresi dolan görev `TimeoutError` olur ve sağlık kaydına FAIL düşer.
   - `load_terminal_data` 55 sn, `veri_motoru` 50 sn ile sınırlı.
3. **Paralelleştirme:**
   - Market snapshot blokları paralel çalışır: BTC, altcoin, global, ETH dom çekimi, yfinance grupları, korelasyon, Farside.
   - Sentiment blokları (FNG, hisse F&G, haber) paralel.
   - Türev uç noktaları (funding, OI, taker, L/S) paralel.
   - Farside'ın 4 URL'si paralel çekilir (8 sn); liste sırasıyla ilk başarılı kaynak seçilir.
4. **Zaman aşımları:**
   - Jina 20 → 10 sn, TradingView WebSocket 20 → 10 sn, Farside 20 → 8 sn.
   - yfinance'a `timeout=10` verilir.
   - Market-cap TTL 30 → 300 sn (O-23).
5. **Veri tanımı (O-17, O-18):**
   - NASDAQ yedeği `^IXIC` → `^NDX`.
   - Emtia yedeğindeki gün içi (1m) değişim kaldırıldı; değişim kapanıştan kapanışa hesaplanır.
   - TradingView ve yfinance'ta aynı tarihli tekrar barlardan sonuncusu tutulur.
   - Son TradingView barı 3 iş gününden eskiyse değer kullanılmaz.
   - `STABLE_C_D_SOURCE` paydanın gerçek kaynağını yazar ("DeFiLlama / CoinGecko fallback TOTAL" gibi).
6. **Hisse F&G yedeği:** `period="1y"`. Önceden 130 gün `rolling(125)` için yetmiyordu (P-1).
7. **Ölü kod (O-24):**
   - Silinenler: `_legacy_veri_motoru` (~560 satır), `build_execution_bridge`, `_fetch_futures_daily_change`, Risk On/Off panelinde kullanılmayan `tx_rows`.
8. **Eşikler:**
   - L/S ve taker denge bantları ile kırılganlık L/S ve taker eşikleri `thresholds.py`'ye taşındı (`LS_BALANCE`, `TAKER_BALANCE`, `FRAGILITY_LS`, `FRAGILITY_TAKER`). Değerler aynı.
   - Varsayılan funding bildirim eşiği 0.01 → `FUNDING_CAUTION_ABOVE` (0.025). Bu yalnızca bir bildirim tercihi.
9. **Ayrıştırıcılar:**
   - `app.parse_percent_value`, OI notional, ETH dominance hesabı, `ai_service._parse_compact_number` ve UI delta renkleri `parse_number` üzerinden çalışır.
10. **UI:**
    - Tablo ve kart renkleri risk yönlüdür: DXY, VIX ve US10Y yükselişi kırmızı. Sıfır değişim renksizdir. Tablolara ve Macro Stress bloğuna legend eklendi (O-19).
    - `+-0.00%` hatası giderildi; işaret tek kez yazılır.
    - `--text-faint` rengi #607080 → #7a8a9c (kontrast 5.5:1 ve 4.9:1).
    - 0.62rem altındaki etiketler 0.64rem oldu.
    - Risk On/Off grid'leri `auto-fit`; dar ekranda sarılır.
    - On-Chain'de "N/A" → "—". "Veriyi Yenile" butonu önbelleği `.clear()` ile temizler (O-21).
11. **Hash rate (P-2):** `hashrate_ehs` birimi büyüklükten çözer:
    - ≥ 1e15 → H/s.
    - ≥ 1e5 → TH/s. Coin Metrics'in belgelenen birimi.
    - Makul aralık dışı → "—".
    - Önceden Atlas `v/1e18` kullanıyordu; TH/s girdide ekranda "0.00 EH/s" görünürdü.
12. **Bülten (Faz 6 D-1):** `generate_bulletin_report` istisnayı `print` yerine maskelenmiş olarak loglar. Kayda `ai_error_type` yazılır.
13. **P1:** Alternative.me hatasında `FNG_NUM` 0 yerine `None` olur. Hiçbir kod bu alanı okumadığı için skor etkisi yok.

## Plandan sapmalar

- **`_as_of` dalı silinmedi.** Denetim onu ölü saymıştı, ancak Faz 4'te quant testlerinin deterministik saat noktası oldu (`tests/quant/`). Silinirse P7 testleri sabit saatle çalışamaz.
- **Temiz venv kurulumu yerelde yapılmadı.** PyPI'dan indirme gerektiriyor ve kullanıcı izni olmadan yapılmadı. CI temiz bir Ubuntu koşucusunda `pip install -r requirements-dev.txt` + `pytest` çalıştırır; ilk push bu kriterin kanıtıdır.
- **Hash rate canlı CSV ile teyit edilmedi** (indirme). Birim büyüklükten çözülüyor, dolayısıyla iki olası birimde de doğru EH/s gösterilir. Canlı teyit kullanıcı izniyle yapılabilir.

## Bulgular

### [O-1] Süre bütçesi aşıldığında arka plandaki iş parçacıkları çalışmaya devam eder
- **Önem / güven:** Orta / Yüksek · **Boyut:** performans
- **Konum:** `services/market_data._run_parallel_tasks` (`executor.shutdown(wait=False, cancel_futures=True)`).
- **Etki:**
  - 55 sn'de dönen `load_terminal_data`'nın bitmemiş görevleri kendi ağ zaman aşımlarıyla (en fazla ~10–20 sn) arka planda sürer. Sonuçları kullanılmaz.
  - Peş peşe yenilemelerde kısa süreli fazladan istek ve iş parçacığı birikebilir. Yapısal en kötü durum ≈ 33 sn olduğu için kesme pratikte nadiren tetiklenir.
- **Öneri:** Gerekirse görevlere iptal bayrağı geçirilebilir. Şimdilik kabul edilebilir.

### [D-1] Paylaşılan `requests.Session` iş parçacıkları arasında kullanılıyor
- **Önem / güven:** Düşük / Orta · **Boyut:** mantık
- `requests` resmi olarak iş parçacığı güvenliği garanti etmez. Bu kod yalnızca GET yapıyor, çerez kavanozu kilitli ve adaptör havuzu urllib3'te iş parçacığı güvenli; bilinen bir sorun yok.

### [D-2] Retry-After soğuması süreç geneli ve host bazlı
- **Önem / güven:** Düşük / Yüksek · **Boyut:** veri
- `r.jina.ai`'den tek bir 429 geldiğinde market-cap ve USDT.D kazımalarının tümü soğuma boyunca (en fazla 600 sn) doğrudan FAIL olur. Bu tasarım gereği ve P13'e uygun. Durum sağlık panelinde görünür.

### [D-3] TradingView bayatlık denetimi tatil takvimi bilmiyor
- **Önem / güven:** Düşük / Orta · **Boyut:** veri
- `np.busday_count` yalnızca hafta sonunu dışlar. 3 iş gününü aşan resmi tatillerde (ör. Çin Altın Haftası) değer bayat sayılır ve "—" gösterilir. Bu P3'e uygun, muhafazakâr bir davranış.

### [P-1] (Olası) Kilitli sürümlerin Linux wheel'leri
- Kilit, Windows venv'inden Linux işaretleriyle üretildi. Tüm paketlerin manylinux wheel'i olduğu varsayılıyor.
- **Teyit için gereken:** CI'daki ilk `pip install -r requirements-dev.txt` çalışması.
