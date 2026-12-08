# Denetim Raporu — SA Finance Terminal (Cloud) · Faz 2 diff

- **Tarih:** 2026-12-07
- **Kapsam:** diff — Faz 2 değişiklikleri (Faz 1 üzerine, commit edilmemiş).
  - Yeni dosyalar: `services/reports.py`, `tests/test_reports.py`, `tests/test_workflow.py`, `tests/conftest.py`.
  - Değişen dosyalar: `notify.py`, `app.py`, `ui/overview.py`, `services/observability.py`, `.github/workflows/daily-macro-bulletin.yml`, `.gitignore`, `README.md`, `tests/test_notify.py`, `tests/test_ui_overview.py`, `tests/test_production_observability.py`.
- **Denetlenen boyutlar:** mantık (slot/tarih), veri (arşiv bütünlüğü), güvenlik (workflow, çıktı dosyaları), test, ux (sparkline).
- **Atlananlar:** quant ve performans. Gerekçe: hesap ve skor koduna dokunulmadı; altın donma testi yeşil. Yeni ağ çağrısı da yok.
- **Genel karar:** **Hazır.** Kritik ya da Yüksek bulgu yok. Uygulama sırasında bir Orta bulgu çıktı (test yan etkisi) ve aynı faz içinde düzeltildi.

## Özet

| Önem | Kök neden | Tekil bulgu |
|---|---|---|
| Kritik | 0 | 0 |
| Yüksek | 0 | 0 |
| Orta | 0 | 1 (düzeltildi) |
| Düşük | – | 3 |
| Olası | – | 1 |

## Çalıştırılan kontroller

| Komut | Sonuç |
|---|---|
| `pytest` | 239 geçti, 0 başarısız (Faz 1 sonu 216; 23 yeni) |
| `ruff check domain services tests` | Temiz |
| `black --check domain services tests` | Temiz |
| `ruff check notify.py ui/overview.py` (E701 hariç) | Temiz. E701 uyarıları eski ve Faz 7'ye bırakıldı. |
| Mutasyon: `SLOT_DAY_START_HOUR` değerleri 0 yapıldı (çalışma günü = arşiv günü) | 5 test kırmızı oldu (`test_scheduled_date_after_midnight`, `test_one_archive_record_per_day`, `test_delayed_run_does_not_touch_next_day`, `test_report_payload_schema_v3`, `test_save_report_writes_github_output`). Dosya geri yüklendi; bayt bayt aynı. |
| Gerçek arşivle duman testi (salt okunur) | 236 kayıt okundu. Son 14 günde 11 nokta var; 12-01, 12-02 ve 12-07 boşluk olarak çizildi. "Son bülten: 2026-12-06". |
| `git status` | Testler sonrası `reports/` değişmedi. Bunu `tests/conftest.py` oturum sonunda parmak iziyle denetliyor. |

## Bulgular

