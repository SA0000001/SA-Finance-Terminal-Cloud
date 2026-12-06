# Denetim Düzeltmeleri (SA Finance Terminal Denetim Raporu'na göre)

Kapsam: Raporun yol haritasındaki **Adım 1–2** (P0/P1 ve doğruluk) + Adım 3 ve 5'teki hızlı kazanımlar.
Araştırma gerektiren maddeler (walk-forward doğrulama, HMM rejim modeli, eşik kalibrasyonu) **yapılmadı**.

## Doğrulama

| Kontrol | Önce | Sonra |
|---|---|---|
| `pytest` | 106/107 (test_health kırmızı) | **184/184** (77 yeni test) |
| `ruff check domain services tests` | 25 hata | **0** |
| `black --check domain services tests` | 14 dosya | **0** |

CI (`.github/workflows/ci.yml`) bu üç adımı çalıştırır; artık yeşil olmalıdır.

## Ana değişiklikler

### Skor motoru (`domain/analytics.py`, yeni `domain/thresholds.py`)
- **SA-01/02/16** Eksik/NaN veri artık "nötr 50" sayılmıyor: metrik `available=False`, ağırlıklar mevcut metriklere yeniden dağıtılıyor. Her metrik/faktör `coverage` taşıyor; faktör kapsamı < %60 ise kullanılamaz. 1'den fazla faktör yoksa rejim **UNAVAILABLE / Veri Yetersiz**, karar **VERİ YETERSİZ**.
- **SA-02** Rejim güveni veri kapsamıyla çarpılıyor ve eksik kısımlar için kötümser sınır kullanılıyor → hiçbir girdinin silinmesi güveni artıramaz (metamorfik test).
- **SA-05** Karar motoru Global Risk On/Off'u girdi alıyor; RISK OFF iken GO → SELECTIVE.
- **SA-09** Funding taban +%0.01/8s'ye göre merkezlendi (eşikler tek yerde).
- **SA-10** Risk-on/off günlük değişimleri varlık bazlı oynaklıkla ölçekleniyor (z = Δ/σ, 50+50·tanh(z/2)).
- **SA-11/12** BTC-dışı pay stablecoin hariç ölçülüyor (TOTAL2−Stable)/(TOTAL−Stable); stable verisi yoksa STABLE_C_D ile türetiliyor; altcoin getiri genişliği eklendi.
- **SA-13/14/15** Fragility'de çift sayımlar azaltıldı (VIX seviyesi/breadth bayrakları kaldırıldı; yalnızca VIX≥24 **ve** yükseliyorsa).
- **SA-19** Uyum yönden bağımsız: max(pos, neg)/n.
- **SA-20** Tüm pozisyon boyutu önerileri kaldırıldı; "kalibre edilmemiş sezgisel" notu.
- **SA-35** Yüzde seviyeleri birim-güvenli ("0.055" → %5.5, uyarı ile).
- **SA-41** Senaryo matrisinde uydurma ±%2 seviyeler kaldırıldı.
- **SA-58** Katkılar yuvarlanmadan toplanıyor.
- Yeni `payload["data_quality"]` (ok / warning / critical) özeti.

### Veri katmanı
- **SA-34** `parse_number`: Unicode eksi, bilimsel gösterim, "0,123", "1.234.567", NaN/inf reddi.
- **SA-07** Taker hata/0 paydada "1.000" yerine eksik (`-`).
- **SA-08** ETF satırı yalnızca TOTAL doluysa kabul; >3 iş günü eski akış skordan çıkarılır.
- **SA-17** `merge_source_health` artık bayat kaynakları sonsuza kadar taşımıyor (kırmızı test düzeldi); PARTIAL durumu.
- **SA-29** Gate.io L/S doğru alan (`lsr_account`) + kaynak etiketi.
- **SA-38** Korelasyon log getirilerle, ortak günlerde, min. 10 gözlem.
- **SA-40** TradingView kısmi sonuç PARTIAL olarak raporlanıyor.
- **SA-48** URL/log/hata mesajlarında API anahtarı maskeleme. **SA-49** `CERT_REQUIRED`.

