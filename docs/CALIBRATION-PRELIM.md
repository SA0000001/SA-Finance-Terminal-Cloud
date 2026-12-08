# Kalibrasyon ön bulguları (Faz 8a) — 2026-12-08

**Sonuç: Arşiv kalibrasyon için yeterli değil. Karar mantığı donuk kalır (D4); eşik ya da ağırlık değişikliği önerilmez.**
Bu belge `scripts/walk_forward.py` altyapısının ilk çıktısıdır ve sınırlarını kayda geçirir.
Faz 8b (sadeleştirme) yeterli ve tutarlı veri birikince, kullanıcı onayıyla yapılır.

## Neden yeterli değil

1. **Karışık model sürümleri.** 236 kaydın hepsi model bloğu olmayan eski kayıt.
   - Dönem boyunca `domain/analytics.py` 25 kez değişti.
   - Faz 3'e kadar sahte varsayılan değerler skora girebiliyordu.
   - Arşivdeki skor bugünkü modelin çıktısı değil; ölçülen şey "sürümlerin karışımı".
2. **Bağımsız gözlem az.**
   - 7 günlük ufukta 34, 30 günlük ufukta 8 çakışmayan pencere var.
   - Örneklem dışı dönemde bu sayılar 10 ve 2.
3. **Tek rejim.** Örneklem dışı dönem (2026-09-23 → 2026-12-06) neredeyse tamamen bir düşüş dönemi. Bu dönemdeki yüksek sıra korelasyonu (7g 0.49, 30g 0.55) genellenemez.
   - Örneklem içinde korelasyon sıfıra yakın: 7g −0.02, 30g 0.07.
   - Skora fiyat momentumu da girdiği için, düşüşte düşük skorun daha kötü getiriyle gelmesi kısmen trendin sürmesinden kaynaklanıyor olabilir.
4. **Eksik alanlar.** Eski kayıtlarda karar, MQS, EWS, kırılganlık, faktör skorları ve ham girdiler yok.
   - Karar sınıfı başına getiri ölçülemiyor.
   - O-10 ve O-13 gibi soruların tarihsel testi yapılamıyor.
5. **Eski etiketler.** 35 kayıtta overlay alanında etiket yerine sayı var. Tabloda "—" olarak gösteriliyor.

## Bu fazda yapılanlar

- `domain/walk_forward.py`: örnek üretimi, ileri getiri, sınıf dağılımı, çakışmayan pencere, Spearman sıra korelasyonu, örneklem içi kesim ve embargo ile örneklem dışı değerlendirme.
  - Look-ahead, oracle ve P1 testleri: `tests/quant/test_walk_forward.py`.
- **Arşiv şeması v4.** Her akşam kaydına `model` bloğu yazılır:
  - `model_version`.
  - overall, güven, overlay.
  - Faktör skorları ve kapsamları.
  - Kırılganlık, MQS, EWS, karar, risk-off kapısı.
  - Risk On/Off skorları.
  - 22 sayısal ham girdi.
  - Eksik değer `None` olarak yazılır.
  - Bu kayıtla tek sürüme ait, tam alanlı bir örneklem birikmeye başlar.
- `scripts/walk_forward.py`: ağsız, salt okunur ön rapor.

## Denetim bulguları (KN-7): durum ve sadeleştirme taslağı

Bu bulgular veriden değil, modelin yapısından çıkıyor. `tests/quant/test_quant_faz8_known_limits.py` içinde strict xfail olarak ölçülüyorlar.
Aşağıdaki öneriler **uygulanmadı**. Faz 8b'de veriyle sınanıp kullanıcı onayına sunulacak taslaklardır.

