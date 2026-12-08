# Denetim Raporu — SA Finance Terminal (Cloud) · Faz 6 diff

- **Tarih:** 2026-12-08
- **Kapsam:** diff. Faz 6 değişiklikleri (Faz 1–5 üzerine, commit edilmemiş).
  - Yeni: `ui/report_flags.py`, `tests/test_ai_report_flags.py` (17 test).
  - Değişen: `services/ai_service.py` (`normalize_report_payload`), `notify.py`, `app.py`, `ui/overview.py`, `prompts/strategy_report.py`, `tests/test_ui_overview.py`.
- **Denetlenen boyutlar:** mantık (rapor bayrakları, fallback akışı), güvenlik/maliyet (ücretli LLM yeniden denemesi), ux (rozet, uyarı, kart notu), test.
- **Atlananlar:**
  - quant: skor ve karar kodu değişmedi; altın test yeşil.
  - performans: yeni ağ çağrısı yok. Bu faz bir LLM çağrı yolunu kaldırdı.
- **Genel karar:** **Hazır.** Kritik ya da Yüksek bulgu yok.

## Özet

| Önem | Kök neden | Tekil bulgu |
|---|---|---|
| Kritik | 0 | 0 |
| Yüksek | 0 | 0 |
| Orta | 0 | 0 |
| Düşük | – | 3 |
| Olası | – | 0 |

## Çalıştırılan kontroller

| Komut | Sonuç |
|---|---|
| `pytest` | 2114 geçti, 7 xfail (Faz 8), 0 başarısız. Faz 5 sonunda 2097 idi. |
| `pytest tests/test_decision_freeze.py` | Yeşil (D4) |
| `ruff check domain services tests` / `black --check …` | Temiz |
| `ruff check app.py notify.py ui prompts` | Bu fazın eklediği uyarı yok. Bu faz `notify.py`'de kullanılmaz kalan `_fallback_terminal_report` importunu ve app.py'deki üç `_fallback_*` importunu kaldırdı. Kalan F401 uyarıları eskiden beri var (Faz 7). |
| Kırmızı aşama | Testler önce `ImportError` verdi (`normalize_report_payload` ve `ui.report_flags` yoktu). |
| Uçtan uca (AppTest, ağ yok) | Testler sandık klasöre yazılan `latest_*.json` ile önbellek panelini çalıştırır: şablon raporda rozet ve uyarı görünür, temiz raporda görünmez. Ayrıca "Makro Bülten Oluştur" butonuna basılır ve sayaçlı istemci `TypeError` fırlatır: tek çağrı yapılır, sayfa çökmez, hata görünür. |

## Kabul kriterleri eşlemesi

| Kriter | Test |
|---|---|
| `normalize_report_payload` bayrakları korur | `test_normalize_keeps_flags`, `test_normalize_non_dict_is_template_with_header`, `test_normalize_clean_report_has_no_flags` |
| Tek fonksiyon; UI ve notify onu kullanır | `test_notify_uses_single_normalizer`, `test_app_has_no_private_normalizer` |
| Önbellekteki panelde "Şablon metin" rozeti | `test_cached_panel_shows_template_badge`, `test_cached_panel_clean_report_has_no_badge`, `test_template_badge_and_warnings_rendered` |
| `TypeError` → tek çağrı, hata görünür | `test_no_second_llm_call_on_typeerror`, `test_ui_typeerror_single_call_and_visible_error`, `test_generate_strategy_report_single_call_on_error` |
| Önbellekteki rapor > 24 saat ise uyarı | `test_stale_cached_report_warning`, `test_legacy_report_timestamp_field` |
| Karar kartında uyarı satırı | `tests/test_ui_overview.py::test_decision_card_has_disclaimer` (tam veri ve `data={}`) |
| Onboarding metni | `test_onboarding_tip_is_not_advice` |
| Prompt'ta "delta7g" yok | `test_prompt_has_no_delta7g_label` |
| Altın test yeşil (D4) | `tests/test_decision_freeze.py` |

