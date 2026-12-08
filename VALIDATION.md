# Nicel Doğrulama — SA Finance Terminal (Cloud)

- **Tarih:** 2026-12-08 · **Faz:** 4 (skor motoru kullanılabilirlik kapısı + nicel doğrulama)
- **Kapsam:** `domain/analytics.py` (rejim faktörleri, overall, fragility, güven, MQS/EWS, karar), `domain/onchain_analytics.py` (on-chain skoru)
- **Testler:** `tests/quant/` — 1794 geçti, 7 `xfail` (hepsi Faz 8'e bağlı). Eksik-veri ailesinde açık `xfail`: **0**.
- **Komut:** `python -m pytest tests/quant -rxX`

## Eksik veri politikası (kullanıcı kararı, 2026-12-08)

**Eksik metrik en kötü durum sayılır.** Yeniden normalizasyon yapılmaz. Bu kural her katmanda aynıdır:

| Katman | Eksik olan | Yeni davranış |
|---|---|---|
| Faktör skoru (`_weighted_metric_score`) | Metrik | `MISSING_METRIC_SCORE = 0` ile ağırlığı korunarak girer |
| Pay metrikleri (`_share_score`, altcoin genişliği) | Sektör / endeks / altcoin | Gözlenmeyen üye pozitif sayılmaz (payda evrendir) |
| Participation | Macro ya da crypto cephesi, uyum | Kullanılamayan cephe 0; uyum yalnızca ayrışma sınırıyla hesaplanır |
| Overall | Faktör | Kullanılamayan faktör 0 katkı, ağırlığı paydada kalır |
| Fragility | Girdi ya da faktör | Bayrak, eksik girdinin onu tetikleyebileceği en kötü değerle değerlendirilir (`imputed` listesi + uyarı bayrağı) |
| MQS / EWS | Bileşen | `_worst_case_mean`; ayrışma cezası en kötü durum sınırıyla; momentumda eksik teyit uyumsuz sayılır |
| Güven | — | Netlik ve baskın faktör, gerçek skorun bilinen aralığındaki en kötü değerle; geçersiz kılma koşulu sayısı düşemez |
| On-chain | Bileşen | `MISSING_COMPONENT_POINTS`: her bileşenin bant alt sınırı |
| On-chain bileşik | Satırda bir kolon | Ağ aktivitesi bileşiği o satırda eksik; kalan kolonlarla ortalama yok |
| Stablecoin | `Total_Stable_Num` yok, `STABLE_C_D` var | Dominans türetimi skora girmez (P5: payda farklı); yalnızca "≈ tahmini" gösterim |

**Belirsizlik bandı.** Kapsam payı (1−c) bir skoru en fazla `COVERAGE_SCORE_BAND·(1−c)` puan oynatabilir. Bu değer 125'tir, çünkü pay metriklerinin eğimi 1/0.8'dir. Buna yuvarlama payı eklenir (`ROUNDING_SLACK = 1`). Ayrışma, likidite üst sınırı ve güven netliği bu sınırla hesaplanır.

**Tam veride hiçbir çıktı değişmez.** `tests/test_decision_freeze.py` yeşil kalır (6 senaryo, on-chain dahil).

## Test aileleri

| Aile | Dosya | Ne doğrular |
|---|---|---|
| Elle hesap oracle'ları | `test_quant_oracles.py` (31) | `_linear_score`, `_funding_score`, `_scaled_change_score`, `_trend_score` ve `parse_number` (14 biçim). Ayrıca en kötü durum ortalaması, pay evreni, ayrışma sınırı, overall formülü ve on-chain eksik bileşen toplamı. |
| Silme (metamorfik) | `test_quant_metamorphic.py` | 6 altın senaryoda 57 girdinin her biri silinir (342 vaka). Overall, MQS, EWS, güven, veri kapsamı ve karar sırası yükselmez; fragility düşmez. Her faktörün skoru ve kapsamı ayrı parametreli vakada sınanır (4 × 342). |
| Silme zincirleri | aynı | Senaryo başına 8 rastgele zincirde 10'ar adım silinir. Her adım bir öncekinden iyi olamaz; eksik verili başlangıçlar da buna dahildir. |
| Boş veri | aynı | `data={}` hiçbir senaryodan iyi değildir. |
| Bayatlatma | aynı | ETF akışı yaş sınırı + 1 iş günü: hiçbir çıktı yükselmez; sonuç akışın hiç olmadığı durumla birebir aynıdır. |
| Vekil | aynı | ETH vekili kapsam, kalite ve strict hesaba girmez (K9). Stable dominans yedeği hiçbir çıktıyı yükseltmez. |
| Değişmezler | aynı | Skorlar 0–100 arasında; faktör ağırlıklarının toplamı 1. |
| Fragility en kötü durum | aynı | 150 rastgele girdide 9 girdiden herhangi birini silmek fragility'yi düşürmez. |
| On-chain silme | `test_quant_onchain.py` | 12 girdi × 120 rastgele örnek: skor ve kapsam yükselmez. |
| On-chain bant alt sınırı | aynı | `MISSING_COMPONENT_POINTS` her bileşenin gözlenen en düşük puanına eşittir (eşik kayması koruması). |
| On-chain bayat kolon | aynı | 8 kaynak kolon yaş sınırı + 1 gün bayatlatılır: skor ve kapsam yükselmez. |

Ek tarama (testte değil, scratch): 7 senaryoda 60'ar tam silme zinciri, toplam **23.280 adım**, **0 ihlal**.

## Faz 8'e bağlı bilinen sınırlamalar (`xfail`, `strict=True`)

Bunların düzeltilmesi ağırlık, eşik, formül ya da kapı değişikliği gerektirir. D4 gereği Faz 8 kalibrasyonuna kadar düzeltilmez.

| Kod | Bulgu | Test | Kanıt |
|---|---|---|---|
| Q8-1 | MQS ile overall büyük ölçüde aynı bilgiyi taşıyor | `test_q8_1_mqs_not_redundant_with_overall` | Denetim T4 kurulumunda korelasyon 0.88–0.93 (tohuma göre) |
| Q8-2 | Fragility eşiklerinde uçurum | `test_q8_2_fragility_has_no_threshold_cliffs` (Taker, L/S, BTC) | 0.002'lik değişim +10–12 puan getiriyor |
| Q8-3 | NUPL ve MVRV-Z aynı girdiden türüyor (çift sayım) | `test_q8_3_nupl_and_mvrv_not_double_counted` | NUPL ≈ 1 − 1/MVRV |
| Q8-4 | Risk On/Off sürücü sıralaması ölçeklenmemiş % değişim kullanıyor | `test_q8_4_driver_ranking_uses_scaled_changes` | VIX −3% (z ≈ 0.43), DXY +0.9%'un (z ≈ 2.25) önünde sıralanıyor |
| Q8-5 | Risk On/Off strict/global bölge ağırlıklarını yeniden normalize ediyor (SA-52) | `test_q8_5_risk_on_off_region_dropout_does_not_raise_strict` | Zayıf kripto bölgesi kısmi kapsama düşünce strict yükseliyor |

Q8-5 eksik veriyle ilgilidir, ama Faz 4 metamorfik ailesinin (overall, faktör, kapsam, karar) dışındadır. Risk On/Off ayrı bir gösterim sinyalidir; karar ona yalnızca RISK OFF kapısıyla bağlıdır. Bu kapının eksik veride gevşemediği silme ailesinde doğrulandı. Bölgeyi 0 ile doldurmak sahte bir "RISK OFF" sinyali üretirdi (P1). Faz 5'te kullanılamaz bölge `UNKNOWN` gösterilecek; ağırlık tasarımı Faz 8'e kalır.

## Faz 8a — walk-forward look-ahead ailesi (2026-12-08)

Dosya: `tests/quant/test_walk_forward.py`. Modül: `domain/walk_forward.py` (saf), script: `scripts/walk_forward.py` (ağsız, yalnızca arşivi okur).

| Aile | Test | Ne doğrular |
|---|---|---|
| Oracle | `test_forward_return_oracle` | 100 → 110 fiyatında 7 günlük getiri tam %10; ufku arşiv dışına taşan örnek etiketsiz. |
| Eksik hedef günü | `test_missing_target_day_is_none_not_nearest`, `test_missing_price_or_score_is_none` | t+h günü yoksa etiket `None`; en yakın güne kaydırılmaz (P1). |
| Look-ahead (sinyal) | `test_no_lookahead_signal_independent_of_future_records` | t'den sonraki tüm kayıtlar bozulsa da t'nin skor/overlay/karar/fiyatı değişmez (P7). |
| Look-ahead (etiket) | `test_label_uses_only_t_and_t_plus_h` | Ara günlerin fiyatı değişse de etiket aynı kalır. |
| Örneklem dışı izolasyon | `test_in_sample_cutoffs_ignore_out_of_sample_data` | Skor kesimleri yalnızca ayırma tarihi öncesinden öğrenilir; sonrası değişse de kesimler aynı. |
| Embargo | `test_oos_evaluation_reports_both_periods` | Etiketi ayırma tarihini geçen örneklem-içi satır değerlendirmeye girmez. |
| Bağımsız örnek | `test_effective_sample_uses_non_overlapping_windows` | Çakışan pencereler bağımsız gözlem sayılmaz (70 gün, h=30 → 2). |
| İstatistik | `test_bucket_stats_counts_and_distribution`, `test_rank_ic_sign_and_missing` | Sınıf sayıları, medyan, isabet oranı; Spearman işareti; yetersiz veride `None`. |
| Arşiv şema v4 | `test_model_snapshot_*`, `test_samples_prefer_model_block_when_present` | Model bloğu tam model çıktısını ve ham girdileri taşır; eksik girdi `None`; varsa eski alanlara tercih edilir. |
| Hermetik script | `test_script_writes_report_from_archive` | Geçici arşivden rapor üretir; ağ ve proje klasörü kullanılmaz. |

Sonuç ([docs/CALIBRATION-PRELIM.md](docs/CALIBRATION-PRELIM.md)): arşiv kalibrasyon için yetersiz (236 kayıt, karışık sürüm, tek rejim; 30 günde 8 bağımsız pencere). Eşik veya ağırlık değişikliği önerilmedi; Q8-1…Q8-5 `xfail` olarak kalır. Faz 8b giriş ölçütü: aynı `model_version` ile ≥ 180 kayıt, iki rejim, ≥ 60 gün örneklem dışı.

## Replay: öncesi (`babfc91`) / sonrası (Faz 4)

Kurulum: `git archive HEAD` ile eski kod scratch klasörüne çıkarıldı. Aynı girdiler iki kodla, sabit saatle (2026-12-04 15:00 UTC) çalıştırıldı. Gerçek arşiv raporlarında ham girdi bulunmadığı için replay sentetik senaryolarla yapıldı.

| Grup | Vaka | Değişen | Overall yükselen | Overall farkı | Karar değişimi |
|---|---|---|---|---|---|
| Tam veri (altın senaryolar) | 6 | **0** | 0 | 0 | — |
| Tek girdi silme | 342 | 217 | **0** (önce 32) | −19 … 0 | GO→SELECTIVE 18, SELECTIVE→NO TRADE 10, GO→NO TRADE 1 |
| Bayat ETF | 6 | 6 | 0 | −12 … −5 | GO→SELECTIVE 1 |
| `replay_validation` hazır fikstürleri | 4 | 4 | 0 | −50 … −7 | SELECTIVE→NO TRADE 2, GO→NO TRADE 1 |
| `data={}` | 1 | 1 | 0 | −50 | UNAVAILABLE (aynı) |

- **Fark yalnızca eksik ve bayat senaryolarda var.** Tam veride çıktı birebir aynı.
- Önceki kodda tek girdi silmek overall'ı 32 vakada yükseltiyordu. Şimdi 0. Karar hiçbir vakada iyileşmiyor (önce de 0).
- `replay_validation` hazır fikstürlerinde `Total_Stable_Num` ve 5 altcoin yok; bu yüzden crypto breadth kullanılamaz ve karar NO TRADE'e iniyor. Üretimde bu alanların hepsi çekiliyor: `Total_Stable_Num` ve `STABLE_C_D` aynı kaynaktan geliyor, 8 altcoin Coinpaprika'dan. Bu düşüş ancak o kaynaklar başarısız olursa görülür.
- `data={}` için overall 0 ve fragility 100 (önce 50 ve 0, sahte nötr). Karar yine UNAVAILABLE. "0/100" ve "100" gösterimi Faz 5'te "—" olacak (plan Faz 5 kabul kriteri).

## Plan metninden sapmalar

- **T6 (on-chain bayat Puell):** plan "Puell bileşeni 0 puan" diyordu. Eksik veri politikası kararıyla bileşen `None` kalıyor ve skora en kötü puanla (−6) giriyor. Test, bileşenin `None` olduğunu ve kapsamın düştüğünü doğruluyor.
- **Stable dominans yedeği:** plan tablosunda "kısmi kapsam" olarak geçiyordu. Değeri farklı bir paydayla (Total_MCap) hesaplandığından P5 gereği skora girmiyor ve yalnızca "≈ tahmini" gösteriliyor. Üretimde bu yol fiilen devreye girmiyor.
