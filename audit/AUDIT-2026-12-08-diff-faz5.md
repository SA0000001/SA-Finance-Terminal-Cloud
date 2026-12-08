# Denetim Raporu — SA Finance Terminal (Cloud) · Faz 5 diff

- **Tarih:** 2026-12-08
- **Kapsam:** diff. Faz 5 değişiklikleri (Faz 1–4 üzerine, commit edilmemiş).
  - Yeni: `domain/formatting.py`, `tests/test_presentation_missing.py` (29 test).
  - Değişen kod: `domain/analytics.py`, `domain/market_brief.py`, `domain/signals.py`, `services/health.py`, `services/market_data.py`, `services/ai_service.py`, `prompts/strategy_report.py`, `notify.py`, `app.py`, `ui/components.py`, `ui/layout.py`.
- **Denetlenen boyutlar:** ux (eksik veri gösterimi), mantık (karar donukluğu, D4), veri (yer tutucu ve `None` yayılımı), test.
- **Atlananlar:**
  - quant: skor formülü değişmedi. Yalnızca dışa verilen gösterim alanları `None` oldu; altın test yeşil.
  - güvenlik ve performans: yeni ağ çağrısı, sır ya da girdi yüzeyi yok.
- **Genel karar:** **Hazır.** Kritik ya da Yüksek bulgu yok.

## Özet

| Önem | Kök neden | Tekil bulgu |
|---|---|---|
| Kritik | 0 | 0 |
| Yüksek | 0 | 0 |
| Orta | 0 | 0 |
| Düşük | – | 3 |
| Olası | – | 1 |

Faz 4 denetimindeki **O-1** (kullanılamaz skorun "0/100" ya da "100" basılabilmesi) bu fazda kapandı.

## Çalıştırılan kontroller

| Komut | Sonuç |
|---|---|
| `pytest` | 2097 geçti, 7 xfail (Faz 8), 0 başarısız. Faz 4 sonunda 2068 idi. |
| `pytest tests/test_decision_freeze.py` | Yeşil (D4) |
| `ruff check domain services tests` / `black --check …` | Temiz |
| `ruff check app.py notify.py prompts ui` | Bu fazın eklediği uyarı yok. Bu fazın kullanılmaz bıraktığı `pandas` ve `is_missing` importları kaldırıldı. Kalan 38 uyarı eskiden beri var (Faz 7). |
| Kırmızı aşama | Testler önce `ImportError` verdi (`domain.formatting` yoktu). Ardından 5 metin testi ve UI testi kırmızıydı: "50/100", "0/100", "Ana surucu: Liquidity", CNN "0/100", `int(None)` çökmesi ve ">NEUTRAL<". |
| `data={}` uçtan uca tarama (scratch, AppTest) | Etiketler çıkarıldıktan sonra ekran metninde `\d+/100` taraması yapıldı. Bu, testin ilk regex'inin kaçırdığı iki kalıntıyı buldu: MQS/EWS bloğundaki "— /100 · Veri yok" eki ve kullanılamaz faktör kartındaki "Trend 0". İkisi de düzeltildi; test bu tarama ile güçlendirildi. |
| Arşiv geriye dönük uyumu | `parse_number("—")` `None` döner. Böylece `load_regime_history`, kullanılamaz bir günü sahte 0 noktası yerine boşluk olarak gösterir. Eski arşivlerdeki sayısal skorlar aynen okunur (`test_reports.py` yeşil). |

## Kabul kriterleri eşlemesi

| Kriter | Test |
|---|---|
| Telegram: `data={}` → "50/100", "Ana surucu: Liquidity" ve "NEUTRAL" yok; "—" var | `test_telegram_summary_no_fake_numbers` |
| Yedek rapor sahte sürücü üretmez | `test_fallback_report_no_fake_driver` (terminal raporu ve x_thread) |
| Prompt: CNN yolunda "0/100" yok | `test_prompt_stock_fng_components_omitted_when_unknown`, `test_prompt_has_no_fake_scores_when_unavailable` |
| Hisse F&G bileşenleri bilinmiyorsa `None` | `test_stock_fng_cnn_components_are_none`, `test_stock_fng_error_path_is_none` |
| Risk On/Off kullanılamazken `UNKNOWN` | `test_risk_on_off_unknown_when_no_data` |
| UI panelleri "—" ve "Veri yok" basar, `width:50%` basmaz | `test_ui_panels_render_placeholder_for_unavailable`: tüm uygulama AppTest ile ağsız çalışır. Ekranda hiç `N/100`, "— /100", "Trend 0", ">NEUTRAL<" ya da ">LIVE<" yoktur. |
| Tek yer tutucu; `_why` negatif değeri korur | `test_single_placeholder_constant`: beş modül aynı nesneyi kullanır; "BTC −3.20%" ve "BTC -3.20%" listede kalır. |
| Kullanılamaz rejimde sürücü yok | `test_unavailable_regime_has_no_drivers`, `test_mqs_ews_unavailable_flags` |
| ETH proxy "≈ tahmini" | `test_ui_risk_panel_marks_eth_proxy_estimated` |
| LIVE ve "son güncelleme" gerçek veri yaşından | `test_data_freshness_from_health`, `test_ui_full_data_shows_live_and_scores` |
| Tam veride sayılar görünür (gerileme koruması) | `test_ui_full_data_shows_live_and_scores`, `test_full_data_panels_still_show_numbers` |
| Altın test yeşil (D4) | `tests/test_decision_freeze.py` |

