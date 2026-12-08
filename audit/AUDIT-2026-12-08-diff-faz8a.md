# Denetim Raporu — SA Finance Terminal (Cloud) · Faz 8a diff

- **Tarih:** 2026-12-08
- **Kapsam:** diff. Faz 8a değişiklikleri (Faz 1–7 üzerine, commit edilmemiş).
  - `domain/walk_forward.py` (yeni, saf): örnek üretimi, ileri getiri etiketi, sınıf istatistikleri, Spearman, örneklem dışı kesimler + embargo, `model_snapshot`.
  - `scripts/walk_forward.py` (yeni): ağsız CLI, arşivden markdown rapor.
  - `services/reports.py`: `REPORT_SCHEMA_VERSION = 4`; `list_archive_reports` satırlarına `model`.
  - `notify.py`: payload'a `"model": model_snapshot(...)`.
  - `docs/CALIBRATION-PRELIM.md` (yeni), `VALIDATION.md` (Faz 8a bölümü).
  - Testler: `tests/quant/test_walk_forward.py` (yeni), `tests/test_notify.py` (`test_report_payload_schema_v4`, `test_list_archive_reports_includes_model`).
- **Denetlenen boyutlar:** quant (look-ahead, etiket, örneklem dışı), veri (P1 eksik veri, arşiv şeması), mantık, test, güvenlik (ağ/sır yok), performans (bülten yoluna eklenen iş).
- **Atlananlar:** ux (UI değişmedi).
- **Genel karar:** **Hazır.** Kritik ya da Yüksek bulgu yok. Denetimde bulunan tek Orta bulgu (O-1) bu fazda düzeltildi.

## Özet

| Önem | Kök neden | Tekil bulgu |
|---|---|---|
| Kritik | 0 | 0 |
| Yüksek | 0 | 0 |
| Orta | 1 (düzeltildi) | 1 |
| Düşük | – | 3 |
| Olası | – | 0 |

## Çalıştırılan kontroller

| Komut | Sonuç |
|---|---|
| `pytest` | 2203 geçti, 7 xfail (Q8, Faz 8b), 0 başarısız. Faz 7 sonunda 2180 idi. |
| `pytest tests/test_decision_freeze.py` | Yeşil (D4); karar kodu değişmedi. |
| `ruff check .` / `black --check .` | Temiz (tüm repo) |
| Kırmızı aşama | Walk-forward testleri modül yokken toplama hatası; O-1 sağlamlık testleri düzeltmeden önce 5 başarısız. |
| `model_snapshot` bozuk tip taraması (scratch) | Düzeltme öncesi 7 tip × 6 şekil × 2 veri = 84 vakada 36 istisna; sonrası 0. |
| `python scripts/walk_forward.py --out docs/CALIBRATION-PRELIM.md` | Gerçek arşivden (salt okunur) rapor üretildi; `reports/` değişmedi. |

## Kabul kriterleri eşlemesi (Faz 8a)

| Kriter | Kanıt |
|---|---|
| Walk-forward look-ahead testinden geçer | `test_no_lookahead_signal_independent_of_future_records`, `test_label_uses_only_t_and_t_plus_h`, `test_in_sample_cutoffs_ignore_out_of_sample_data` |
| Karar sınıfları başına örnek sayısı ve ileri getiri dağılımı | `test_bucket_stats_counts_and_distribution`; rapor tablolarında `Örnek sayısı / Etiketsiz / Medyan / Q25 / Q75 / Pozitif oran` |
| Değişiklikler örneklem dışı değerlendirilir | `evaluate_out_of_sample` (embargo dahil), `test_oos_evaluation_reports_both_periods` |
| Eksik hedef günü `None` (P1) | `test_missing_target_day_is_none_not_nearest`, `test_missing_price_or_score_is_none` |
| Bundan sonra tam model çıktısı arşive | `test_report_payload_schema_v4`, `test_list_archive_reports_includes_model`, `test_model_snapshot_from_full_analytics` |
| Altın test yeşil (D4) | `tests/test_decision_freeze.py` |

Plan teslimindeki "tarihsel fiyatlar" kısmı bilinçli olarak arşiv fiyatıyla sınırlandı: dış fiyat indirmesi kullanıcı izni gerektirir ve kullanıcı "Altyapı + ön rapor" kapsamını seçti.

## Bulgular

### KN-1 (Orta, düzeltildi) — Bülten yoluna eklenen model bloğu bozuk girdide istisna atıyordu

- **O-1** `domain/walk_forward.py` `model_snapshot` (düzeltme öncesi `analytics.get("scores") or {}` ve `parse_number` doğrudan): `scores`, `decision` veya `risk_on_off` sözlük değilse `AttributeError`, `factors` liste değilse `TypeError`; NaN değerler `None`'a çevrilmeden arşive gidiyordu (`json.dumps` geçersiz `NaN` yazar).
  - **Etki:** `notify.build_report_payload` (`notify.py:187`) bu çağrıyı korumasız yapıyor. Beklenmedik bir analitik şekli tüm bülten kaydını düşürürdü (P12 bildirimi gider ama günün arşiv kaydı yazılmaz, P6). Bugünkü `build_analytics_payload` iyi biçimli sözlük döndürdüğü için gözlenmiş bir hata yok; bu yüzden Orta.
  - **Düzeltme:** `_dict`, `_number` (sonlu sayı; bool ve NaN → `None`), `_text` yardımcıları; `risk_off_gate` yalnızca bool. Karar mantığına dokunulmadı.
  - **Kanıt:** `test_model_snapshot_never_raises_on_malformed_analytics[*]` (7), `test_model_snapshot_nan_is_none`.

### Düşük

- **D-1** `_overlay` yalnızca işaretsiz sayısal metni etiket dışı sayar; `"-5"` gibi işaretli sayı etiket olarak kalır. Arşivde bu biçim gözlenmedi (35 sayısal overlay kaydının hepsi işaretsiz). Gerekirse 8b'de genişletilir.
- **D-2** Spearman IC çakışan pencerelerden hesaplanıyor; anlamlılık testi yok. Rapor bu yüzden bağımsız pencere sayısını yanına yazıyor ve sonuç bölümü IC'yi kanıt saymıyor. 8b'de blok bootstrap güven aralığı eklenebilir ("Olsa iyi olur").
- **D-3** Varsayılan ayırma noktası %70 örnek sırasıdır, takvim değil. Boşluklu arşivde örneklem dışı süre kısa kalabilir; rapor dönemi ve ayırma tarihini açıkça yazıyor, `--split-date` ile sabitlenebilir.

## Doğrulanan olumlu noktalar

- `domain/walk_forward.py` services/ui import etmiyor (katman kuralı).
- Etiket yalnızca t ve t+h fiyatını kullanır; t+h yoksa en yakın güne kaydırılmaz.
- Skor kesimleri yalnızca ayırma tarihinden önceki **sinyallerden** öğrenilir; etiket kullanılmaz. Örneklem içi değerlendirmede t+h ≥ ayırma olan satırlar embargo ile çıkarılır.
- Script ağ kullanmaz, yalnızca `list_archive_reports` ile okur; `reports/` dosyalarına yazmaz. Test geçici klasörde çalışır.
- `MODEL_VERSION` sürüm etiketi, farklı karar sürümlerinin arşivde karışmadan ayrı değerlendirilmesini sağlar.
- Sır, kimlik bilgisi veya ücretli çağrı eklenmedi.
