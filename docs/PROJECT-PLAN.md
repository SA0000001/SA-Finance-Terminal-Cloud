# SA Finance Terminal (Cloud) — Proje Planı

- **Tarih:** 2026-12-07 · **Sürüm:** 2
- **Durum:** Onaylandı (öncelik sırası ve kullanıcı kararları D1–D4, 2026-12-07)
- **Kaynak:** [audit/AUDIT-2026-12-07.md](../audit/AUDIT-2026-12-07.md). Bu plan mevcut kodun düzeltme ve sağlamlaştırma planıdır; yeni özellik eklemez.

## 1. Amaç
SA Finance Terminal; kripto ve makro piyasayı izleyen proje sahibine (şimdilik tek kullanıcı) tek bir rejim skoru, karar kartı, faktör skorları, on-chain BTC skoru ve günde iki kez Telegram'a giden AI bülteni sunar. Bugünkü sorun, eksik veya bozuk veride bu çıktıların gerçekmiş gibi görünen sahte değerler üretmesi, bülten arşivinin tarih ve slot hatalarıyla bozulması ve ücretli işlemlerin korumasız olmasıdır. Planın çıktısı: aynı ekranlar ve bülten, ama eksik veriyi dürüstçe "—" olarak gösteren, kaynak sağlığını doğru raporlayan, arşivi kayıpsız tutan ve tamamı parola kapısının arkasında olan bir uygulama.

## 2. Varsayımlar
### Kullanıcı kararları (2026-12-07)
- **D1 — Uygulamayı şimdilik yalnızca proje sahibi kullanır.** Uygulama Streamlit Community Cloud'da kalır, ama URL'yi bilen herkes erişebildiği için **uygulamanın tamamı** tek bir parola kapısının (`APP_PASSWORD`) arkasına alınır. Parola girilmeden hiçbir veri çekilmez ve hiçbir ekran render edilmez. Sır tanımlı değilse uygulama açılmaz (güvenli varsayılan). Tek kullanıcı olduğu için ayrı yönetici rolü ve oturum başına tercih ayrımı gerekmez. Ücretli LLM çağrısı için saatlik sınır yine de kalır (yanlışlıkla tekrarlanan tıklamaya karşı). Ek önlem olarak Streamlit Cloud ayarlarından uygulamanın "private" (yalnızca davetli görüntüleyici) yapılması önerilir; bu işi proje sahibi kendisi yapar.
- **D2 — Arşivde günde tek kayıt tutulur: akşam bülteni (2245).** Dosya adı `<planlanan tarih>_2245.json` olur; planlanan tarih slotun Europe/Istanbul takvimindeki günüdür (gece yarısını geçen gecikmeli çalışma önceki güne yazılır). Aynı planlanan gün için yeniden çalıştırma (ör. manuel tetikleme) o günün kaydını atomik olarak değiştirir; başka bir günün kaydı asla ezilmez. 1630 bülteni arşive girmez, yalnızca `latest_1630.json` olarak tutulur. Sparkline günde bir nokta gösterir; boş günler boşluk olarak görünür.
- **D3 — TradingView WebSocket yolu kalır.** `websocket-client` bağımlılığı sabit sürümle eklenir; zaman aşımında soket kapatılır. Paket yoksa sağlık kaydı FAIL olur, sessizce `[]` dönmez.
- **D4 — Karar mantığı kalibrasyona (Faz 8) kadar dondurulur.** Ağırlıklar, eşikler, skor formülleri, fragility, MQS/EWS ve karar kapıları değişmez. **Yorum (planın uyguladığı biçim):** Faz 3–6'daki düzeltmeler yalnızca bir girdi eksik, bayat, tahmini ya da hatalıyken devreye girer (P1/P2 hata düzeltmesi). Veri tam ve güncelken çıktı birebir aynı kalır. Bu kural Faz 1'de yazılacak altın testle (`tests/test_decision_freeze.py`) her fazda korunur. Bu yorum yanlışsa (yani eksik veri davranışı da dondurulsun isteniyorsa), Faz 3–5 yalnızca gösterim ve uyarıya indirgenir.

### Diğer varsayımlar
- **V5 — Streamlit Community Cloud ve GitHub Actions cron'u kalır.** Barındırma ve zamanlama değişmez.

## 3. Gereksinimler
### Olmazsa olmaz
- **G1 — Uygulamanın tamamı parola arkasında.** Parolasız ziyaretçi hiçbir veri göremez, LLM çağrısı tetikleyemez, önbelleği silemez, tercih değiştiremez (D1). (KN-5: K-7, Y-8, O-7)
- **G2 — Sırlar hiçbir çıktıya sızmaz.** Telegram bildirimleri, UI hata mesajları ve loglar dahil. (Y-7, D-14)
- **G3 — Bülten slotu ve arşiv tarihi doğru, arşiv kayıpsız.** Gecikmeli çalışma doğru slota ve doğru güne yazılır; arşivde her gün için tek akşam kaydı olur (D2); hiçbir kayıt başka bir günün kaydını ezmez; üst üste binen çalışmalar raporu kaybetmez. (KN-4: K-5, K-6, O-3…O-6)
- **G3b — Karar mantığı donuk.** Veri tam ve güncelken skorlar ve karar, bu plandaki hiçbir fazdan önce/sonra değişmez (D4).
- **G4 — Hata ve şema değişikliği sahte değer üretmez ve sağlık OK görünmez.** (KN-3: K-4, Y-5, Y-6, O-2, D-1, D-2)
- **G5 — Eksik, bayat veya tahmini girdi skoru, kapsamı ya da kararı yükseltemez.** (KN-1: K-1, Y-1, Y-2, Y-3)
- **G6 — Kullanılamayan değer hiçbir çıktıda sayı olarak görünmez.** Telegram, AI yedek metni, LLM prompt'u ve UI'de "—" ya da "Veri yok" yazar. (KN-2: K-2, K-3, Y-4, O-1)
- **G7 — AI raporunun yedek ve doğrulama bayrakları kullanıcıya görünür; karar kartı "kalibre edilmemiş · yatırım tavsiyesi değildir" notunu taşır.** (KN-6: Y-9, O-8, O-9; Y-10)
- **G8 — Kritik yollar testli.** notify kalıcılığı, slot çözümleme, kaynak hata yolları ve UI kapıları.
### Olsa iyi olur
- **G9 — Temizlik:** ölü kod, bağımlılık kilidi, tüm repoda lint, README, performans (TTL, deadline, arşiv önbelleği), veri tanımı tutarlılığı. (O-14…O-24, D-3…D-13)
- **G10 — Kalibrasyon:** tarihsel (walk-forward) doğrulama altyapısı, ardından karar kapılarının ve on-chain bileşenlerinin sadeleştirilmesi. (KN-7)
### Kapsam dışı
- Yeni veri kaynağı, yeni metrik veya yeni sekme: bu plan yalnızca doğruluk ve güvenilirlik içindir.
- FastAPI veya başka bir çatıya geçiş (bkz. K1).
- Kullanıcı hesabı, roller ve çoklu kullanıcı desteği: şimdilik tek kullanıcı, tek parola (D1). Uygulama ileride başkalarına açılırsa rol ayrımı ve oturum başına tercih yeni faz olarak planlanır.
- Karar kapıları, ağırlıklar, eşikler ve formüllerde değişiklik: Faz 8 kalibrasyonuna kadar donuk (D4).
- Pozisyon boyutu ya da al/sat önerisi (SA-20 ile bilerek kaldırıldı).