## Davranış değişiklikleri

1. **Tek normalize** (`services.ai_service.normalize_report_payload`, K11).
   - app.py'deki `_normalize_bulten_result` ve `_fallback_bulten_payload` silindi; bunlar bayrakları düşürüyordu.
   - `notify.normalize_report_payload` artık aynı nesneyi gösteriyor; `notify._normalize` yalnızca bağlamı iletiyor.
2. **Şablon başlığı yalnızca terminal raporu şablonsa eklenir.**
   - Önceden notify, yalnızca `x_lead` eksik olduğunda da gerçek AI bültenine "Otomatik sablon… yalnizca ham verilerden uretildi" başlığını ekliyordu. Bu yanlış bir bilgiydi.
   - Telegram özetindeki şablon notu da artık aynı koşula bağlı.
   - `fallback_used` bayrağı eskisi gibi her eksik bölümde işaretleniyor ve kayda yazılıyor. Kayıt JSON'u artık `missing_tags` alanını da taşıyor.
3. **UI'de `TypeError` ile eski imzayla yeniden deneme kaldırıldı.** İkinci bir ücretli çağrı yok. Beklenmeyen her hata loglanır ve panelde "Yeniden deneme yapılmadı" olarak gösterilir (P12). Önceden `TypeError` sessizce şablon bültene dönüyordu.
4. **Rozet ve uyarılar:**
   - Canlı ve önbellekteki panel, şablon metin için rozet ve açıklama gösterir; her doğrulama uyarısı ayrı bir satır olur.
   - Yaş uyarısı (> 24 saat) yalnızca son rapor için gösterilir; arşiv görünümünde gösterilmez.
5. **Karar kartı:** "Kalibre edilmemiş sezgisel skor · yatırım tavsiyesi değildir" satırı eklendi.
6. **Onboarding:** "skor seni yönlendirir" ifadesi kaldırıldı.
7. **Prompt:** faktör satırındaki "delta7g" etiketi "günlük trend" oldu. Kod alanı `delta_7d` D4 gereği aynı kaldı.

## Bulgular

### [D-1] `notify.generate_bulletin_report` hâlâ her istisnayı `print` ile yutuyor
- **Önem / güven:** Düşük / Yüksek · **Boyut:** mantık (P12)
- **Konum:** `notify.py` `generate_bulletin_report` (`except Exception`).
- **Etki:** Bülten şablonla gider ve `fallback_reason="ai_error"` kayda yazılır, yani durum görünür. Ancak istisna türü yalnızca stdout'a basılıyor; sağlık kaydına ya da telemetriye düşmüyor.
- **Öneri:** Faz 7'de `LOGGER.exception` ve sağlık kaydı.

### [D-2] Doğrulama uyarıları yalnızca ETF yön çelişkisini kapsıyor
- **Önem / güven:** Düşük / Yüksek · **Boyut:** mantık
- **Konum:** `services/ai_service._validate_report_against_data`.
- **Etki:** Rozet ve uyarı altyapısı hazır, ama AI metnindeki diğer sayısal çelişkiler (BTC fiyatı, funding yönü) denetlenmiyor. Bu, plan kapsamı dışında.
- **Öneri:** Gerekirse "Olsa iyi olur" olarak plana eklenebilir.

### [D-3] Yaş uyarısı rapor saatini UTC varsayımıyla yorumluyor
- **Önem / güven:** Düşük / Orta · **Boyut:** veri
- **Konum:** `ui/report_flags._parse_time`.
- **Etki:** Saat dilimi olmayan zaman damgası UTC kabul ediliyor. Bot her zaman `+03:00` ile yazdığı için üretimde etkisi yok. Elle oluşturulmuş eski bir kayıtta yaş en fazla 3 saat sapabilir.
