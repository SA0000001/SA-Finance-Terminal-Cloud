# Güvenlik Politikası

## Desteklenen sürümler

Yalnızca `main` dalındaki en güncel sürüm güvenlik düzeltmesi alır.

## Açık bildirme

- Güvenlik açıklarını **herkese açık issue olarak açmayın**.
- GitHub üzerinden *Security → Report a vulnerability* (private advisory) kullanın.
- Bildirimde etkilenen dosya/uç nokta, yeniden üretme adımları ve olası etkiyi belirtin.
- İlk yanıt hedefi: 7 gün. Doğrulanan açıklar için düzeltme sonrası koordineli açıklama yapılır.

## Gizli anahtarlar

- API anahtarları (`OPENROUTER_API_KEY`, `TELEGRAM_TOKEN`, `FRED_API_KEY` …) yalnızca ortam
  değişkeni / GitHub Secrets / `.streamlit/secrets.toml` ile verilir; depoya **commit edilmez**
  (`.gitignore`: `.env`, `.env.*`, `.streamlit/secrets.toml`).
- Loglar ve hata mesajları `services/http_utils.redact_secrets` ile maskelenir.
- Bir anahtar sızdıysa derhal iptal edip yenisini üretin; git geçmişinden temizlemek tek başına yeterli değildir.

## Kapsam dışı

Bu uygulama yatırım tavsiyesi vermez; skorlar kalibre edilmemiş sezgisel göstergelerdir.