### İşlevsel olmayan
- **Performans:** sıcak önbellekte bir rerun < 1 sn. Soğuk önbellekte tüm kaynaklar zaman aşımına düşse bile `load_terminal_data` ≤ 60 sn (bugün yaklaşık 412 sn; Faz 7).
- **Güvenlik:** `APP_PASSWORD` yalnızca `st.secrets` veya ortam değişkeninden gelir. Parola doğrulanmadan `load_terminal_data` dahil hiçbir veri çağrısı yapılmaz. LLM çağrısı saatte en fazla 6 olur (`st.cache_resource` sayacı).
- **Platform:** Streamlit Community Cloud (Python 3.12), GitHub Actions ubuntu-latest.

## 4. Kararlar
| # | Karar | Gerekçe | Reddedilen alternatif ve nedeni |
|---|---|---|---|
| K1 | Streamlit'te kalınır | Tek kullanıcılı kişisel pano (D1) — varsayılan yığınla uyumlu; mevcut 19 bin satırlık uygulama çalışıyor | FastAPI + web arayüzü — yeniden yazım maliyeti, bu plandaki hataları çözmez |
| K2 | Uygulamanın tamamı tek parola kapısının arkasında: `APP_PASSWORD` + `hmac.compare_digest`, `app.py` içinde her şeyden önce; doğrulanınca `st.session_state` içinde tutulur | D1: tek kullanıcı, URL herkese açık; en basit güvenli çözüm; sır yoksa uygulama açılmaz | Yalnızca ücretli butonları kilitlemek — veri ve kaynak kotası yine açık kalır; Streamlit Cloud "private app" tek başına — repo/ayar değişikliğiyle sessizce açılabilir, uygulama içi kapı ek savunma katmanı |
| K3 | Slot `github.event.schedule` değerinden, arşiv tarihi slotun planlanan Istanbul gününden alınır | P6: tarih veriden ve tanımlı saat diliminden gelir; cron 4–11 saat gecikebiliyor | Saat aralığından tahmin — gecikme payı her zaman aşılabilir |
| K4 | Workflow'da `concurrency: bulletin` grubu (`cancel-in-progress: false`) ve push öncesi `git pull --rebase` | P15: üst üste binen çalışma rapor kaybetmez | Kilit dosyası — git üzerinde yarışa açık |
| K5 | Rapor yazmaları geçici dosya + `os.replace`. Arşiv anahtarı = planlanan gün; aynı planlanan gün için yeni çalışma o günün kaydını değiştirir, başka günün kaydına dokunmaz (D2) | Atomik yazma; günde tek kayıt; veri kaybı yok | Çalışma tarihine göre ad — bugünkü hatanın kendisi; son ekli çoklu kayıt — D2 günde tek kayıt istiyor |
| K6 | "Tanınmayan veya eksik yanıt = istisna = FAIL" kuralı; sabit varsayılan değer (1, 0, ".") yasak | P1, P4 | Varsayılan değer + uyarı — uyarı kaybolur, sayı kalır |
| K7 | Sağlık adları çağrı yolu başına benzersiz (ör. `CoinGecko Global (mcap)`, `CoinGecko Global (usdt)`) | Y-5: aynı ad başka yolun hatasını örtüyor | Ortak ad + birleştirme kuralı — kırılgan |
| K8 | Metrik kullanılabilirliği tek kapıda: bayat (yaş sınırı aşıldı), tahmini (proxy) ve yedek-yanlı değer `available=False` ya da kısmi kapsam sayılır; `MIN_FACTOR_COVERAGE` istisnasız tüm faktörlere uygulanır | P2: eksik veri kararı agresifleştiremez | Faktör başına özel kural — participation'daki hata tam olarak buydu |
| K9 | Stable dahil yedek BTC-dışı pay oranı skora girmez (kullanılamaz sayılır); ETH proxy yalnızca "≈ tahmini" işaretiyle gösterilir, kapsam ve uyum sayımlarına girmez | P5: yedek aynı tanımı kullanmıyorsa kullanılmaz | Ayrı bant kalibre etmek — kalibrasyon verisi yok (Faz 8) |
| K10 | Kullanılamayan değer için tek biçimlendirici `domain/formatting.py` (`fmt_score`, `fmt_value`, ortak `PLACEHOLDER = "—"`); Telegram, prompt, yedek metin ve UI bunu kullanır | P1, P16, P17; iki farklı yer tutucu ("-" ve "—") hatası | Her çıktıda ayrı kontrol — bugünkü dağınıklık |
| K11 | AI rapor normalize işlemi tek fonksiyon: `services/ai_service.normalize_report_payload`; UI ve notify ortak kullanır | O-8: kopyalar farklılaşmış | İki kopyayı senkron tutmak |
| K12 | Tercih dosyası (`.local_state/preferences.json`) tek kullanıcı için kalır, şema doğrulamasıyla okunur; redeploy'da kaybolabileceği README'de yazılır | D1: tek kullanıcı, paylaşım sorunu parola kapısıyla ortadan kalkar | Oturum başına tercih — tek kullanıcıda gereksiz; uygulama başkalarına açılırsa yeniden ele alınır |
| K13 | Bağımlılıklar `requirements.in` → `pip-compile` ile `requirements.txt` kilidi; `websocket-client` eklenir | P14; eksik bağımlılık fark edilmedi | `>=` serbest sürümler — tekrarlanamaz kurulum |
| K14 | Nicel doğrulama `sa:quant-validator` ile `tests/quant/` altında | Skor motoru testleri gevşek aralıklı; metamorfik ve oracle testleri gerekli | Yalnızca birim testleri |
| K15 | Karar mantığı donuk (D4); KN-7 yeniden tasarımı yalnızca walk-forward doğrulamadan ve kullanıcı onayından sonra | Kalibrasyon verisi olmadan yapılan değişiklik yeni bir sezgisel kural olur | Hemen sadeleştirmek |
| K16 | Donma, altın testle korunur: sabit "tam ve güncel veri" fikstürleri (en az 5 senaryo: GO, SELECTIVE, risk-off, yüksek fragility, on-chain tam) için `build_analytics_payload` ve `build_onchain_analytics` çıktısındaki skorlar, faktör skorları, MQS/EWS/fragility ve karar Faz 1 başında kaydedilir; sonraki her fazda birebir eşit olmalı | D4 doğrulanabilir olur; eksik-veri düzeltmeleri tam veride iz bırakmaz | Gözle karşılaştırma — sessiz kayma yakalanmaz |

## 5. Mimari
Mevcut yapı korunur; yalnızca aşağıdaki değişiklikler ve yeni modüller eklenir.

### Modüller
| Modül | Sorumluluk | Bağımlı olduğu | Değişiklik |
|---|---|---|---|
| `domain/analytics.py` | Skor motoru (saf) | `domain/thresholds`, `domain/parsers` | Faz 4: tek kullanılabilirlik kapısı (K8, K9) |
| `domain/onchain_analytics.py` | On-chain skoru (saf) | — | Faz 4: bayat kolon NaN; stale ↔ as-of |
| `domain/formatting.py` (yeni) | `PLACEHOLDER`, `fmt_score`, `fmt_value`, risk-yönlü renk | — | Faz 5 (K10) |
| `services/market_data.py` | Kaynak çekme, şema doğrulama, sağlık | `services/http_utils`, `services/health` | Faz 3: K6, K7; Faz 7: ölü kod, deadline, TTL |
| `services/http_utils.py` | HTTP, retry, sır maskeleme | — | Faz 1: `/bot<token>/` maskeleme; Faz 7: 429/Retry-After |
| `services/ai_service.py` | LLM çağrısı, rapor normalize | — | Faz 1: timeout; Faz 6: `normalize_report_payload` (K11) |
| `services/reports.py` (yeni) | Rapor kaydet/yükle/arşiv (atomik), slot ve tarih çözümleme | — | Faz 2: notify ve app buradan okur |
| `services/auth.py` (yeni) | Uygulama parola kapısı, LLM hız limiti | `st.secrets` | Faz 1 (K2) |
| `notify.py` | Cron bülten orkestrasyonu | `services/*`, `domain/*` | Faz 2: üst seviye hata yakalama; `services/reports` kullanımı |
| `app.py`, `ui/*` | Gösterim | `domain/formatting`, `services/auth` | Faz 1, 5, 6 |
| `tests/test_decision_freeze.py` + `tests/fixtures/freeze/` (yeni) | Altın test: tam veride skor ve karar donuk (K16) | `domain/*` | Faz 1'de kaydedilir, her fazda koşar |