## Davranış değişiklikleri (yalnızca eksik veride; tam veride çıktı aynı)

1. **Tek yer tutucu "—"** (`domain/formatting.PLACEHOLDER`).
   - `analytics`, `market_brief`, `signals`, `market_data` ve `ui.components` artık aynı sabiti kullanıyor.
   - Eski "-" ve "N/A" metinleri yalnızca değerin tamamıysa eksik sayılır. Negatif sayılar eksik sayılmaz.
2. **Dışa verilen alanlar `None` oluyor:**
   - Rejim kullanılamazken `dominant_driver` ve `weakest_driver`.
   - Hiç bileşen gözlenmemişse MQS/EWS `strongest` ve `weakest`.
   - Risk On/Off kullanılamazken `global_score`, `strict_score` ve `live_score`.
   - Gözlemsiz bölgenin `score` alanı.
   - Hisse F&G'de CNN yolu ve hata yollarındaki bileşen alanları.

   Yeni `available` bayrakları: MQS, EWS, Risk On/Off ve bölge. Karar kapıları iç sayısal değerlerle hesaplanmaya devam ediyor; `None` yalnızca dışa verilen gösterim alanlarında.
3. **Risk On/Off veri yokken:** `strict_signal` ve `side_bias` artık `UNKNOWN` (önce NEUTRAL). Playbook metni "no read · insufficient cross-asset coverage".
4. **Belirleyici faktör metinleri:** kullanılamaz bloğun en kötü durum skoru gözlenmiş gibi yazılmaz (önce "MQS düşük (0/100)"). Kararın kendisi değişmedi.
5. **Kayıt JSON'u:** rejim kullanılamazken `regime.score` ve `regime.confidence` "—" olur (önce "0", Faz 4 öncesinde "50").
6. **Başlık "son güncelleme":** en yeni başarılı çekimin İstanbul saatidir; önce sayfanın açıldığı andı. Hiç başarılı çekim yoksa "—".
   - Risk On/Off pill'i: veri 15 dakikadan tazeyse "LIVE", daha eskiyse "GECİKMELİ · N dk", hiç yoksa "VERİ YOK".

## Bulgular

### [D-1] On-Chain sekmesi hâlâ "N/A" yer tutucusunu kullanıyor
- **Önem / güven:** Düşük / Yüksek · **Boyut:** ux
- **Konum:** `ui/onchain_tab.py` (38 geçiş). Plan Faz 5 yalnızca Atlas on-chain bölümünü saydığı için kapsam dışı bırakıldı.
- **Etki:** Değer eksik olarak belli ediliyor; yalnızca iki farklı yer tutucu var (P16 tutarlılığı). Sahte sayı yok.
- **Öneri:** Faz 7 temizliğinde `fmt_value` ile değiştirilsin.

### [D-2] Kullanılamaz faktörde "Short yalnizca — tarafindaki bozulma…" cümlesi kuruluşça tuhaf
- **Önem / güven:** Düşük / Yüksek · **Boyut:** ux
- **Konum:** `services/ai_service._fallback_terminal_report`.
- **Etki:** Sahte sürücü yok, ama cümle akıcı değil. Bu metin yalnızca yedek (şablon) bültende görünüyor.
- **Öneri:** Faz 6'da (şablon metin rozeti) zayıf halka yokken bu cümle atlanabilir.

### [D-3] `data_freshness` tek bir taze kaynakla "LIVE" diyebilir
- **Önem / güven:** Düşük / Orta · **Boyut:** veri
- **Konum:** `services/health.data_freshness`: en yeni başarılı çekim esas alınıyor.
- **Etki:** Kaynakların çoğu bayatken bir kaynak tazeyse pill "LIVE" görünür. Kaynak başına bayatlık zaten sağlık panelinde ve skor kapsamında görünüyor.
- **Öneri:** Gerekirse ileride "kritik kaynakların en eskisi" kuralına geçilebilir. Plan bunu istemediği için eklenmedi.

## Olası bulgular (teyit edilemedi)
- **[P-1]** Streamlit önbelleği (`load_terminal_data` TTL) açıkken "son güncelleme" önbelleğe alınan çekimin zamanını gösterir. Bu doğru davranıştır, ama kullanıcı sayfayı yenileyince saatin değişmesini bekleyebilir.
  - **Teyit için:** Üretimde bir yenileme sonrası başlık saati ile sağlık panelindeki `last_success_at` karşılaştırılmalı.
