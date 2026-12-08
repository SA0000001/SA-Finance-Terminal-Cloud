"""Faz 8 (KN-7, G10): walk-forward doğrulama altyapısı — look-ahead ailesi, oracle ve dürüst örneklem.

İlkeler:
- t'deki sinyal yalnızca t kaydından gelir; t'den sonraki kayıtlar değişse de değişmez (P7).
- İleri getiri yalnızca t ve t+h fiyatından hesaplanır; t+h günü yoksa ``None`` (en yakın güne kaydırılmaz, P1).
- Eşik/kesim noktaları yalnızca örneklem-içi dönemden öğrenilir; örneklem-dışı veri onları değiştiremez.
"""

from __future__ import annotations

import copy
import json
from datetime import date, timedelta

import pytest

from domain import walk_forward as wf

D0 = date(2026, 5, 1)


def _record(day: date, price: float | None, score: int | None, *, overlay: str = "Neutral / Mixed", model=None):
    record = {
        "date": day.isoformat(),
        "scheduled_date": day.isoformat(),
        "regime": {"overlay": overlay, "score": "—" if score is None else str(score)},
        "market": {"btc_price": "—" if price is None else f"${price:,.0f}"},
    }
    if model is not None:
        record["model"] = model
    return record


def _series(prices: list[float | None], scores: list[int | None] | None = None) -> list[dict]:
    scores = scores or [50] * len(prices)
    return [_record(D0 + timedelta(days=i), p, s) for i, (p, s) in enumerate(zip(prices, scores))]


# ── Oracle ───────────────────────────────────────────────────────────────────


def test_forward_return_oracle():
    records = _series([100.0] + [105.0] * 6 + [110.0])
    samples = wf.build_samples(records, horizons=(7,))
    assert samples[0]["fwd_7"] == pytest.approx(10.0)
    assert samples[0]["date"] == D0
    assert samples[1]["fwd_7"] is None  # 8. gün yok


def test_missing_target_day_is_none_not_nearest():
    records = _series([100.0] * 10)
    del records[7]  # t+7 günü arşivde yok
    samples = wf.build_samples(records, horizons=(7,))
    assert samples[0]["fwd_7"] is None


def test_missing_price_or_score_is_none():
    records = _series([None, 100.0] + [100.0] * 7, scores=[50, None] + [50] * 7)
    samples = wf.build_samples(records, horizons=(7,))
    assert samples[0]["price"] is None and samples[0]["fwd_7"] is None
    assert samples[1]["score"] is None


# ── Look-ahead ailesi (P7) ───────────────────────────────────────────────────


def test_no_lookahead_signal_independent_of_future_records():
    records = _series([100.0 + i for i in range(40)], scores=[40 + (i % 20) for i in range(40)])
    base = wf.build_samples(records, horizons=(7, 30))
    for t in (0, 5, 12):
        mutated = copy.deepcopy(records)
        for later in mutated[t + 1 :]:
            later["regime"]["score"] = "99"
            later["regime"]["overlay"] = "Panic / Risk-Off"
        again = wf.build_samples(mutated, horizons=(7, 30))
        for field in ("score", "overlay", "verdict", "price"):
            assert again[t][field] == base[t][field], (t, field)


def test_label_uses_only_t_and_t_plus_h():
    records = _series([100.0 + i for i in range(40)])
    base = wf.build_samples(records, horizons=(7,))
    mutated = copy.deepcopy(records)
    for idx in (1, 3, 6, 8, 9):  # t ile t+7 dışındaki günler
        mutated[idx]["market"]["btc_price"] = "$1"
    assert wf.build_samples(mutated, horizons=(7,))[0]["fwd_7"] == pytest.approx(base[0]["fwd_7"])


def test_in_sample_cutoffs_ignore_out_of_sample_data():
    records = _series([100.0 + (i % 9) for i in range(120)], scores=[30 + (i * 7) % 50 for i in range(120)])
    samples = wf.build_samples(records, horizons=(7,))
    split = D0 + timedelta(days=80)
    fitted = wf.fit_score_cutoffs(samples, split_date=split)
    mutated = copy.deepcopy(samples)
    for row in mutated:
        if row["date"] >= split:
            row["score"] = 99
            row["fwd_7"] = -50.0
    assert wf.fit_score_cutoffs(mutated, split_date=split) == fitted


# ── Özet istatistikler ───────────────────────────────────────────────────────


def test_bucket_stats_counts_and_distribution():
    samples = [
        {"overlay": "A", "fwd_7": 1.0},
        {"overlay": "A", "fwd_7": -1.0},
        {"overlay": "A", "fwd_7": 3.0},
        {"overlay": "B", "fwd_7": None},
        {"overlay": "B", "fwd_7": 2.0},
    ]
    stats = {row["bucket"]: row for row in wf.bucket_stats(samples, key="overlay", horizon=7)}
    assert stats["A"]["n"] == 3 and stats["A"]["median"] == pytest.approx(1.0)
    assert stats["A"]["hit_rate"] == pytest.approx(2 / 3)
    assert stats["B"]["n"] == 1 and stats["B"]["missing"] == 1