### Veri akışı
```
Kaynaklar (TradingView/Jina, CoinGecko, Coinpaprika, yFinance, OKX/Gate.io, FRED, Farside, RSS, Coin Metrics)
  → services/market_data · onchain_data (şema doğrula → değer + kaynak + zaman damgası; hata = FAIL sağlık kaydı)
  → domain/analytics · onchain_analytics (kullanılabilirlik kapısı → skor, kapsam, karar; eksik = None)
  → domain/formatting (None → "—")
  → UI (Streamlit)  |  notify → services/reports (atomik JSON, slot/tarih) → Telegram + git (reports/)
```

### Veri modeli
- **Metrik:** `{label, value(str|None), score(0–100|None), available(bool), coverage(0–1), estimated(bool), source, as_of}`.
- **Faktör:** `{score|None, available, coverage, contribution_raw, …}`.
- **Rapor JSON** (`reports/latest_<slot>.json`, `reports/archive/<YYYY-MM-DD>_2245.json`): `schema_version` alanı 3 olur (bugün 2); `scheduled_date`, `slot`, `generated_at` (ISO, +03:00), `fallback_used`, `fallback_reason`, `validation_warnings` alanları eklenir. Eski dosyalar okunabilir kalır (geri uyumlu okuma).

### Uygulanan tasarım ilkeleri
- **P1** Eksik veri `None`; 50, 0 ya da 1.0 varsayılanı yok (Faz 3, 4, 5).
- **P2** Girdi silmek, bayatlatmak veya proxy kullanmak skoru ve kapsamı artıramaz; metamorfik testle korunur (Faz 4).
- **P3** Bayat kolon ve bayat ETF akışı hesaba girmez, UI'de bayat görünür (Faz 4, 7).
- **P4** Hata, şema değişikliği veya ImportError FAIL sağlık kaydıdır (Faz 3).
- **P5** Yedek aynı tanımı kullanmıyorsa skora girmez (K9; NASDAQ/OTHERS tanım farkı Faz 7).
- **P6** Arşiv tarihi planlanan slottan gelir; günde tek akşam kaydı (Faz 2, D2).
- **P7** Mevcut durum korunur (MVRV-Z genişleyen std, iz süren pencereler); Faz 8 walk-forward'da zorunlu.
- **P9** Telegram, UI ve log çıktılarında maskeleme (Faz 1).
- **P10** Uygulamanın tamamı parola kapısı arkasında; LLM çağrısına saatlik sınır (Faz 1, D1).
- **P11** Şimdilik uygulanmaz: tek kullanıcı (D1). Uygulama başkalarına açılırsa zorunlu olur.
- **P12** notify `main()` üst seviyede yakalanır; paralel görev istisnaları sağlık kaydına düşer (Faz 2, 3).
- **P13** Fonksiyon başına toplam süre bütçesi; 429'da retry yok (Faz 7).
- **P14** Kilitli bağımlılıklar, `websocket-client` eklenir (Faz 7; acil kısmı Faz 3).
- **P15** Workflow concurrency + rebase; atomik yazma (Faz 2).
- **P16** Renk ve format tek modülde (Faz 5, 7).
- **P17** "LIVE" ve "son güncelleme" gerçek veri yaşından; tahmini değerler işaretli (Faz 5, 7).
- **P8 uygulanmaz:** para ya da muhasebe hesabı yok; oranlar gösterim amaçlı float olarak kalır.

## 6. Veri kaynakları ve hata davranışı
| Kaynak | Veri | Sıklık (TTL) | Maliyet/limit | Hata/şema değişikliği olursa (hedef) | Yedek (aynı tanımla mı?) |
|---|---|---|---|---|---|
| TradingView (WebSocket) | Endeks, FX, emtia günlük bar | 300 sn | Ücretsiz | FAIL; bar tarihi > 3 iş günü ise bayat; aynı `t` tekrarları ayıklanır | yFinance — **hayır** (NASDAQ: NDX ↔ IXIC; emtia `_C` gün içi). Faz 7'de tanım eşitlenir, eşitlenemeyen alanda yedek kullanılmaz |
| TradingView (r.jina.ai) | TOTAL/TOTAL2/TOTAL3/OTHERS, BTC.D, ETH.D, USDT.D | 30 → 300 sn (Faz 7) | Anahtarsız 429; `JINA_API_KEY` isteğe bağlı | Ayrıştırma hatası FAIL (bugün doğru) | CoinGecko Global — **kısmen** (OTHERS evreni farklı) → OTHERS yedekte kullanılmaz |
| CoinGecko / Coinpaprika | Market cap, top10, stablecoin | 300 sn | Ücretsiz, 429 | FAIL; benzersiz sağlık adı (K7) | Birbirinin yedeği |
| DeFiLlama | Stablecoin arzı | 300 sn | Ücretsiz | FAIL → stable payı bilinmiyor → BTC-dışı pay kullanılamaz (K9) | STABLE_C_D türetimi (kısmi kapsam) |
| OKX / Gate.io | Funding, OI, L/S, taker | 300 sn | Ücretsiz | Tanınmayan alan ya da short=0 → `ValueError` → Gate.io → yer tutucu (K6) | Gate.io — evet (`lsr_account`) |
| yFinance | Breadth ETF'leri, korelasyon, yedek kotasyonlar | 300 sn | Rate-limit (Actions IP) | Sembol başına `Exception` → FAIL sağlık kaydı (Y-6) | — |
| FRED | M2, FEDFUNDS | 6 sa | Anahtar (`FRED_API_KEY`) | "." değeri ya da ayrıştırma hatası → None + FAIL | — |
| Farside | Spot ETF akışları | 6 sa | Ücretsiz | Kolon değişikliği FAIL (bugün doğru); > 3 ABD iş günü (tatil dahil) bayat | 4 URL, paralel ve kısa timeout (Faz 7) |
| CNN F&G / yFinance | Hisse F&G | 6 sa | Ücretsiz | Bileşen bilinmiyorsa `None`; yedek `period="1y"` | yFinance hesaplaması — **hayır** (farklı yöntem) → kaynak etiketiyle gösterilir |
| Coin Metrics topluluk CSV | MVRV, NUPL, akışlar, hash rate | 1 sa | Ücretsiz | Kolon > `_MAX_COLUMN_LAG_DAYS` → NaN, kapsam düşer; as-of > 3 gün → STALE | — |
| RSS (CoinDesk → CryptoCompare → Cointelegraph) | Haber | 15 dk | `CRYPTOCOMPARE_API_KEY` isteğe bağlı | FAIL → sonraki kaynak | Evet (yalnızca metin) |
| OpenRouter | AI bülteni | İstek başına | **Ücretli** (`OPENROUTER_API_KEY`) | Timeout 60 sn, 1 retry; hata → şablon metin + `fallback_used=True` (görünür) | Kural tabanlı şablon — "Şablon metin" rozeti ile |
| Telegram | Bülten gönderimi | Günde 2 | `TELEGRAM_TOKEN` | Hata metninde token maskelenir; yalnızca istisna türü gönderilir | — |