### On-chain (`domain/onchain_analytics.py`, `services/onchain_data.py`, `ui/onchain_tab.py`)
- **SA-18** Veri tarihi > 3 gün → `stale=True` + belirgin UI uyarısı (kaynak durumu korunur).
- **SA-22** Skor kapsamı (`coverage_pct`); < %60 → UNAVAILABLE (eskiden yalnız fiyatla 53 NEUTRAL).
- **SA-23** Tüm skor sütunlarının ortak as-of tarihine hizalama.
- **SA-24** SSR'de USDT/USDC inner join (fillna(0) kaldırıldı).
- **SA-25** Simetrik skor basamakları; net akış 90g z-skoru (±0.001 BTC artık ±5 puan değil).
- **SA-26** Trendler takvim günüyle; duplicate tarihler ayıklanıyor.
- **SA-27** MVRV-Z genişleyen std (look-ahead yok).
- **SA-54** Sıfır değişim negatif sürücü sayılmıyor. **SA-64** NUPL/Realized Cap "Derived (exact)".

### AI raporu ve bildirim
- **SA-03** Fallback rapor veri-koşullu (ETF yönü, makro stres, kaldıraç); etiket eksikse `fallback_used=True, fallback_reason="missing_tag"`; ETF yönü çelişkisi için hafif doğrulama.
- **SA-04** Telegram'da "Veri kalitesi" satırı, prompt'ta veri kalitesi bölümü, UI'da skor panelinin üstünde uyarı bandı; skor yoksa "—".
- **SA-42** `notify.py` telemetri + snapshot dışa aktarımı ve önceki payload karşılaştırması.
- **SA-43/44** `time_label` gerçek çalışma saati; `schema_version`.
- **SA-45** Sağlık satırları "Hata" alanını kullanıyor; X thread 5 madde.
- **SA-46** Haberler temizlenip alıntı bloğu olarak "yalnızca veri" işaretli.

### UI / güvenlik / yapılandırma
- **SA-37** "7g" etiketi → "Trend". **SA-55** `badge_class("risk off")` artık long değil. **SA-56** Direnç kovası tavan. **SA-62** `javascript:` linkleri engelleniyor.
- **SA-47** `.gitignore` `.env` düzeltildi. **SA-50/60** devcontainer Python 3.12, CORS/XSRF korumaları açık. **SA-61** Gerçek SECURITY.md. **SA-59** Kök `analytics.py` içindeki ölü kopya kaldırıldı; yalnızca deprecation shim kaldı. Cron yorumları gerçek saatlere göre düzeltildi.

