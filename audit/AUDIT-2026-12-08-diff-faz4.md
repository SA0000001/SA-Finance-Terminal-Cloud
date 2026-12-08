# Denetim Raporu — SA Finance Terminal (Cloud) · Faz 4 diff

- **Tarih:** 2026-12-08
- **Kapsam:** diff. Faz 4 değişiklikleri (Faz 1–3 üzerine, commit edilmemiş).
  - Kod: `domain/analytics.py`, `domain/onchain_analytics.py`, `domain/market_brief.py`, `services/onchain_data.py`, `services/ai_service.py`, `ui/onchain_tab.py`.
  - Testler: `tests/quant/` (yeni, 4 dosya), `tests/test_score_availability.py` (yeni).
  - Güncellenen testler: `tests/test_analytics_scores.py`, `tests/test_audit_regressions.py`, `tests/test_audit_regressions_onchain_ai.py`, `tests/test_decision_risk_on_off.py`, `tests/test_market_brief.py`, `tests/test_production_observability.py`.
  - Belge: `VALIDATION.md` (yeni).
- **Denetlenen boyutlar:** quant (skor motoru, eksik veri politikası), mantık (karar kapıları), test, veri (bayat/vekil girdiler).
- **Atlananlar:**
  - güvenlik ve performans: yeni ağ çağrısı, sır ya da girdi yüzeyi yok.
  - ux: yalnızca on-chain bayat rozeti ve "≈ tahmini" etiketi eklendi. Genel "Veri yok" gösterimi Faz 5'te.
- **Genel karar:** **Hazır.** Kritik ya da Yüksek bulgu yok. Bir Orta bulgu Faz 5 kapsamında.

## Özet

| Önem | Kök neden | Tekil bulgu |
|---|---|---|
| Kritik | 0 | 0 |
| Yüksek | 0 | 0 |
| Orta | 1 | 1 |
| Düşük | – | 4 |
| Olası | – | 1 |

## Çalıştırılan kontroller

| Komut | Sonuç |
|---|---|
| `pytest` | 2068 geçti, 7 xfail, 0 başarısız (Faz 3 sonu 266; `tests/quant/` 1801 vaka) |
| `pytest tests/test_decision_freeze.py` | Yeşil. 6 senaryo, on-chain dahil. |
| `ruff check domain services tests` | Temiz (kullanılmayan `total2_ratio` ataması kaldırıldı) |
| `black --check domain services tests` | Temiz (3 dosya biçimlendirildi) |
| D4 genişletilmiş (scratch) | Eski kod `git archive HEAD` ile çıkarıldı. 300 rastgele **tam veri** girdisinde 14 çıktı alanı karşılaştırıldı: overall, faktör skor/kapsam/kullanılabilirlik, fragility ve bayrakları, güven, veri kapsamı, MQS, EWS, karar, Risk On/Off global/strict/sinyal, geçersiz kılma koşulları, baskın sürücü. **Fark: 0.** |
| Silme zinciri taraması (scratch) | 7 senaryo × 60 zincir, tüm girdiler sırayla silindi: **23.280 adımda 0 ihlal**. Kontrol edilenler: overall, faktör, kapsam, fragility, güven, MQS, EWS, karar. |
| Replay öncesi/sonrası | Tam veride 6/6 aynı. Tek girdi silmede overall yükselmesi 32 vakadan 0'a indi. Ayrıntı `VALIDATION.md`'de. |
| Kırmızı aşama | `test_breadth_fallback_does_not_raise_score` ve metamorfik aile, politika uygulanmadan önce kırmızıydı. İlk taramada overall 32, faktör 68 vakada yükseliyordu. |

## Kabul kriterleri eşlemesi

| Kriter | Test |
|---|---|
| Metamorfik aile: silmek, bayatlatmak ya da vekil kullanmak overall, faktör skoru, kapsam ve karar sırasını yükseltmez; faktör ve on-chain için ayrı vaka | `tests/quant/test_quant_metamorphic.py` (silme 342 + faktör 4×342, zincir, boş veri, bayat ETF, ETH vekili, stable yedeği), `tests/quant/test_quant_onchain.py` (silme, bayat kolon) |
| T1 participation kullanılamaz | `test_participation_unavailable_below_min_coverage` |
| T2 ETH vekili kapsam 1/2, strict dışı | `test_eth_proxy_not_counted_as_coverage`, `test_eth_proxy_not_in_strict_score`, `test_eth_proxy_not_counted_in_risk_on_off` |
| T3 stable silinince skor yükselmez | `test_breadth_fallback_does_not_raise_score`, `test_stable_dominance_fallback_does_not_raise_score` |
| T6 on-chain bayat kolon | `test_onchain_stale_column_excluded_from_score`, `test_stale_onchain_column_does_not_raise_score` |
| On-chain stale ↔ as-of | `test_onchain_stale_flag_uses_as_of` |
| Bayat ETF tek kural | `test_stale_etf_not_used_in_alerts_or_fallback`, `test_stale_etf_does_not_raise_anything` |
| `VALIDATION.md`; eksik-veri ailesinde açık xfail 0; kalan xfail'ler Faz 8'e bağlı | `VALIDATION.md`, `tests/quant/test_quant_faz8_known_limits.py` (7 strict xfail, Q8-1…Q8-5) |
| Altın test yeşil (D4) | `tests/test_decision_freeze.py` + 300 rastgele tam-veri karşılaştırması |
| Elle hesap oracle'ları | `tests/quant/test_quant_oracles.py` (31) |

