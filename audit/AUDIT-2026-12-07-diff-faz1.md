# Denetim Raporu — SA Finance Terminal (Cloud) · Faz 1 diff

- **Tarih:** 2026-12-07
- **Kapsam:** diff — commit edilmemiş Faz 1 değişiklikleri (`babfc91` üzerine): `services/auth.py` (yeni), `app.py`, `notify.py`, `services/ai_service.py`, `services/http_utils.py`, `services/preferences.py`, `ui/onchain_tab.py`, `.streamlit/config.toml` (yeni), testler (`tests/test_auth.py`, `tests/test_http_utils.py`, `tests/test_ai_client_limits.py`, `tests/test_decision_freeze.py` + `tests/fixtures/freeze/`, `tests/test_notify.py`, `tests/test_preferences.py`).
- **Denetlenen boyutlar:** güvenlik, mantık, test, ux · **Atlananlar:** quant (bu diff hesap koduna dokunmuyor; donma altın testle doğrulandı), performans (yeni ağ çağrısı yok), veri (kaynak koduna dokunulmadı), mimari (tek yeni modül; katman kuralına uygun)
- **Genel karar:** **Koşullu hazır** — Kritik/Yüksek bulgu yok; bir Orta bulgu (URL sonundaki bot token'ı maskelenmiyor) aynı faz içinde düzeltilmeli.

## Özet

| Önem | Kök neden | Tekil bulgu |
|---|---|---|
| Kritik | 0 | 0 |
| Yüksek | 0 | 0 |
| Orta | 0 | 1 |
| Düşük | – | 3 |
| Olası | – | 1 |

## Kök nedenler
Yok.

## Çalıştırılan kontroller

| Komut | Sonuç |
|---|---|
| `pytest` | 214 geçti (193 eski + 21 yeni), 0 başarısız |
| `ruff check domain services tests` | Temiz |
| `black --check domain services tests` | Temiz (`tests/test_decision_freeze.py` biçimlendirildi) |
| `ruff check app.py notify.py ui/onchain_tab.py` | Diff'in eklediği yeni uyarı yok; mevcut 38 uyarı önceden vardı (Faz 7, D-11) |
| Mutasyon kontrolü: `_funding_score` sonucuna +1 eklenince altın test snapshot'ı | Eşitlik bozuldu → altın test formül değişikliğini yakalıyor |
| `redact_secrets` kenar durumları (scratch script) | `/bot<t>/…` maskeleniyor; URL sonundaki `/bot<t>` maskelenmiyor (O-1) |
| `git status --ignored` | Testler proje klasörüne yeni dosya bırakmadı |

Kurulan izole ortamlar: mevcut scratchpad venv (`C:\Users\serha\AppData\Local\Temp\claude\s\224941646464\scratchpad\venv`); yeni paket yok.

## Önem kalibrasyonu
- O-1, Orta olarak bırakıldı. Gerçek istisna metinlerinde token her zaman `/sendMessage` ya da `/deleteMessage` ile birlikte geçiyor, bu yüzden bugün sızıntı yok. Yine de kural (P9) eksik kapsıyor.

## Bulgular

### [O-1] URL sonunda bulunan (arkasında `/` olmayan) bot token'ı maskelenmiyor
- **Önem / güven:** Orta / Yüksek
- **Boyut:** güvenlik · **Kök neden:** –
- **Konum:** `services/http_utils.py` (`_TELEGRAM_BOT_PATH_RE = r"(/bot)[^/\s'\"]+(/)"`)
- **Kanıt:** `redact_secrets("https://api.telegram.org/bot123:ABC")` → `'https://api.telegram.org/bot123:ABC'` (değişmeden).
- **Etki:** Token URL'nin sonunda geçerse (ör. bir log satırı ya da başka bir uç nokta biçimi) maskelenmeden kalır.
- **Önerilen düzeltme:** Desenin sonunu `(?=[/\s'\"?#]|$)` ileri bakışıyla bitirmek ve testi eklemek.
- **Doğrulama:** Scratch script ile.

### [D-1] Tek kota birimi birden fazla ücretli HTTP isteğine yol açabiliyor
- **Önem / güven:** Düşük / Yüksek · **Boyut:** güvenlik/maliyet
- **Konum:** `app.py` `_call_strategy_report` (TypeError'da ikinci çağrı) ve `services/ai_service.py` (`max_retries=1`)
- **Kanıt:** `run_rate_limited` bir hak düşüyor. İçeride TypeError olursa ikinci `generate_strategy_report` çağrısı yapılıyor ve her biri SDK retry'ı ile en fazla 2 HTTP isteği atabiliyor, toplam 4 istek.
- **Etki:** Saatlik sınır pratikte 6 değil 24 isteğe kadar çıkabilir. Tek kullanıcıda düşük risk.
- **Önerilen düzeltme:** Faz 6'da (O-9) TypeError ile yeniden deneme kaldırılınca kapanır.

### [D-2] `test_freeze_inputs_are_full_and_fresh` kapsam kontrolünde iki birimi birden kabul ediyor
- **Önem / güven:** Düşük / Yüksek · **Boyut:** test
- **Konum:** `tests/test_decision_freeze.py` (`coverage_pct == 100.0 or coverage_pct == 1.0`)
- **Etki:** Gevşek bir assert. Gerçek değer 100.0; birim değişirse test bunu yakalamaz.
- **Önerilen düzeltme:** `== 100.0` olarak sıkılaştırmak.

### [D-3] Saatlik sınır süreç geneli (tüm oturumlar ortak)
- **Önem / güven:** Düşük / Yüksek · **Boyut:** ux
- **Konum:** `services/auth.py` (`get_llm_limiter`, `st.cache_resource`)
- **Etki:** Tek kullanıcıda (D1) beklenen davranış. Uygulama başkalarına açılırsa kullanıcı başına sınır gerekir. Streamlit Cloud uygulamayı yeniden başlatınca sayaç sıfırlanır.
- **Önerilen düzeltme:** Şimdilik yok; çok kullanıcılı fazda ele alınmalı.

## Olası bulgular (teyit edilemedi)
- **[P-1]** Streamlit Cloud'da `.streamlit/config.toml` içindeki `client.showErrorDetails = "none"` ayarının etkin olduğu. Teyit için gereken: deploy sonrası bilerek hata üreten bir sayfada traceback'in görünmediğini gözlemlemek.

## Belirsiz gereksinimler
- Yok.

## Güçlü yönler
- Parola kapısı veri çeken her koddan önce çalışıyor. Parolasız oturumda `load_terminal_data` hiç çağrılmıyor (AppTest ile doğrulandı). Sır tanımlı değilse uygulama kapalı kalıyor.
- Karşılaştırma `hmac.compare_digest` ile sabit zamanlı yapılıyor; boş parola hiçbir zaman eşleşmiyor.
- Hız sınırı çağrıdan önce uygulanıyor; hata veren çağrı hakkı iade etmiyor.
- Altın test 6 tam-veri senaryosunda (GO, SELECTIVE, NO TRADE) ve on-chain'de çıktıyı sabitliyor; mutasyonu yakalıyor.

## Önceliklendirilmiş düzeltme planı
1. **O-1:** Faz 1 içinde düzeltilecek. Önce yazılacak test: `test_redact_telegram_bot_token_at_url_end`.
2. **D-2:** Faz 1 içinde, tek satır.
3. **D-1:** Faz 6'ya bırakıldı (O-9 ile kapanacak).

## Takip (2026-12-07)
- **O-1 düzeltildi:** desen token biçimine bağlandı (`/bot<sayı>:<token>`); `test_redact_telegram_bot_token_at_url_end` ve `test_redact_does_not_touch_words_starting_with_bot` yeşil.
- **D-2 düzeltildi:** `coverage_pct == 100.0`.
- D-1 Faz 6'ya, D-3 çok kullanıcılı faza bırakıldı.