## Görsel sadeleştirme (Terminal sekmesi)
- Yeni `ui/overview.py`: üstte tek **karar kartı** (Uygun / Seçici / Kenarda kal / Veri yetersiz + tek cümle gerekçe + veri kalitesi rozeti), üç ana sayı (Rejim, Güven kelimeyle, Global risk) ve bülten arşivinden (`reports/archive`) son 14 günün rejim sparkline'ı.
- Faktör kartları ile 4 "Deck" birleşti: tek **faktör şeridi** (40/60 eşik çizgili çubuk, veriden üretilen tek satır, zayıf halka işareti, veri yoksa gri "—").
- Seviyeler ve "Görüşü bozar" kutuları; ağırlık/katkı/MQS/EWS/kırılganlık ve katılım ayrıntısı **"Nasıl hesaplandı?"**, komuta yüzeyi/senaryolar/alarmlar **"Senaryolar, alarmlar ve izlenecekler"** açılır bölümlerinde.
- Tüm sekmelerin üstündeki global karar çubuğu kaldırıldı (karar artık Terminal'deki kartta); sayfa başlığındaki tekrar eden skor çipleri ve "long bias · breakout entry" playbook satırı çıkarıldı.
- "Güven" etiketi her yerde **"Sinyal uyumu"** oldu (skor kararın güvenilirliğini değil, sinyallerin uyumunu ölçer). Karar "Uygun" ve uyum düşükken kartta uyarı satırı çıkar; karar mantığı değişmedi — güven kapısı ancak tarihsel doğrulamadan sonra değerlendirilmeli.
- Detay panellerindeki İngilizce etiketler Türkçeleştirildi. Sekme yapısı (6 sekme) bu turda değişmedi.

## Canlı ortam düzeltmeleri (Streamlit Cloud)
- **Grafik tooltip'leri:** On-Chain grafiklerinde beyaz zemin üstüne açık renk yazı vardı (okunmuyordu). Artık tek, koyu zeminli birleşik tooltip (`hovermode="x unified"`): üstte tarih, altında tüm seriler; dikey kılavuz çizgisi.
- **Fiyat + Realized Price grafiği tek eksende:** İki USD serisi ayrı y-eksenlerindeydi; çizgilerin kesişimi yanıltıcıydı. Şimdi ortak `$` ekseni.
- **Yedek kaynak kuralı (`domain/source_fallbacks.py`):** Birincil kaynak (TradingView Market Cap / USDT.D / Indices / FX / Commodities, haber kaynakları) düşüp yedeği (CoinGecko, Coinpaprika, yFinance, diğer haber kaynağı) veriyi getirdiyse durum **YEDEK** olur, arıza sayılmaz. Sağlık barı, kenar çubuğu, veri kalitesi bandı ve telemetri aynı listeyi kullanır (önceden bar "Fail 4", bant 7 kaynak gösteriyordu). Uyarı metni Türkçe: "Veri gelmeyen kaynaklar (yedek de yok)".
- **Haberler:** CoinDesk RSS → CryptoCompare → **Cointelegraph RSS** (yeni üçüncü yedek). İki kopya halindeki haber kodu tek `_fetch_news` fonksiyonunda birleşti; RSS ayrıştırma `<item>` bazlı.
- **İsteğe bağlı API anahtarları** (Streamlit Cloud → App settings → Secrets, kök seviyede):
  - `JINA_API_KEY` — TradingView kazıması `r.jina.ai` üzerinden; anahtarsız istekler paylaşılan IP'lerde 429 alıyor. Ücretsiz anahtar limiti yükseltir.
  - `CRYPTOCOMPARE_API_KEY` — CryptoCompare haber uç noktası anahtarsız istekleri reddedebiliyor.
- **SSR eşleşme uyarısı:** Artık yalnızca son 30 günde USDT/USDC tarihleri eşleşmezse çıkar. USDC verisinin 2018 sonunda başlamasından kaynaklanan ~1450 günlük tarihsel fark uyarı sayılmaz (güncel SSR'yi etkilemez).
- USDT.D önbelleği 30 sn → 300 sn (değer zaten 300 sn'de stale sayılıyordu; Jina çağrısı 10 kat azaldı).

## Yapılmayanlar / doğrulama gerektirenler
- **Kalibrasyon:** Eşikler hâlâ sezgisel; walk-forward / tarihsel doğrulama yapılmadı (rapor Adım 4).
- **SA-28** OKX taker alan sırası `[ts, sellVol, buyVol]` varsayıldı (`OKX_TAKER_*_INDEX`); canlı API ile doğrulanmalı.
- **SA-36** Hafta sonu/tatil (kapalı piyasa) değişimlerinin ele alınması.
- OI'nin koşullu yorumu (fiyat × OI değişimi) ve SA-21'in tam çözümü (fragility'yi bağımsız bilgiyle yeniden tanımlama).
- **SA-57** Stock F&G fallback bileşenleri.
- Rejim güveni artık bilinçli olarak muhafazakâr: eksik girdiler güveni belirgin düşürür.
- `notify.py`, `app.py`, `ui/` CI lint kapsamına alınmadı (önceden var olan kullanılmayan importlar).