## 7. Riskler
| Risk | Olasılık | Etki | Önlem |
|---|---|---|---|
| Eksik-veri düzeltmeleri (Faz 3–5) tam veride de çıktıyı değiştirir ve D4 ihlal edilir | Orta | Yüksek | Altın test (K16) her fazda koşar; eşitsizlik fazı kapatmaz |
| Eksik veride skorlar ve karar değişir (bilinçli; P2); kullanıcı "model değişti" sanır | Yüksek | Orta | Replay öncesi/sonrası karşılaştırması (`scripts/replay_validation.py`) yalnızca eksik/bayat senaryolarda fark gösterir; DEĞİŞİKLİK notu |
| Kapsam kapıları sıkılaşınca "VERİ YETERSİZ" sıklaşır | Orta | Orta | Faz 3'teki kaynak sağlığı düzeltmeleri önce yapılır; arşivden VERİ YETERSİZ oranı ölçülür |
| `github.event.schedule` manuel tetiklemede boş | Kesin | Düşük | `workflow_dispatch` girdisi slotu belirler; ikisi de yoksa iş hata verir (sessiz tahmin yok) |
| `websocket-client` eklenince thread ve soket sızıntısı (P-3) | Orta | Orta | Zaman aşımında `ws.close()`; testte thread sayısı ölçülür |
| Mevcut arşiv dosyaları yanlış tarihli | Kesin | Düşük | Geçmiş dosyalar taşınmaz (veri taşıma kullanıcı onayı ister); yeni dosyalar yeni şemayla yazılır, okuyucu ikisini de anlar |
| Parola sızarsa veri ve maliyet riski döner | Düşük | Orta | Saatlik LLM sınırı; parola `st.secrets` içinde, gerekirse değiştirilir; Streamlit Cloud "private app" ek katmanı |
| Yalnızca parola kapısı varken Streamlit sürümünün bir hatası kapıyı atlatır | Düşük | Orta | Kapı her şeyden önce `st.stop()` ile; AppTest ile parolasız oturumda veri çağrısı sayısı 0 doğrulanır |
| Streamlit Cloud her push'ta yeniden deploy edip önbelleği boşaltıyor | Kesin | Düşük | Faz 7'de snapshot'lar commit dışı; raporlar için ayrı dal seçeneği değerlendirilir |

## 8. Aşamalar
Her faz bittiğinde `[x] <tarih> — kanıt: <test adları>` olarak işaretlenir. Faz başında kabul kriterleri önce test olarak (kırmızı) yazılır.

