# Denetim Raporu — SA Finance Terminal (Cloud) · Faz 3 diff

- **Tarih:** 2026-12-08
- **Kapsam:** diff. Faz 3 değişiklikleri (Faz 1–2 üzerine, commit edilmemiş).
  - Kod: `services/market_data.py`, `services/health.py`, `domain/source_fallbacks.py`, `requirements.txt`.
  - Testler: `tests/test_source_failures.py` (yeni), `tests/test_health.py`, `tests/test_source_fallbacks.py`.
- **Denetlenen boyutlar:** veri (kaynak ayrıştırıcıları, sağlık), mantık (yedek eşlemesi), test, güvenlik (yeni bağımlılık).
- **Atlananlar:**
  - quant: skor/ağırlık/eşik koduna dokunulmadı; altın donma testi yeşil.
  - ux: arayüz değişmedi.
- **Genel karar:** **Hazır.** Kritik ya da Yüksek bulgu yok.

## Özet

| Önem | Kök neden | Tekil bulgu |
|---|---|---|
| Kritik | 0 | 0 |
| Yüksek | 0 | 0 |
| Orta | 0 | 0 |
| Düşük | – | 3 |
| Olası | – | 1 |

## Çalıştırılan kontroller

| Komut | Sonuç |
|---|---|
| `pytest` | 266 geçti, 0 başarısız (Faz 2 sonu 239; 27 yeni) |
| `pytest` (websocket-client 1.9.2 kurulu iken) | 266 geçti; süre 5 sn. Test sırasında gerçek bağlantı açılmıyor. |
| `ruff check domain services tests` | Temiz |
| `black --check domain services tests` | Temiz (`tests/test_source_failures.py` biçimlendirildi) |
| Kırmızı aşama | Kod yazılmadan önce 22 yeni test başarısızdı: OKX ×7, sağlık adı ×2, yfinance ×4, FRED, TradingView ×3, sabit varsayılan ×4, `partial`. |
| Grep kriteri | `turev_cek`, `fetch_live_usdt_d`, `fetch_live_market_cap_segments`, `_fetch_market_snapshot`, `_fetch_stablecoin_snapshot` ve `_fetch_macro_snapshot` içinde `else 0/1`, `.get(..., 0)` ve `or 0)` yok (`test_no_constant_fallback_values_in_parsers`). |

Kurulan: scratchpad venv'e `websocket-client==1.9.2`.

## Kabul kriterleri eşlemesi

| Kriter | Test |
|---|---|
| OKX tanınmayan şema → yer tutucu ya da Gate.io; OKX FAIL | `test_okx_ls_unknown_schema_is_missing` |
| OKX short ≤ 0 → eksik | `test_okx_ls_zero_short_is_missing` (5 yanıt biçimi) |
| Tam 1.0 → "Dengeli" | `test_okx_ls_exactly_one_is_balanced` |
| Market Cap yolu başarısızken YEDEK değil FAIL | `test_mcap_fallback_not_yedek_when_mcap_path_failed`, `test_backup_of_other_path_does_not_cover`, `test_health_names_unique_per_path` |
| `YFRateLimitError` → breadth FAIL, `data_quality` listeler | `test_yf_ratelimit_records_health_fail`, `test_yf_etfs_ratelimit_records_health_fail` |
| Paralel görev istisnası iki çağrı yerinde de sağlık kaydına düşer | `test_parallel_task_exception_becomes_health_failure`, `test_veri_motoru_task_exception_is_recorded` (`load_terminal_data` zaten `_task_failure_payload` kullanıyordu) |
| FRED "." → None + FAIL | `test_fred_dot_value_is_missing` |
| WebSocket ImportError → FAIL; zaman aşımında kapatma | `test_tv_websocket_import_error_is_fail`, `test_tv_websocket_closed_on_timeout`, `test_websocket_client_pinned` |
| `partial` sıfırlanır | `tests/test_health.py::test_partial_cleared_after_full_success` |
| Sabit varsayılan yok | `test_no_constant_fallback_values_in_parsers`, `test_stablecoin_missing_coin_is_not_zero`, `test_mcap_fallback_rejects_missing_dominance` |
| Karar mantığı donuk (D4) | `tests/test_decision_freeze.py` yeşil |

## Davranış değişiklikleri (bilerek)

1. **Market Cap yedeği daraldı.** Yedek listesinde artık yalnızca `CoinGecko Global (mcap)` var (P5: aynı TOTAL/TOTAL2/TOTAL3/OTHERS tanımı).
   - Önceki listedeki `Coinpaprika Global` bu yolda hiç kullanılmıyordu.
   - `CoinGecko Top10` tek başına yolu kapsamıyordu.
2. **OKX long/short yüzdeleri** `long/(long+short)` olarak normalize ediliyor. OKX'in döndürdüğü oranların toplamı 1 olduğunda sonuç öncekiyle aynı.
3. **TradingView zaman aşımı.** `series_completed` gelmeden süre dolarsa kısmi bar listesi kullanılmıyor (`[]`); grup yfinance yedeğine düşüyor. Muhafazakâr seçim (P2).
4. **Yeni sağlık adları** yalnızca bir görev beklenmedik istisna fırlattığında görünür: `Market Snapshot Pipeline`, `Indices Pipeline`, `Commodities Pipeline`, `FX Pipeline` vb. Bunların yedeği yok; görünürlerse FAIL sayılırlar.

## Bulgular

### [D-1] `_compute_stock_fng` içinde `else 1.0` duruyor
- **Önem / güven:** Düşük / Yüksek · **Boyut:** quant
- **Konum:** `services/market_data.py` `vix_ratio = vix_now / vix_ma20 if vix_ma20 > 0 else 1.0`
- **Etki:** Bu bir kaynak ayrıştırıcısı değil, Stock F&G bileşen hesabı. Faz 3 grep kriterinin kapsamı dışında. Stock F&G bileşenlerinin eksik veride davranışı denetimde K-3 olarak kayıtlı.
- **Öneri:** Plandaki K-3 fazında (sunum/AI bayrakları) ele alınmalı. Karar mantığı donuk olduğu için burada değiştirilmedi.

### [D-2] Ölü `_legacy_veri_motoru` hâlâ `YFINANCE_EXCEPTIONS` kullanıyor
- **Önem / güven:** Düşük / Yüksek · **Boyut:** mimari
- **Etki:** Fonksiyon hiçbir yerden çağrılmıyor (grep). FRED "." ve ETH dominansı düzeltmeleri ona da uygulandı; temizlik Faz 7'de.

### [D-3] Market Cap yedek yolunda ayrıştırma hatası iki ada birden yazılıyor
- **Önem / güven:** Düşük / Orta · **Boyut:** veri
- **Etki:** `CoinGecko Global (mcap)` ve `CoinGecko Top10` aynı hata metniyle FAIL oluyor; hatanın hangi yanıttan geldiği ayırt edilmiyor. Durum doğru (iki ad da FAIL), yalnızca teşhis kaba.

## Olası bulgular (teyit edilemedi)
- **[P-1]** `websocket-client` kurulu iken gerçek TradingView bağlantısında `app.close()` sonrası thread'in 2 sn içinde bittiği gerçek ağda gözlenmedi.
  - **Teyit için:** Streamlit Cloud'da birkaç yenilemeden sonra thread sayısının artmadığı gözlenmeli.
