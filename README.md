# SA-Finance-Terminal

Kripto ve makro piyasa terminali (Streamlit) ile günde iki kez Telegram'a giden AI bülteni (GitHub Actions, `notify.py`).
> Not (Aralık 2026): AI bülteni şu an duraklatılmış durumda; aşağıdaki bülten bilgileri yeniden açıldığında geçerlidir.

Plan ve faz durumu: [docs/PROJECT-PLAN.md](docs/PROJECT-PLAN.md) · Kalıcı kurallar: [AGENTS.md](AGENTS.md).

Skorlar kalibre edilmemiş sezgisel göstergelerdir; yatırım tavsiyesi değildir.

## Erişim (parola)

Uygulamanın tamamı tek bir parolanın arkasındadır. Parola girilmeden hiçbir veri çekilmez.

- Streamlit Cloud → App settings → **Secrets** bölümüne kök seviyede ekleyin:
  ```toml
  APP_PASSWORD = "uzun-ve-tahmin-edilemez-bir-parola"
  ```
- Yerelde `.streamlit/secrets.toml` dosyasına ya da `APP_PASSWORD` ortam değişkenine yazın (her ikisi de gitignore'da).
- `APP_PASSWORD` tanımlı değilse uygulama açılmaz.
- Ek önlem: Streamlit Cloud ayarlarından uygulamayı **private** (yalnızca davetli görüntüleyici) yapın.

AI bülteni üretimi saatte en fazla 6 çağrıyla sınırlıdır.

## Kurulum

Python 3.12 gerekir.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate   ·   macOS/Linux: source .venv/bin/activate
python -m pip install -r requirements-dev.txt   # requirements.txt'yi de kurar
```

Bağımlılıklar kilitlidir:

- `requirements.in`: doğrudan bağımlılıklar.
- `requirements.txt`: tam sürüm listesi (Linux / Streamlit Cloud).
- Güncellemek için önce `requirements.in`'i düzenleyin. Ardından temiz bir ortamda kilidi yeniden üretin ve testleri çalıştırın.

## Çalıştırma

```bash
streamlit run app.py                 # terminal
BULLETIN_SLOT=2245 python notify.py  # bülten (yerelde slotu verin; planlı çalışmada slot cron ifadesinden gelir)
```

Arşivde günde tek kayıt tutulur: akşam bülteni (2245). Dosya adı planlanan gündür (`reports/archive/YYYY-MM-DD_2245.json`).
`reports/` bot tarafından yazılır, elle düzenlenmez.

## Test ve kalite

```bash
python -m pytest            # hermetik: ağ yok, proje klasörüne yazmaz
python -m ruff check .
python -m black --check .
```

CI (`.github/workflows/ci.yml`) bu üç komutu tüm repo üzerinde çalıştırır.
Karar mantığı kalibrasyona kadar dondurulmuştur. `tests/test_decision_freeze.py` her değişiklikte yeşil kalmalıdır.

## Ortam değişkenleri / secrets

Sırlar yalnızca ortam değişkeni, GitHub Secrets veya `st.secrets` üzerinden verilir.

| Değişken | Gerekli | Kullanım |
|---|---|---|
| `APP_PASSWORD` | Evet (uygulama) | Uygulama parolası |
| `OPENROUTER_API_KEY` | Bülten / AI rapor | LLM çağrısı (OpenRouter) |
| `OPENROUTER_MODEL`, `REPORT_DEPTH` | Hayır | Model ve rapor derinliği |
| `FRED_API_KEY` | Hayır | M2 ve FED faizi; yoksa bu alanlar "—" olur |
| `TELEGRAM_TOKEN`, `TELEGRAM_CHAT_ID` | Bülten | Telegram gönderimi |
| `JINA_API_KEY` | Hayır | TradingView kazıması için daha yüksek limit (anahtarsız istek kolay 429 alır) |
| `CRYPTOCOMPARE_API_KEY` | Hayır | Haber yedeği |
| `BULLETIN_SLOT` | Yerel bülten | `1630` veya `2245` |
| `SA_REPORTS_DIR` | Hayır | Rapor klasörü (testler sandık klasöre yönlendirir) |

## Veri yükleme bütçesi

Soğuk önbellekte bütün kaynaklar zaman aşımına düşse bile veri yükleme 55 sn içinde biter. Bitmeyen kaynak FAIL olarak gösterilir.

- 429 yanıtı yeniden denenmez. `Retry-After` süresi boyunca o host'a istek gönderilmez.
- Zaman aşımına düşen istek ikinci kez tam süre beklemez.

Tercihler `.local_state/preferences.json` dosyasında tutulur; Streamlit Cloud yeniden deploy edildiğinde kaybolabilir.