| Bulgu | Ölçüm (xfail) | Taslak öneri |
|---|---|---|
| O-10 Karar kapıları aynı sinyal (corr(MQS, overall) ≈ 0.93) | Q8-1 | MQS kapısını overall ile birleştir ya da yalnızca bağımsız bileşenlerle tanımla |
| O-11 Eşiklerde basamaklı sıçrama (Taker 1.119 → 1.121 ile kırılganlık +12) | Q8-2 | Sert eşikleri doğrusal rampaya çevir |
| O-12 On-chain çift sayım (NUPL = f(MVRV); akış dört bileşende) | Q8-3 | NUPL'i skordan çıkar; akış bileşenlerini teke indir |
| O-13 USDT.D ve Stable.C.D eşdoğrusal (likiditede ağırlığın %22'si) | — (tarihsel veri gerekir) | Tek "stable payı" metriğinde birleştir |
| D-4 Sürücü sıralaması ham % değişimle | Q8-4 | `DAILY_CHANGE_SIGMA_PCT` ile z-ölçekli sıralama |
| SA-52 Bölge düşünce strict/global yeniden normalize oluyor | Q8-5 | Eksik bölgeyi nötr değil "kullanılamaz" say; kapsam eşiği uygula |

## Faz 8b'ye geçiş ölçütü (öneri)

- `model_version` aynı kalan **en az 180 akşam kaydı** birikmesi. Bu, 30 günlük ufukta en az 6 bağımsız pencere demek.
- Örneklemin hem yükseliş hem düşüş dönemi içermesi; ayrıca en az 60 günlük bir örneklem dışı dönem.
- O zaman `python scripts/walk_forward.py --out docs/CALIBRATION-<tarih>.md` yeniden çalıştırılır:
  - Karar sınıfı başına dağılım ve örneklem dışı sonuçlar değerlendirilir.
  - Sadeleştirme taslağı kullanıcı onayına sunulur.
  - Onaydan sonra altın fikstürler bilinçli olarak yeniden kaydedilir.

---

# Walk-forward ön raporu (Faz 8)

> Otomatik üretildi: `python scripts/walk_forward.py`. Kalibre edilmemiş sezgisel skorların ölçümüdür;
> yatırım tavsiyesi değildir. Karar mantığı donuk (D4); bu rapor tek başına eşik değişikliği gerekçesi değildir.

## Veri

- Dönem: 2025-04-09 → 2026-12-06 · kayıt: 236 · fiyatlı: 236 · skorlu: 236
- Model sürümleri: eski (model bloğu yok) (236)
- Etiket: arşivdeki BTC fiyatından t → t+h getirisi. t+h günü arşivde yoksa örnek etiketsiz sayılır.
- Örneklem içi < 2026-09-23 ≤ örneklem dışı. Skor kesimleri yalnızca örneklem içinden öğrenilir; etiketi ayırma tarihini geçen örneklem-içi örnekler çıkarılır (embargo).

## Ufuk 7 gün

- Etiketli örnek: 225 · çakışmayan (bağımsız) pencere: 34
- Skor ↔ ileri getiri sıra korelasyonu (Spearman, tüm dönem): 0.233

### Overlay sınıfına göre

| Sınıf | Örnek sayısı | Etiketsiz | Ortalama % | Medyan % | Q25 % | Q75 % | Pozitif oran |
|---|---|---|---|---|---|---|---|
| Neutral / Mixed | 113 | 3 | -0.12 | -0.63 | -3.10 | 2.09 | 43% |
| Defensive | 36 | 5 | -5.66 | -3.40 | -12.81 | -1.07 | 22% |
| — | 35 | 0 | 1.16 | 1.59 | -1.46 | 3.78 | 69% |
| Mixed with Hidden Stress | 20 | 0 | -2.10 | -1.60 | -3.79 | 0.96 | 35% |
| Constructive Risk-On | 13 | 0 | 1.09 | 0.23 | -2.67 | 1.71 | 54% |
| Constructive but Fragile | 5 | 0 | 3.88 | 3.30 | -1.25 | 4.94 | 60% |
| Defensive but Stabilizing | 1 | 1 | -6.05 | -6.05 | -6.05 | -6.05 | 0% |
| Defensive with Improving Liquidity | 1 | 1 | -6.28 | -6.28 | -6.28 | -6.28 | 0% |
| Panic / Risk-Off | 1 | 0 | 3.84 | 3.84 | 3.84 | 3.84 | 100% |
| Risk-On | 0 | 1 | — | — | — | — | — |

### Örneklem dışı değerlendirme (skor üçtebirleri)

- Örneklem içinde öğrenilen kesimler: 48.7 / 54.0

**Örneklem içi** — etiketli 155, bağımsız pencere 23, sıra korelasyonu -0.021

| Sınıf | Örnek sayısı | Etiketsiz | Ortalama % | Medyan % | Q25 % | Q75 % | Pozitif oran |
|---|---|---|---|---|---|---|---|
| düşük | 52 | 1 | 0.05 | 0.62 | -3.09 | 4.32 | 52% |
| yüksek | 52 | 1 | 1.06 | 0.34 | -2.35 | 2.28 | 58% |
| orta | 51 | 1 | 0.65 | 0.59 | -3.06 | 4.33 | 57% |

**Örneklem dışı** — etiketli 63, bağımsız pencere 10, sıra korelasyonu 0.494

| Sınıf | Örnek sayısı | Etiketsiz | Ortalama % | Medyan % | Q25 % | Q75 % | Pozitif oran |
|---|---|---|---|---|---|---|---|
| düşük | 38 | 7 | -7.26 | -4.32 | -12.93 | -2.53 | 5% |
| orta | 17 | 1 | -1.46 | -1.25 | -2.52 | -0.48 | 18% |
| yüksek | 8 | 0 | -1.22 | -1.36 | -2.68 | 0.78 | 38% |

## Ufuk 30 gün

- Etiketli örnek: 201 · çakışmayan (bağımsız) pencere: 8
- Skor ↔ ileri getiri sıra korelasyonu (Spearman, tüm dönem): 0.175

### Overlay sınıfına göre

| Sınıf | Örnek sayısı | Etiketsiz | Ortalama % | Medyan % | Q25 % | Q75 % | Pozitif oran |
|---|---|---|---|---|---|---|---|
| Neutral / Mixed | 112 | 4 | 0.06 | 1.76 | -8.70 | 7.40 | 54% |
| — | 35 | 0 | -6.34 | -2.94 | -20.54 | 2.08 | 37% |
| Mixed with Hidden Stress | 19 | 1 | -7.64 | -9.36 | -21.45 | 3.71 | 37% |
| Defensive | 16 | 25 | -6.26 | 3.47 | -22.23 | 7.05 | 56% |
| Constructive Risk-On | 13 | 0 | 6.33 | 1.73 | -0.62 | 17.62 | 69% |
| Constructive but Fragile | 5 | 0 | 3.24 | 5.36 | 0.59 | 8.21 | 80% |
| Defensive with Improving Liquidity | 1 | 1 | -43.31 | -43.31 | -43.31 | -43.31 | 0% |
| Defensive but Stabilizing | 0 | 2 | — | — | — | — | — |
| Panic / Risk-Off | 0 | 1 | — | — | — | — | — |
| Risk-On | 0 | 1 | — | — | — | — | — |

### Örneklem dışı değerlendirme (skor üçtebirleri)

- Örneklem içinde öğrenilen kesimler: 48.7 / 54.0

**Örneklem içi** — etiketli 133, bağımsız pencere 5, sıra korelasyonu 0.074

| Sınıf | Örnek sayısı | Etiketsiz | Ortalama % | Medyan % | Q25 % | Q75 % | Pozitif oran |
|---|---|---|---|---|---|---|---|
| düşük | 49 | 1 | -1.03 | 2.15 | -15.47 | 8.76 | 53% |
| yüksek | 44 | 2 | 5.04 | 1.72 | -0.86 | 18.49 | 68% |
| orta | 40 | 0 | 0.14 | 0.76 | -9.08 | 8.22 | 55% |

**Örneklem dışı** — etiketli 41, bağımsız pencere 2, sıra korelasyonu 0.551

| Sınıf | Örnek sayısı | Etiketsiz | Ortalama % | Medyan % | Q25 % | Q75 % | Pozitif oran |
|---|---|---|---|---|---|---|---|
| orta | 18 | 0 | -15.29 | -13.17 | -20.99 | -8.05 | 0% |
| düşük | 15 | 30 | -24.91 | -24.46 | -25.27 | -22.62 | 0% |
| yüksek | 8 | 0 | -9.31 | -8.21 | -9.23 | -4.88 | 0% |

