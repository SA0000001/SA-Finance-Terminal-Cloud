"""Walk-forward ön raporu (Faz 8): arşivdeki günlük kayıtlardan skor/karar → ileri BTC getirisi.

Kullanım:
    python scripts/walk_forward.py --out docs/CALIBRATION-PRELIM.md [--reports-dir reports] [--split-date YYYY-MM-DD]

Ağ kullanmaz; yalnızca arşivi okur (fiyat da arşivdeki BTC fiyatıdır). Karar mantığını değiştirmez.
"""

# ruff: noqa: E402

from __future__ import annotations

import argparse
import sys
from collections import Counter
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from domain import walk_forward as wf
from services.reports import list_archive_reports


def _fmt(value, digits: int = 2, suffix: str = "") -> str:
    if value is None:
        return "—"
    return f"{value:.{digits}f}{suffix}"


def _bucket_table(rows: list[dict]) -> list[str]:
    lines = [
        "| Sınıf | Örnek sayısı | Etiketsiz | Ortalama % | Medyan % | Q25 % | Q75 % | Pozitif oran |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for row in rows:
        lines.append(
            f"| {row['bucket']} | {row['n']} | {row['missing']} | {_fmt(row['mean'])} | {_fmt(row['median'])} | "
            f"{_fmt(row['q25'])} | {_fmt(row['q75'])} | {_fmt(row['hit_rate'] and row['hit_rate'] * 100, 0, '%')} |"
        )
    return lines


def build_report(records: list[dict], *, split_date: date | None = None, horizons=wf.DEFAULT_HORIZONS) -> str:
    samples = wf.build_samples(records, horizons=horizons)
    if not samples:
        return "# Walk-forward ön raporu\n\nArşivde kayıt yok.\n"
    first, last = samples[0]["date"], samples[-1]["date"]
    if split_date is None:
        split_date = samples[int(len(samples) * 0.7)]["date"]
    versions = Counter(s.get("model_version") or "eski (model bloğu yok)" for s in samples)
    priced = sum(1 for s in samples if s["price"] is not None)
    scored = sum(1 for s in samples if s["score"] is not None)

    out = [
        "# Walk-forward ön raporu (Faz 8)",
        "",
        "> Otomatik üretildi: `python scripts/walk_forward.py`. Kalibre edilmemiş sezgisel skorların ölçümüdür;",
        "> yatırım tavsiyesi değildir. Karar mantığı donuk (D4); bu rapor tek başına eşik değişikliği gerekçesi değildir.",
        "",
        "## Veri",
        "",
        f"- Dönem: {first} → {last} · kayıt: {len(samples)} · fiyatlı: {priced} · skorlu: {scored}",
        "- Model sürümleri: " + ", ".join(f"{name} ({count})" for name, count in versions.most_common()),
        "- Etiket: arşivdeki BTC fiyatından t → t+h getirisi. t+h günü arşivde yoksa örnek etiketsiz sayılır.",
        f"- Örneklem içi < {split_date} ≤ örneklem dışı. Skor kesimleri yalnızca örneklem içinden öğrenilir;"
        " etiketi ayırma tarihini geçen örneklem-içi örnekler çıkarılır (embargo).",
        "",
    ]
    for horizon in horizons:
        effective = len(wf.non_overlapping(samples, horizon=horizon))
        labelled = sum(1 for s in samples if s.get(f"fwd_{horizon}") is not None)
        ic = wf.rank_ic(samples, horizon=horizon)
        out += [
            f"## Ufuk {horizon} gün",
            "",
            f"- Etiketli örnek: {labelled} · çakışmayan (bağımsız) pencere: {effective}",
            f"- Skor ↔ ileri getiri sıra korelasyonu (Spearman, tüm dönem): {_fmt(ic, 3)}",
            "",
            "### Overlay sınıfına göre",
            "",
            *_bucket_table(wf.bucket_stats(samples, key="overlay", horizon=horizon)),
            "",
        ]
        if any(s.get("verdict") for s in samples):
            out += [
                "### Karara göre (yalnızca model bloğu olan kayıtlar)",
                "",
                *_bucket_table(
                    wf.bucket_stats([s for s in samples if s.get("verdict")], key="verdict", horizon=horizon)
                ),
                "",
            ]
        result = wf.evaluate_out_of_sample(samples, split_date=split_date, horizon=horizon)
        cutoffs = result["cutoffs"]
        out += [
            "### Örneklem dışı değerlendirme (skor üçtebirleri)",
            "",
            f"- Örneklem içinde öğrenilen kesimler: {_fmt(cutoffs and cutoffs[0], 1)} / {_fmt(cutoffs and cutoffs[1], 1)}",
        ]
        for name, label in (("in_sample", "Örneklem içi"), ("out_of_sample", "Örneklem dışı")):
            period = result[name]
            out += [
                "",
                f"**{label}** — etiketli {period['n']}, bağımsız pencere {period['effective_n']},"
                f" sıra korelasyonu {_fmt(period['ic'], 3)}",
                "",
                *_bucket_table(period["buckets"]),
            ]
        out.append("")
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--reports-dir", default=None, help="Rapor klasörü (varsayılan: SA_REPORTS_DIR ya da reports/)")
    parser.add_argument("--out", default=None, help="Markdown çıktı yolu; verilmezse stdout")
    parser.add_argument("--split-date", default=None, help="Örneklem dışı başlangıcı (YYYY-MM-DD); varsayılan %70")
    args = parser.parse_args(argv)

    records = list(reversed(list_archive_reports(reports_dir=args.reports_dir)))
    split = date.fromisoformat(args.split_date) if args.split_date else None
    report = build_report(records, split_date=split)
    if args.out:
        Path(args.out).write_text(report, encoding="utf-8")
    else:
        sys.stdout.write(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