def test_effective_sample_uses_non_overlapping_windows():
    records = _series([100.0 + i for i in range(70)])
    samples = wf.build_samples(records, horizons=(30,))
    labelled = [s for s in samples if s["fwd_30"] is not None]
    assert len(labelled) == 40
    assert len(wf.non_overlapping(samples, horizon=30)) == 2


def test_rank_ic_sign_and_missing():
    samples = [{"score": s, "fwd_7": s / 10} for s in range(10)] + [{"score": None, "fwd_7": 1.0}]
    assert wf.rank_ic(samples, horizon=7) == pytest.approx(1.0)
    assert wf.rank_ic([{"score": 1, "fwd_7": None}], horizon=7) is None


def test_oos_evaluation_reports_both_periods():
    records = _series([100.0 + (i % 11) for i in range(150)], scores=[30 + (i * 13) % 50 for i in range(150)])
    samples = wf.build_samples(records, horizons=(7,))
    result = wf.evaluate_out_of_sample(samples, split_date=D0 + timedelta(days=100), horizon=7)
    assert set(result) >= {"in_sample", "out_of_sample", "cutoffs"}
    assert result["in_sample"]["n"] > 0 and result["out_of_sample"]["n"] > 0
    assert all(row["date"] < D0 + timedelta(days=100) for row in result["in_sample"]["rows"])


# ── Model anlık görüntüsü (arşiv şema v4) ────────────────────────────────────


def test_model_snapshot_missing_inputs_are_none():
    snap = wf.model_snapshot({}, {})
    assert snap["available"] is False
    assert all(value is None for value in snap["inputs"].values())
    assert snap["verdict"] is None and snap["mqs"] is None


def test_model_snapshot_from_full_analytics():
    from domain.analytics import build_analytics_payload
    from tests.test_audit_regressions import BASE

    data = dict(BASE)
    analytics = build_analytics_payload(dict(data))
    snap = wf.model_snapshot(data, analytics)
    assert snap["model_version"] == wf.MODEL_VERSION
    assert snap["overall"] == analytics["scores"]["overall"]
    assert snap["verdict"] == analytics["decision"]["verdict"]["verdict_en"]
    assert snap["mqs"] == analytics["decision"]["mqs"]["score"]
    assert set(snap["factors"]) == {"liquidity", "volatility", "positioning", "participation"}
    assert snap["inputs"]["FR"] == pytest.approx(0.01)
    assert snap["inputs"]["BTC_P"] is None  # fikstürde yok → None (P1)
    json.dumps(snap)  # arşive yazılabilir


def test_samples_prefer_model_block_when_present():
    model = {"overall": 61, "verdict": "SELECTIVE", "model_version": wf.MODEL_VERSION}
    records = [_record(D0, 100.0, 40, model=model)]
    sample = wf.build_samples(records, horizons=(7,))[0]
    assert sample["score"] == 61 and sample["verdict"] == "SELECTIVE"
    assert sample["model_version"] == wf.MODEL_VERSION
    legacy = wf.build_samples([_record(D0, 100.0, 40)], horizons=(7,))[0]
    assert legacy["score"] == 40 and legacy["verdict"] is None and legacy["model_version"] is None


# ── Script (hermetik) ────────────────────────────────────────────────────────


def test_script_writes_report_from_archive(tmp_path):
    from scripts import walk_forward as script

    archive = tmp_path / "archive"
    archive.mkdir()
    for i in range(60):
        day = D0 + timedelta(days=i)
        record = _record(day, 100.0 + i, 40 + i % 15, overlay="Defensive" if i % 3 else "Neutral / Mixed")
        (archive / f"{day.isoformat()}_2245.json").write_text(json.dumps(record), encoding="utf-8")
    out = tmp_path / "report.md"
    script.main(
        ["--reports-dir", str(tmp_path), "--out", str(out), "--split-date", (D0 + timedelta(days=40)).isoformat()]
    )
    text = out.read_text(encoding="utf-8")
    assert "Örnek sayısı" in text and "Defensive" in text
    assert "örneklem dışı" in text.lower()


# ── Sağlamlık: bülten yolunda model bloğu asla patlamaz (P12) ────────────────

_WEIRD = [None, 1, "x", [], [1], float("nan"), True]


@pytest.mark.parametrize("value", _WEIRD)
def test_model_snapshot_never_raises_on_malformed_analytics(value):
    shapes = [
        {"scores": value},
        {"scores": {"factors": value, "overall": value, "fragility": value}},
        {"decision": value},
        {"decision": {"verdict": value, "mqs": value}},
        {"risk_on_off": value},
    ]
    for analytics in shapes:
        snap = wf.model_snapshot({"FR": value}, analytics)
        json.dumps(snap, allow_nan=False)  # NaN arşive yazılmaz


def test_model_snapshot_nan_is_none():
    snap = wf.model_snapshot({"FR": float("nan")}, {"scores": {"overall": float("nan")}})
    assert snap["inputs"]["FR"] is None
    assert snap["overall"] is None and snap["available"] is False