## Davranış değişiklikleri (bilerek; yalnızca eksik ya da bayat veride)

1. **Eksik veri politikası: en kötü durum** (kullanıcı kararı 2026-12-08). Eksik metrik 0 ile girer, yeniden normalizasyon yapılmaz. Overall, participation, MQS, EWS, fragility, güven ve on-chain aynı kurala bağlandı. Tablo `VALIDATION.md`'de.
2. **Karar daha muhafazakâr.** Tek girdi silmede 342 vakanın 29'unda karar bir kademe düşüyor: GO→SELECTIVE 18, SELECTIVE→NO TRADE 10, GO→NO TRADE 1.
   - Karar öncesinde sorulan soruda 11 vaka öngörülmüştü. O tahmin yalnızca faktör ortalamasını kapsıyordu.
   - Aynı kuralı fragility, MQS ayrışma cezası ve EWS momentumuna da uygulamak gerekti. Aksi halde bu katmanlarda eksik girdi skoru yükseltmeye devam ediyordu.
3. **Stable dominans yedeği skora girmez** (P5). Plan tablosunda "kısmi kapsam" olarak geçiyordu. Üretimde `Total_Stable_Num` ve `STABLE_C_D` aynı kaynaktan doldurulduğu için bu yol fiilen devreye girmiyor.
4. **`data={}`.** Overall 0, fragility 100, MQS/EWS 0; önceden 50, 0 ve 50 idi (sahte nötr). Karar yine UNAVAILABLE.
5. **On-chain ağ aktivitesi bileşiği.** Bir satırda kolonlardan biri eksikse bileşik de eksik sayılıyor.

## Bulgular

### [O-1] Kullanılamaz faktör ve rejim artık sayısal "0" taşıyor; gösterim Faz 5'e kadar bunu "—" yerine sayı olarak basabilir
- **Önem / güven:** Orta / Yüksek · **Boyut:** ux/veri
- **Konum:** `domain/analytics.py` `_weighted_metric_score` (`MISSING_METRIC_SCORE`), `build_regime_scores` (`base_score`), `_build_mqs`, `_build_ews`.
- **Kanıt:** `build_analytics_payload({})` → overall 0, fragility 100. Önceden 50 ve 0 idi.
- **Etki:**
  - Telegram özeti, UI kartları ve AI prompt'u kullanılamaz faktörü "0/100" gösterebilir. Önceki "50/100" de sahte nötrdü.
  - Durum etiketi ("Veri yetersiz") ve karar (UNAVAILABLE) doğru. Bu yüzden veri kullanıcıya eksik olarak belli ediliyor (kalibrasyon kuralı: en fazla Orta).
- **Öneri:** Plan Faz 5 (K10, `domain/formatting.py`): kullanılamaz değer "—" olarak gösterilir. Kabul kriteri: `data={}` ile hiçbir çıktıda "50/100", "NEUTRAL" ya da "0/100" yok.

### [D-1] Fragility bayrak listesinde eksik-girdi uyarısı ilk sırada; gösterim 4 bayrakla sınırlı
- **Önem / güven:** Düşük / Yüksek · **Boyut:** ux
- **Konum:** `_build_fragility`: `flags.insert(0, ...)`, `flags[:4]`.
- **Etki:** Eksik veride gerçek bir bayrak listeden düşebilir. Skor doğru kalır.

### [D-2] Dominans tahmini varken de "Stablecoin market cap unavailable" uyarısı yazılıyor
- **Önem / güven:** Düşük / Yüksek · **Boyut:** ux
- **Etki:** Metrik "≈ tahmini" değeri gösterirken uyarı "unavailable" diyor. Skora girmediği için anlamca doğru, ama ifade kaba.

### [D-3] Ağ aktivitesi bileşiği, beslemede hiç bulunmayan kolon için hâlâ kalan kolonlarla ortalama alıyor
- **Önem / güven:** Düşük / Orta · **Boyut:** quant
- **Konum:** `domain/onchain_analytics.py` bölüm 12 (`"{col} missing; ... uses available columns only"`).
- **Etki:**
  - Satır içi eksik ve bayat kolon artık bileşiği eksik yapıyor (test edildi).
  - Kolonun CSV'de hiç olmaması bir şema farkıdır ve uyarıyla görünür. Bunu da eksik saymak, `TxTfrCnt` topluluk verisinde yoksa bileşiği hiç üretmemek anlamına gelir. Üretim verisiyle teyit edilmeden değiştirilmedi.

### [D-4] Fragility en kötü durum temsilcileri eşik değerlerini tekrar ediyor
- **Önem / güven:** Düşük / Yüksek · **Boyut:** bakım
- **Konum:** `_FRAGILITY_WORST_CASE` (1.23, 1.13, 30, 7.5, 103 …).
- **Etki:** Faz 8'de bir eşik değişirse bu sabitler de güncellenmelidir. Güncellenmezse `test_fragility_worst_case_dominates_random_inputs` kırmızıya döner.

## Olası bulgular (teyit edilemedi)
- **[P-1]** Üretimde kısmi veri sıklığı bilinmiyor. Kaynak kesintisi (OKX, Coinpaprika, DeFiLlama) olan günlerde kararın sık sık NO TRADE'e inmesi beklenir.
  - **Teyit için:** Faz 4 sonrası ilk 2 haftanın arşiv kayıtlarında `unavailable_factors`, `fragility.imputed` ve karar dağılımına bakılmalı. Faz 8 kalibrasyonunun girdisidir.