- [x] Faz 1 — Güvenlik ve maliyet koruması · 2026-12-07 — kanıt: `tests/test_decision_freeze.py` (3), `tests/test_auth.py` (8), `tests/test_http_utils.py` (6), `tests/test_ai_client_limits.py`, `tests/test_notify.py::test_failure_notification_has_no_token`, `::test_send_daily_bulletin_failure_note_masks_token`, `tests/test_preferences.py` (+3); pytest 216/216; diff denetimi `audit/AUDIT-2026-12-07-diff-faz1.md` (Kritik/Yüksek yok, O-1 ve D-2 düzeltildi)
- [x] Faz 2 — Bülten slotu, arşiv ve kalıcılık · 2026-12-07 — kanıt: `tests/test_reports.py` (10), `tests/test_workflow.py` (4), `tests/test_notify.py::test_main_sends_failure_notification_on_any_exception`, `::test_main_failure_notification_without_config`, `::test_main_does_not_double_notify_after_send_failure`, `::test_empty_bulletin_is_notified_once`, `::test_report_payload_schema_v3`, `::test_runtime_config_slot_from_schedule`, `::test_save_report_writes_github_output`, `tests/test_ui_overview.py::test_sparkline_shows_gaps_and_last_date`, `tests/test_production_observability.py::test_export_artifacts_never_raises_on_unexpected_error`, `tests/conftest.py` (gerçek `reports/` değişmez); pytest 239/239; diff denetimi `audit/AUDIT-2026-12-07-diff-faz2.md` (Kritik/Yüksek yok). Açık teyit: ilk Actions çalışmasında rebase ve commit mesajı (P-1)
- [x] Faz 3 — Sahte değer yasağı ve dürüst kaynak sağlığı · 2026-12-08 — kanıt: `tests/test_source_failures.py` (25: `test_okx_ls_unknown_schema_is_missing`, `test_okx_ls_zero_short_is_missing`, `test_mcap_fallback_not_yedek_when_mcap_path_failed`, `test_yf_ratelimit_records_health_fail`, `test_fred_dot_value_is_missing`, `test_tv_websocket_import_error_is_fail`, `test_no_constant_fallback_values_in_parsers` …), `tests/test_health.py::test_partial_cleared_after_full_success`, `tests/test_source_fallbacks.py::test_backup_of_other_path_does_not_cover`, `tests/test_decision_freeze.py` yeşil; pytest 266/266; diff denetimi `audit/AUDIT-2026-12-08-diff-faz3.md` (Kritik/Yüksek yok)
- [x] Faz 4 — Skor motoru kullanılabilirlik kapısı + nicel doğrulama · 2026-12-08 — kanıt: `tests/test_score_availability.py` (8: `test_participation_unavailable_below_min_coverage`, `test_eth_proxy_not_counted_as_coverage`, `test_breadth_fallback_does_not_raise_score`, `test_onchain_stale_column_excluded_from_score`, `test_onchain_stale_flag_uses_as_of`, `test_stale_etf_not_used_in_alerts_or_fallback` …), `tests/quant/` (1794 geçti + 7 strict xfail → Faz 8: metamorfik silme/zincir/bayat/vekil, on-chain, 31 oracle), `VALIDATION.md` (replay öncesi/sonrası dahil), `tests/test_decision_freeze.py` yeşil + 300 rastgele tam-veri karşılaştırmasında fark 0; pytest 2068 geçti / 7 xfail; diff denetimi `audit/AUDIT-2026-12-08-diff-faz4.md` (Kritik/Yüksek yok; O-1 Faz 5'te)
- [x] Faz 5 — Sunum katmanında "Veri yok" · 2026-12-08 — kanıt: `tests/test_presentation_missing.py` (29: `test_telegram_summary_no_fake_numbers`, `test_fallback_report_no_fake_driver`, `test_prompt_stock_fng_components_omitted_when_unknown`, `test_risk_on_off_unknown_when_no_data`, `test_ui_panels_render_placeholder_for_unavailable` (tüm uygulama AppTest, `data={}` ekranında hiç `N/100` yok), `test_single_placeholder_constant`, `test_data_freshness_from_health`, `test_ui_full_data_shows_live_and_scores` …), `domain/formatting.py`, `tests/test_decision_freeze.py` yeşil; pytest 2097 geçti / 7 xfail; diff denetimi `audit/AUDIT-2026-12-08-diff-faz5.md` (Kritik/Yüksek yok). Risk-yönlü renk eşlemesi ve On-Chain sekmesindeki "N/A" yer tutucuları Faz 7c'ye bırakıldı (Faz 5 teslim listesinde yoktu).
- [x] Faz 6 — AI rapor bayrakları ve uyarı notu · 2026-12-08 — kanıt: `tests/test_ai_report_flags.py` (17: `test_normalize_keeps_flags`, `test_cached_panel_shows_template_badge`, `test_no_second_llm_call_on_typeerror`, `test_ui_typeerror_single_call_and_visible_error`, `test_stale_cached_report_warning`, `test_prompt_has_no_delta7g_label` …), `tests/test_ui_overview.py::test_decision_card_has_disclaimer`, `tests/test_decision_freeze.py` yeşil; pytest 2114 geçti / 7 xfail; diff denetimi `audit/AUDIT-2026-12-08-diff-faz6.md` (Kritik/Yüksek yok)
- [x] Faz 7 — Temizlik, performans ve bağımlılıklar · 2026-12-08 — kanıt: `tests/test_performance_budget.py` (12: `test_cold_cache_worst_case_under_60s` (hızlandırılmış saatle ≈ 33 sn), `test_load_terminal_data_respects_budget`, `test_429_is_not_retried_and_honours_retry_after`, `test_farside_sources_fetched_in_parallel_with_short_timeout`, `test_archive_reads_cached_by_mtime` …), `tests/test_market_data_defs.py` (9: `test_nasdaq_fallback_is_ndx`, `test_tv_bars_deduplicated`, `test_commodity_fallback_is_close_to_close`, `test_stable_c_d_source_reflects_total_cap_source`, `test_stock_fng_fallback_requests_one_year` …), `tests/test_repo_hygiene.py` (kilitli bağımlılık, CI tüm repo, ölü kod, eşikler, `parse_number`), `tests/test_ui_faz7.py` (risk yönlü renk + legend, işaret, kontrast, On-Chain "—", `.clear()`, hash rate birimi); `ruff check .` ve `black --check .` temiz; coverage %87 (`market_data` %69); `tests/test_decision_freeze.py` yeşil; pytest 2180 geçti / 7 xfail; diff denetimi `audit/AUDIT-2026-12-08-diff-faz7.md` (Kritik/Yüksek yok). Sapmalar: `_as_of` dalı quant testlerinin saat noktası olduğu için korundu; temiz venv kurulumu CI'da teyit edilecek (yerelde indirme yapılmadı); hash rate birimi büyüklükten çözülüyor, canlı CSV teyidi kullanıcı iznine bağlı.
- [x] Faz 8a — Walk-forward altyapısı ve ön rapor · 2026-12-08 — kanıt: `tests/quant/test_walk_forward.py` (22: `test_no_lookahead_signal_independent_of_future_records`, `test_label_uses_only_t_and_t_plus_h`, `test_in_sample_cutoffs_ignore_out_of_sample_data`, `test_missing_target_day_is_none_not_nearest`, `test_oos_evaluation_reports_both_periods`, `test_effective_sample_uses_non_overlapping_windows`, `test_model_snapshot_never_raises_on_malformed_analytics` …), `tests/test_notify.py::test_report_payload_schema_v4`, `::test_list_archive_reports_includes_model` (arşiv şema v4: `model` bloğu, `MODEL_VERSION`), `docs/CALIBRATION-PRELIM.md`, `VALIDATION.md` (Faz 8a bölümü), `tests/test_decision_freeze.py` yeşil; pytest 2203 geçti / 7 xfail; ruff/black temiz; diff denetimi `audit/AUDIT-2026-12-08-diff-faz8a.md` (Kritik/Yüksek yok; O-1 düzeltildi). Sonuç: arşiv kalibrasyon için yetersiz (236 kayıt, karışık sürüm, tek rejim; 30 günde 8 bağımsız pencere); eşik/ağırlık önerisi yok, D4 sürüyor. Kapsam sapması: tarihsel fiyat indirilmedi (izin gerekir), etiket arşivdeki BTC fiyatından.
- [ ] Faz 8b — Sadeleştirme önerisi ve donmanın kaldırılması · giriş ölçütü: aynı `model_version` ile ≥ 180 akşam kaydı, yükselen ve düşen rejim, ≥ 60 gün örneklem dışı; ardından O-10/O-11/O-12/O-13/D-4/SA-52 (Q8-1…Q8-5) önerisi ve kullanıcı onayı

### Faz 1 — Güvenlik ve maliyet koruması (KN-5, Y-7)
- **Teslim:**
  - **Önce** altın test (K16): `tests/fixtures/freeze/` (en az 5 tam-veri senaryosu) ve `tests/test_decision_freeze.py`. Bugünkü çıktı (commit `babfc91` davranışı) kaydedilir. Bu test bu fazdan itibaren her fazda koşar.
  - `services/auth.py`: `require_password()` — `app.py` içinde `st.set_page_config` sonrası, her şeyden önce çağrılır. Parola formu, `hmac.compare_digest`, doğrulanınca `st.session_state["authed"]`, aksi halde `st.stop()`. `APP_PASSWORD` yoksa "Uygulama yapılandırılmamış" mesajı ve `st.stop()`.
  - LLM için saatlik global sayaç (en fazla 6 çağrı).
  - Tercih dosyası şema doğrulamasıyla okunur (K12).
  - `redact_secrets`: `/bot<token>/` → `/bot[redacted]/`. Telegram hata bildirimi yalnızca istisna türünü ve maskelenmiş özeti içerir.
  - `.streamlit/config.toml`: `client.showErrorDetails = "none"`. UI'deki `st.error(f"AI hatası: {exc}")` genel mesaja çevrilir; ayrıntı loga gider.
  - OpenAI istemcisi: `timeout=60`, `max_retries=1`.
  - README'ye `APP_PASSWORD` sırrının Streamlit Cloud'a nasıl ekleneceği ve "private app" önerisi.
- **Kabul kriterleri:**
  - `tests/test_decision_freeze.py`: 5 senaryonun hepsinde kayıtlı çıktıyla birebir eşit (skorlar, faktör skorları, MQS/EWS/fragility, karar).
  - `tests/test_auth.py::test_no_data_fetch_without_password`: AppTest, parolasız oturumda `load_terminal_data` ve on-chain yükleyicisi 0 kez çağrılır; sekme ve buton render edilmez.
  - `tests/test_auth.py::test_wrong_password_rejected` ve `::test_correct_password_unlocks`.
  - `tests/test_auth.py::test_app_locked_when_secret_missing`: `APP_PASSWORD` yokken hiçbir parola uygulamayı açmaz.
  - `tests/test_auth.py::test_llm_hourly_limit`: 7. çağrı reddedilir, LLM istemcisi çağrılmaz.
  - `tests/test_http_utils.py::test_redact_telegram_bot_token`: `.../bot123456:ABC-xyz/sendMessage` metninde token geçmez.
  - `tests/test_notify.py::test_failure_notification_has_no_token`: ConnectionError metni token içerse de bildirimde yok.
  - Tüm testler yeşil.
- **Boyut:** M · **Bağımlılık:** —

### Faz 2 — Bülten slotu, arşiv ve kalıcılık (KN-4)
- **Teslim:**
  - `services/reports.py`:
    - `resolve_slot(event_name, schedule, dispatch_slot)`: cron ifadesi → slot; dispatch girdisi; ikisi de yoksa hata.
    - `scheduled_date(slot, now_istanbul)`: gece yarısını geçen 2245 çalışması önceki güne yazılır.
    - `save_report(payload)`: atomik yazma (K5). Yalnızca 2245 arşivlenir, anahtar planlanan gündür (D2). `latest_<slot>.json` her iki slot için tutulur.
    - `load_latest_report()`: slottan bağımsız en yeni rapor.
    - `list_archive_reports()`: hatalar loglanır.
    - `load_regime_history(days=14)`: tarihe göre, günde bir nokta, boşluklu.
  - Workflow: slot `github.event.schedule` değerinden env ile geçirilir; `concurrency: bulletin`; push öncesi `git pull --rebase`; `reports/telemetry/` ve `reports/snapshots/` `.gitignore`'a eklenir (P-4).
  - `notify.main()` üst seviyede yakalanır ve hata bildirimi gönderir. `export_production_artifacts` `Exception` yakalar.
  - Rapor JSON `schema_version=3` (`scheduled_date`, `slot`, `generated_at`; kodda `REPORT_SCHEMA_VERSION` zaten 2).
  - Sparkline tarih ekseniyle çizilir; boşluklar ve son bülten tarihi görünür.
- **Kabul kriterleri:**
  - `tests/test_reports.py::test_resolve_slot_from_schedule`: `"15 17 * * *"` → 2245, `"15 12 * * *"` → 1630, çalışma saatinden bağımsız. Manuel tetikleme dispatch girdisini kullanır; ikisi de yoksa `ValueError`.
  - `tests/test_reports.py::test_scheduled_date_after_midnight`: 2026-12-05 02:56 TRT'de çalışan 2245 → `2026-12-04_2245.json`.
  - `tests/test_reports.py::test_one_archive_record_per_day`: aynı planlanan gün için ikinci 2245 çalışması o günün tek dosyasını değiştirir; başka günlerin dosyaları bayt bayt aynı kalır; 1630 çalışması arşive dosya eklemez.
  - `tests/test_reports.py::test_delayed_run_does_not_touch_next_day`: 12-04 akşamının 02:56'daki gecikmeli çalışması `2026-12-05_2245.json` dosyasına dokunmaz.
  - `tests/test_reports.py::test_atomic_write_survives_crash`: yazma ortasında istisna → eski `latest` dosyası bozulmaz.
  - `tests/test_reports.py::test_previous_payload_is_newest_any_slot`.
  - `tests/test_reports.py::test_corrupt_archive_logged_and_skipped`.
  - `tests/test_notify.py::test_main_sends_failure_notification_on_any_exception`: veri yükleme `RuntimeError` fırlatınca Telegram'a hata bildirimi gider.
  - `tests/test_ui_overview.py::test_sparkline_shows_gaps_and_last_date`.
  - Workflow'un YAML ayrıştırma testi: `concurrency` anahtarı var, `date -u +%H` slot mantığı yok.
- **Boyut:** M · **Bağımlılık:** —

### Faz 3 — Sahte değer yasağı ve dürüst kaynak sağlığı (KN-3)
- **Teslim:**
  - OKX L/S: tanınmayan alan ya da short ≤ 0 → `ValueError` (Gate.io → yer tutucu). Tam olarak 1.0 değeri "Dengeli" etiketi alır.
  - Benzersiz sağlık adları (K7); `SOURCE_FALLBACKS` güncellenir.
  - `YFINANCE_EXCEPTIONS` yerine sembol başına `Exception`; `_run_parallel_tasks` istisnaları her iki çağrı yerinde `_task_failure_payload` sağlık kaydına döner.
  - FRED "." → None + FAIL.
  - `health.success()` `partial` alanını sıfırlar.
  - `websocket-client` (sabit sürüm) eklenir; ImportError → FAIL sağlık kaydı (D3); zaman aşımında `ws.close()`.
- **Kabul kriterleri:**
  - `tests/test_source_failures.py::test_okx_ls_unknown_schema_is_missing`: `{"longShortAcctRatio": "2.4"}` → `LS_Ratio` yer tutucu ya da Gate.io değeri, OKX sağlık kaydı `ok=False`.
  - `::test_okx_ls_zero_short_is_missing`.
  - `::test_mcap_fallback_not_yedek_when_mcap_path_failed`: Market Cap birincil ve CoinGecko mcap yolu başarısız, USDT.D yolu başarılı → durum FAIL, YEDEK değil.
  - `::test_yf_ratelimit_records_health_fail`: `YFRateLimitError` → breadth sağlık kaydı FAIL, `data_quality` hatalı kaynakları listeler.
  - `::test_fred_dot_value_is_missing`.
  - `::test_tv_websocket_import_error_is_fail`.
  - `tests/test_health.py::test_partial_cleared_after_full_success`.
  - Kodda `else 1` / `else 0` biçiminde sabit varsayılan kalmadığı grep ile doğrulanır (bu kaynak ayrıştırıcıları için).
  - `tests/test_decision_freeze.py` yeşil (D4).
- **Boyut:** M · **Bağımlılık:** —

### Faz 4 — Skor motoru kullanılabilirlik kapısı + nicel doğrulama (KN-1)
- **Karar (kullanıcı, 2026-12-08):** Eksik veri politikası **en kötü durum**. Eksik metrik ya da bileşen 0 ile (on-chain'de bant alt sınırıyla) girer; yeniden normalizasyon yok. Aynı kural overall, participation, fragility, MQS/EWS, güven ve on-chain için geçerli. Stable dominans yedeği P5 gereği skora girmez. Ayrıntı: `VALIDATION.md`.
- **Teslim:**
  - Tek kullanılabilirlik kapısı (K8): bayat, tahmini ve yedek-yanlı metrik kapsamı.
  - Participation: `available = coverage >= MIN_FACTOR_COVERAGE`.
  - ETH proxy kapsam, uyum ve strict hesaplarından çıkarılır (K9).
  - Stable dahil yedek oran kullanılamaz (K9).
  - On-chain: yaş sınırını aşan kolonlar NaN; `stale` bayrağı as-of tarihine de bakar (O-16).
  - SA-08 bayat ETF kuralı tek yardımcıda (`etf_flow_if_fresh`); alarm, yedek metin, AI doğrulaması ve brief bunu kullanır (O-15).
  - `sa:quant-validator domain/analytics.py domain/onchain_analytics.py` → `tests/quant/`, `VALIDATION.md`. Çıkan `xfail` bulguları iki gruba ayrılır: eksik/bayat/proxy davranışına ait olanlar bu fazda düzeltilir; ağırlık, eşik, formül veya kapı değişikliği gerektirenler D4 gereği düzeltilmez, `xfail` olarak kalır ve Faz 8'e bağlanır.
  - Replay öncesi/sonrası karşılaştırma notu: fark yalnızca eksik/bayat senaryolarında.
- **Kabul kriterleri:**
  - `tests/quant/` metamorfik ailesi: herhangi bir girdiyi silmek, bayatlatmak (yaş sınırı + 1 gün) ya da proxy ile değiştirmek overall, faktör skoru, kapsam ve karar sırasını yükseltmez. Her faktör ve on-chain skoru için ayrı parametreli vaka.
  - `test_participation_unavailable_below_min_coverage`: denetim T1 senaryosu → participation `available=False`.
  - `test_eth_proxy_not_counted_as_coverage`: T2 → kripto bölgesi `coverage 1/2`, quality FULL değil, strict hesaba girmez.
  - `test_breadth_fallback_does_not_raise_score`: T3 → stable verisi silinince faktör skoru yükselmez.
  - `test_onchain_stale_column_excluded_from_score`: T6 → Puell bileşeni 0 puan, kapsam düşer, uyarı ile skor tutarlı.
  - `test_onchain_stale_flag_uses_as_of`.
  - `test_stale_etf_not_used_in_alerts_or_fallback`.
  - `VALIDATION.md` var; eksik-veri ailesinde açık `xfail` 0; kalan `xfail`'lerin her biri bir bulguya ve Faz 8'e bağlı.
  - `tests/test_decision_freeze.py` yeşil (D4): tam veride çıktı birebir aynı.
  - Elle hesap oracle'ları (denetimdeki `_linear_score`, `_funding_score`, `_scaled_change_score`, `parse_number` vakaları) testte sabitlenmiş.
- **Boyut:** L (gerekirse 4a skor motoru / 4b on-chain olarak bölünür) · **Bağımlılık:** Faz 3

### Faz 5 — Sunum katmanında "Veri yok" (KN-2)
- **Teslim:**
  - `domain/formatting.py` (K10).
  - Telegram özeti, `_fallback_terminal_report`, x_thread, prompt (`_format_stock_fng` dahil) ve UI panelleri (Risk On/Off, MQS/EWS, sinyaller, breadth, katkı çubuğu, "Neden bu skor?", Atlas on-chain) bu biçimlendiriciyi kullanır.
  - Kullanılamaz rejimde baskın sürücü ve zayıf halka üretilmez.
  - Hisse F&G bileşenleri bilinmiyorsa `None`.
  - Risk On/Off kullanılamazken `UNKNOWN` (NEUTRAL değil).
  - ETH proxy "≈ tahmini" işaretli.
  - "LIVE" pill'i ve "son güncelleme" gerçek veri yaşından gelir.
- **Kabul kriterleri:**
  - `tests/test_presentation_missing.py::test_telegram_summary_no_fake_numbers`: `data={}` → metinde "50/100", "Ana surucu: Liquidity" ve "NEUTRAL" yok; "—" var.
  - `::test_fallback_report_no_fake_driver`.
  - `::test_prompt_stock_fng_components_omitted_when_unknown`: CNN yolunda prompt'ta "0/100" yok.
  - `::test_risk_on_off_unknown_when_no_data`.
  - `::test_ui_panels_render_placeholder_for_unavailable`: render fonksiyonları HTML çıktısında `available=False` faktör için "—" ve "Veri yok" basar, `width:50%` basmaz.
  - `::test_single_placeholder_constant`: `market_brief._why` negatif değerleri korur (BTC −3.20% listede kalır).
  - `tests/test_decision_freeze.py` yeşil (D4).
- **Boyut:** M · **Bağımlılık:** Faz 4

### Faz 6 — AI rapor bayrakları ve uyarı notu (KN-6, Y-10)
- **Teslim:**
  - `normalize_report_payload` tek fonksiyon (K11); UI ve notify bunu kullanır.
  - Canlı ve önbellekteki rapor panelinde "Şablon metin" rozeti ve her `validation_warning` için uyarı.
  - `TypeError` ile yeniden deneme kaldırılır.
  - Önbellekteki rapor > 24 saat ise uyarı.
  - Karar kartında "Kalibre edilmemiş sezgisel skor · yatırım tavsiyesi değildir" satırı.
  - Onboarding metni güncellenir.
  - Prompt'taki "delta7g" etiketi gerçek anlamına ("günlük trend") göre düzeltilir (O-14). Kod alanı `delta_7d` ve overlay mantığı D4 gereği değişmez; yeniden adlandırma Faz 8'e kalır.
- **Kabul kriterleri:**
  - `tests/test_ai_report_flags.py::test_normalize_keeps_flags`: `fallback_used`, `fallback_reason` ve `validation_warnings` korunur.
  - `::test_cached_panel_shows_template_badge`.
  - `::test_no_second_llm_call_on_typeerror`: `TypeError` → tek çağrı, hata görünür.
  - `::test_stale_cached_report_warning`.
  - `tests/test_ui_overview.py::test_decision_card_has_disclaimer`.
  - Prompt metninde "delta7g" yok.
  - `tests/test_decision_freeze.py` yeşil (D4).
- **Boyut:** S · **Bağımlılık:** Faz 5

### Faz 7 — Temizlik, performans ve bağımlılıklar (G9)
- **Teslim:**
  - `requirements.in` + kilitli `requirements.txt` (K13).
  - README: kurulum, test, ortam değişkenleri, `APP_PASSWORD`.
  - Ölü kod silinir: `_legacy_veri_motoru`, `build_execution_bridge`, `_as_of` dalı.
  - CI ruff/black tüm repoyu kapsar.
  - `pytest-cache-files-*` dosyaları repodan çıkarılır; testler proje içine yazmaz.
  - Sayı ayrıştırıcıları `parse_number`'a bağlanır.
  - L/S ve bant eşikleri **aynı değerlerle** `thresholds.py` içine taşınır (yalnızca yer değişikliği, D4). Varsayılan funding alarmı `FUNDING_CAUTION_ABOVE` olur; bu bir bildirim tercihidir, skoru ve kararı etkilemez.
  - Performans: `load_terminal_data` süre bütçesi ≤ 60 sn; Farside paralel ve kısa timeout; 429'da retry yok, Retry-After dikkate alınır; market-cap TTL 300 sn; arşiv okuması mtime ile önbellekte; paylaşılan `requests.Session`.
  - Veri tanımı: NASDAQ yedeği ^NDX; emtia `_C` kapanıştan kapanışa; `STABLE_C_D_SOURCE` gerçek kaynaktan; TV/yf bar tarihi ve tekrar ayıklama (O-17, O-18). Bunlar girdi düzeltmesidir; skor formülü değişmez.
  - UI: risk-yönlü renk ve legend (O-19); On-Chain yenileme butonu `.clear()` ile (O-21); dar ekran grid'leri; kontrast; işaret hataları (D-13); On-Chain sekmesindeki "N/A" yer tutucuları `fmt_value` ile "—" olur (Faz 5 denetimi D-1).
  - Hash rate birimi canlı CSV ile teyit edilip düzeltilir (P-2).
  - Hisse F&G yedeği `period="1y"` (P-1).
- **Kabul kriterleri:**
  - `ruff check .` ve `black --check .` temiz; CI tüm repoyu tarar.
  - Temiz bir venv'de `pip install -r requirements.txt` + `pytest` yeşil; `import websocket` başarılı.
  - `tests/test_performance_budget.py::test_cold_cache_worst_case_under_60s`: tüm upstream'ler mock ile zaman aşımına düşerken `load_terminal_data` ≤ 60 sn (hızlandırılmış saatle).
  - `tests/test_market_data_defs.py::test_nasdaq_fallback_is_ndx`, `::test_tv_bars_deduplicated`.
  - Toplam coverage ≥ %65; `services/market_data.py` ≥ %40 (ölü kod silindikten sonra).
  - `git ls-files | grep pytest-cache-files` boş.
  - `tests/test_decision_freeze.py` yeşil (D4).
- **Boyut:** L (7a bağımlılık/temizlik/CI, 7b performans, 7c veri tanımı + UI olarak bölünür) · **Bağımlılık:** Faz 3 (websocket), Faz 5 (renk modülü)

### Faz 8 — Kalibrasyon (araştırma; KN-7, G10)
- **Teslim:**
  - Arşivden ve tarihsel fiyatlardan walk-forward doğrulama altyapısı (`scripts/walk_forward.py`): skor ve karar → ileri getiri (BTC 7/30 gün), yalnızca t'ye kadar bilinen veriyle.
  - Bulgular raporu: karar kapılarının bağımsızlığı (O-10), eşik sıçramaları (O-11), on-chain çift sayım (O-12), USDT.D ve Stable.C.D eşdoğrusallığı (O-13), sürücü sıralaması (D-4).
  - Rapora göre sadeleştirme önerisi ve kullanıcı onayı. Donma (D4) yalnızca bu onayla kalkar; onaydan sonra altın test fikstürleri bilinçli olarak yeniden kaydedilir ve fark raporu plana eklenir.
- **Kabul kriterleri:**
  - Walk-forward script'i look-ahead testinden geçer (`sa:quant-validator` look-ahead ailesi).
  - Karar sınıfları başına örnek sayısı ve ileri getiri dağılımı raporlanır.
  - Eşik ve ağırlık değişiklikleri out-of-sample dönemde değerlendirilir.
- **Boyut:** L · **Bağımlılık:** Faz 4; yeterli arşiv ve tarihsel veri
- **Bölünme (2026-12-08):** 8a = altyapı + ön rapor + arşiv şema v4 (tam model çıktısı her akşam kaydına yazılır), tamamlandı. 8b = yeterli veri biriktiğinde sadeleştirme önerisi ve kullanıcı onayı; giriş ölçütü `docs/CALIBRATION-PRELIM.md` içinde. Olsa iyi olur (8b): IC için blok bootstrap güven aralığı; işaretli sayısal overlay etiketlerinin ayıklanması.

### Ek — Kontrol Merkezi skor anlık görüntüsü (2026-12-21, kullanıcı onaylı)
- **Teslim:** `scripts/export_snapshot.py` + `.github/workflows/hub-snapshot.yml` (20 dakikada bir, `7,27,47 * * * *`; GitHub atlamalarına karşı en az saatlik hedef — 2026-12-21 kullanıcı onaylı). Karar kartı ve Global Risk On/Off değerleri, uygulamayla aynı yoldan (`load_terminal_data` → `build_analytics_payload`) hesaplanıp yalnızca `hub-data` dalındaki `hub_snapshot.json`'a yazılır. AI, Telegram ve ana dala commit yok; karar mantığına dokunulmaz.
- **Okuyan:** Kontrol Merkezi (Vercel `sa-finance-hub`).
- [x] 2026-12-21 — kanıt: `tests/test_export_snapshot.py` (karar kartı metinleriyle birebir eşleşme, eksik faktör/Risk On/Off `None`, atomik yazma); `tests/test_decision_freeze.py` yeşil.

## 9. Test planı
| Katman | Ne test edilir | Araç |
|---|---|---|
| Birim | Saf skor fonksiyonları, parse_number, slot/tarih çözümleme, formatlama, redaksiyon | pytest |
| Nicel doğrulama | Oracle (elle hesap), metamorfik (eksik veri skoru artırmaz), değişmezler (0–100, ağırlık toplamı), look-ahead, duyarlılık | `sa:quant-validator` → `tests/quant/` |
| Entegrasyon | Kaynak ayrıştırma ve hata yolları: kaydedilmiş/mock yanıtlar (şema değişikliği, 429, ImportError, "."), ağsız | pytest + monkeypatch |
| Kalıcılık | Rapor kaydet/yükle/arşiv, atomiklik, bozuk dosya | pytest + `tmp_path` |
| UI | Parola kapısı, "Veri yok" render'ı, rozet ve uyarılar | `streamlit.testing.v1.AppTest` + render fonksiyonlarının HTML çıktısı |
| Uçtan uca | notify `main()` (IO stub'lı): payload → Telegram metni → rapor dosyası | pytest |
| Hermetiklik | Testler ağ açmaz, proje klasörüne yazmaz, saate bağımlı değil | soket engelleyen fixture, `tmp_path`, sabit saat |

## 10. Kabul kriterleri (proje geneli)
- [ ] Denetimdeki 7 Kritik ve 11 Yüksek bulgunun her biri için bir test var ve yeşil — doğrulama: faz testleri, bulgu ↔ test eşlemesi `audit/` takip notunda.
- [ ] Parolasız oturumda hiçbir veri çağrısı ve hiçbir kontrol yok — doğrulama: `tests/test_auth.py`.
- [ ] Faz 8 onayına kadar tam veride skor ve karar donuk — doğrulama: `tests/test_decision_freeze.py`.
- [ ] Arşivde günde tek akşam kaydı, doğru tarihte — doğrulama: `tests/test_reports.py`.
- [ ] Hiçbir çıktıda sır yok — doğrulama: `test_redact_telegram_bot_token`, `test_failure_notification_has_no_token`.
- [ ] Gecikmeli cron senaryolarında arşiv kaybı yok — doğrulama: `tests/test_reports.py`.
- [ ] Eksik, bayat veya proxy girdi skoru, kapsamı ve kararı yükseltmez — doğrulama: `tests/quant/` metamorfik ailesi.
- [ ] `data={}` ile hiçbir çıktıda "50/100", "NEUTRAL" ya da "0/100" yok — doğrulama: `tests/test_presentation_missing.py`.
- [ ] Temiz kurulumda testler yeşil; lint tüm repoda temiz — doğrulama: CI.
- [ ] `sa:production-ready` kararı GO ya da yalnızca Düşük engelleyicili koşullu GO.

## 11. Çalıştırma (hedeflenen)
- Kurulum: `python -m pip install -r requirements.txt -r requirements-dev.txt`
- Test: `python -m pytest`
- Lint: `python -m ruff check .` · `python -m black --check .`
- Uygulama: `streamlit run app.py`
- Bülten (yerel): `python notify.py`
- Ortam değişkenleri (adlar): `OPENROUTER_API_KEY`, `OPENROUTER_MODEL`, `TELEGRAM_TOKEN`, `TELEGRAM_CHAT_ID`, `FRED_API_KEY`, `JINA_API_KEY` (isteğe bağlı), `CRYPTOCOMPARE_API_KEY` (isteğe bağlı), `REPORT_DEPTH`, `APP_PASSWORD` (yeni; Streamlit secrets), `BULLETIN_SLOT` (yeni; workflow tarafından)

### Şema v2 — SA Finance uygulamasının Terminal sekmeleri (21 Aralık 2026, Serhat onayıyla)
Aynı iş akışı `terminal_snapshot.json`'u (şema v2) da `hub-data` dalına yazar: uygulamanın ana akışındaki çağrıların
(`load_terminal_data` → `build_market_brief`, `build_analytics_payload`, `build_alerts`, `build_health_summary`,
`load_regime_history`, `build_daily_summary_markdown`) çıktıları olduğu gibi, JSON'a uygun biçimde (NaN/sonsuz → `null`).
Yeni hesap yok; karar mantığı ve `test_decision_freeze` aynı. v2 yazılamazsa hata loglanır ve v1 yine yayımlanır.
Kanıt: `tests/test_export_snapshot.py`.

### On-chain anlık görüntüsü (21 Aralık 2026, Serhat onayıyla)
Aynı iş akışı `onchain_snapshot.json`'u da yazar: On-Chain sekmesinin kendi yükleme ve hesap yolu
(`ui.onchain_tab._load_and_compute`) çıktısı — `OnchainAnalytics`, kaynak durumları, stablecoin son piyasa değeri ve
grafik penceresindeki (2025-01-01 sonrası) grafik kolonları. Yeni hesap yok. Yazılamazsa hata loglanır, diğer dosyalar
yayımlanır. Kanıt: `tests/test_export_snapshot.py`.

### On-chain iki okuma (27 Aralık 2026, Serhat onayıyla)
On-Chain sekmesi ve Atlas, tek skor yerine iki okuma gösterir: "Değerleme" (0 ucuz, 100 pahalı) ve "Akış ve ağ"
(50 değişim yok). Hesap `domain/onchain_split.py` içindedir; `onchain_snapshot.json` bunu `oc.split` alanında ve iki
grafik kolonunda taşır. Eski skor, etiketi ve sürücüleri aynı dosyada yayımlanmaya devam eder (günlük skor kaydı);
formülü donuktur. Kanıt: `tests/test_onchain_split.py`, `tests/test_decision_freeze.py`.