### [O-1] Kırmızı aşamada bir test gerçek `reports/` klasörüne yazdı — düzeltildi
- **Önem / güven:** Orta / Yüksek · **Boyut:** test/veri
- **Kanıt:** `test_main_does_not_double_notify_after_send_failure` eski `notify.save_report_to_disk` (CWD'ye göre `reports/`) varken çalıştı. Sonuç:
  - `reports/archive/2026-12-07_2245.json` oluştu (tüm alanlar "-", schema 2, 21:48).
  - `reports/latest_2245.json` üzerine yazıldı.
- **Etki:** Commit edilseydi bot arşivine sahte bir gün girecekti.
- **Düzeltme:**
  - `latest_2245.json` commit'teki haline döndürüldü.
  - Testin oluşturduğu tek dosya silindi; eski arşiv dosyalarına dokunulmadı.
  - Testin bıraktığı boş `reports/test_tmp/` klasörü kaldırıldı.
  - `tests/conftest.py` eklendi. Her test için `SA_REPORTS_DIR`, `SA_TELEMETRY_JSONL` ve `SA_SNAPSHOT_DIR` geçici klasöre yönleniyor; oturum sonunda gerçek `reports/` klasörünün değişmediği assert ediliyor.
  - `tests/test_production_observability.py` artık `reports/test_tmp` yerine `tempfile.mkdtemp` kullanıyor.

### [D-1] Sabah yapılan manuel 2245 çalışması bir önceki akşamın kaydını değiştirir
- **Önem / güven:** Düşük / Yüksek · **Boyut:** mantık/ux
- **Konum:** `services/reports.py` `SLOT_DAY_START_HOUR = {"2245": 12}`
- **Etki:** Saat 12:00'den önce elle tetiklenen 2245 bülteni dünün planlanan gününe yazılır. Bu, K5 kuralıyla uyumlu: aynı planlanan gün için yeniden çalışma o günün kaydını değiştirir; başka güne dokunmaz. Yine de kullanıcı bunu "bugünün bülteni" sanabilir.
- **Öneri:** Davranış belgelendi (README). Farklı bir kesim saati isteniyorsa tek sabit değişir.

### [D-2] Rebase çakışmasında rapor repoya girmez
- **Önem / güven:** Düşük / Orta · **Boyut:** veri
- **Etki:** Biri `reports/latest_*.json` dosyasını elle değiştirip push ederse `git pull --rebase` çakışır ve adım başarısız olur. Telegram bülteni gitmiş olur, ama JSON commit edilmez.
- **Öneri:** `reports/` elle düzenlenmiyor (AGENTS.md), bu yüzden şimdilik yeterli.

### [D-3] Concurrency grubu yalnızca bir bekleyen çalışma tutar
- **Önem / güven:** Düşük / Yüksek · **Boyut:** veri
- **Etki:** GitHub aynı grupta en fazla bir bekleyen iş tutar. Üçüncü bir tetikleme gelirse bekleyen iş iptal edilir; çalışan iş iptal edilmez. Slotlar 5 saat arayla çalıştığı için pratikte olmaz.

## Olası bulgular (teyit edilemedi)
- **[P-1]** Workflow yerelde çalıştırılamadı: `actions/checkout@v4` sığ klon (fetch-depth 1) ile `git pull --rebase` adımı ve `steps.bulletin.outputs.*` gerçek Actions ortamında gözlenmedi.
  - **Teyit için:** ilk planlı ya da manuel çalışmadan sonra commit mesajında `report: 2245 bulteni <planlanan gün>` görülmeli.

## Kabul kriterleri eşlemesi

| Kriter | Test |
|---|---|
| Slot cron'dan; dispatch girdisi; ikisi de yoksa hata | `tests/test_reports.py::test_resolve_slot_from_schedule`, `tests/test_notify.py::test_runtime_config_slot_from_schedule` |
| 02:56'daki 2245 çalışması → `2026-12-04_2245.json` | `test_scheduled_date_after_midnight` |
| Günde tek kayıt; başka gün bayt bayt aynı; 1630 arşive yazmaz | `test_one_archive_record_per_day` |
| Gecikmeli çalışma ertesi güne dokunmaz | `test_delayed_run_does_not_touch_next_day` |
| Atomik yazma | `test_atomic_write_survives_crash` |
| Slottan bağımsız en yeni rapor | `test_previous_payload_is_newest_any_slot` |
| Bozuk arşiv loglanır ve atlanır | `test_corrupt_archive_logged_and_skipped` |
| `main()` her hatada bildirim gönderir (tek sefer) | `test_main_sends_failure_notification_on_any_exception`, `test_main_failure_notification_without_config`, `test_main_does_not_double_notify_after_send_failure`, `test_empty_bulletin_is_notified_once` |
| Sparkline tarih ekseni, boşluk, son tarih | `tests/test_ui_overview.py::test_sparkline_shows_gaps_and_last_date`, `tests/test_reports.py::test_regime_history_by_date_with_gaps` |
| Workflow: concurrency, saat tabanlı slot yok, rebase; gitignore | `tests/test_workflow.py` (4 test) |
| Schema 3 | `test_report_payload_schema_v3` |
| Karar mantığı donuk | `tests/test_decision_freeze.py` yeşil |
