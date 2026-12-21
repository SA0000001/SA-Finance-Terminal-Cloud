"""Kontrol Merkezi skor anlık görüntüsü (scripts/export_snapshot.py).

Anlık görüntü kendi hesabını yapmaz: Terminal sekmesindeki karar kartının ve Macro sekmesindeki
Global Risk On/Off panelinin gösterdiği değerleri, aynı analytics payload'undan aynen taşır.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

import domain.analytics as analytics_module
from domain.analytics import build_analytics_payload
from scripts.export_snapshot import SCHEMA_VERSION, build_snapshot, write_snapshot
from ui.overview import decision_card_html

INPUTS = json.loads((Path(__file__).parent / "fixtures" / "freeze" / "analytics_inputs.json").read_text("utf-8"))
FROZEN_NOW = datetime(2026, 12, 4, 15, 0, tzinfo=timezone.utc)
GENERATED_AT = "2026-12-04T18:00:00+03:00"


class _FrozenDateTime(datetime):
    @classmethod
    def now(cls, tz=None):
        return FROZEN_NOW if tz is None else FROZEN_NOW.astimezone(tz)


@pytest.fixture(autouse=True)
def _frozen_clock(monkeypatch):
    monkeypatch.setattr(analytics_module, "datetime", _FrozenDateTime)


def _payload(name: str) -> dict:
    return build_analytics_payload(json.loads(json.dumps(INPUTS[name])))


@pytest.mark.parametrize("scenario", sorted(INPUTS))
def test_snapshot_texts_match_decision_card(scenario):
    analytics = _payload(scenario)
    snap = build_snapshot(analytics, GENERATED_AT)
    card = decision_card_html(analytics)

    assert snap["schema"] == SCHEMA_VERSION
    assert snap["generated_at"] == GENERATED_AT
    assert snap["decision"]["verdict"] in card
    assert snap["confidence"]["text"] in card
    assert snap["global_risk"]["text"] in card
    if snap["regime"]["available"]:
        assert f"{snap['regime']['overall']}<span class='ov-of'>/100</span>" in card
        assert snap["regime"]["band"] in card


def test_snapshot_selective_mixed_values():
    analytics = _payload("selective_mixed")
    snap = build_snapshot(analytics, GENERATED_AT)
    scores = analytics["scores"]
    roo = analytics["risk_on_off"]

    assert snap["decision"]["verdict"] == "Seçici"
    assert snap["decision"]["tone"] == "warning"
    assert snap["regime"]["overall"] == scores["overall"]
    assert [f["key"] for f in snap["factors"]] == [f["key"] for f in scores["factors"]]
    assert [f["score"] for f in snap["factors"]] == [f.get("score") for f in scores["factors"]]
    assert snap["risk_on_off"]["strict_score"] == roo["strict_score"]
    assert snap["risk_on_off"]["live_score"] == roo["live_score"]
    assert snap["risk_on_off"]["coverage"] == roo["coverage"]
    assert [r["name"] for r in snap["risk_on_off"]["regions"]] == [r["name"] for r in roo["regions"]]
    assert snap["risk_on_off"]["macro_stress"]["score"] == roo["macro_stress"]["score"]
    assert snap["data_quality"]["coverage"] == analytics["data_quality"]["data_coverage"]


def test_unavailable_factor_has_no_score():
    analytics = _payload("selective_mixed")
    analytics["scores"]["factors"][0]["available"] = False
    snap = build_snapshot(analytics, GENERATED_AT)
    assert snap["factors"][0]["available"] is False
    assert snap["factors"][0]["score"] is None


def test_missing_risk_on_off_is_unavailable_not_zero():
    analytics = _payload("selective_mixed")
    analytics["risk_on_off"] = {}
    snap = build_snapshot(analytics, GENERATED_AT)
    assert snap["risk_on_off"]["available"] is False
    assert snap["risk_on_off"]["strict_score"] is None
    assert snap["risk_on_off"]["regions"] == []


def test_snapshot_is_json_serializable_and_written_atomically(tmp_path):
    snap = build_snapshot(_payload("broad_risk_on"), GENERATED_AT)
    target = tmp_path / "hub_snapshot.json"
    write_snapshot(snap, target)
    assert json.loads(target.read_text("utf-8")) == snap
    assert not list(tmp_path.glob("*.tmp"))


# ── Şema v2: SA Finance uygulamasının Terminal sekmeleri (ayrı dosya: terminal_snapshot.json) ──

from scripts.export_snapshot import FULL_SCHEMA_VERSION, build_full_snapshot, jsonable  # noqa: E402


def _full(name: str = "selective_mixed") -> tuple[dict, dict]:
    data = json.loads(json.dumps(INPUTS[name]))
    data["_health"] = {
        "Binance": {"source": "Binance", "ok": True, "fetched_at": GENERATED_AT, "last_success_at": GENERATED_AT}
    }
    return data, build_full_snapshot(data, GENERATED_AT, regime_history=[("2026-12-03", 61), ("2026-12-04", None)])


def test_full_snapshot_carries_engine_outputs_unchanged():
    from domain.analytics import build_alerts
    from domain.market_brief import build_market_brief
    from services.health import build_health_summary, merge_source_health
    from services.preferences import load_preferences

    data, snap = _full()
    assert snap["schema"] == FULL_SCHEMA_VERSION == 2
    assert snap["generated_at"] == GENERATED_AT
    # Uygulamada sekmeler, analytics'in eklediği alanlarla (ETF_FLOW_AGE_DAYS vb.) aynı data'yı görür.
    for key, value in data.items():
        if key != "_health":
            assert snap["data"][key] == jsonable(value), key
    assert "ETF_FLOW_AGE_DAYS" in snap["data"]
    assert snap["data"]["_health"]["Binance"]["ok"] is True
    assert snap["analytics"] == jsonable(build_analytics_payload(json.loads(json.dumps(INPUTS["selective_mixed"]))))
    assert snap["brief"] == jsonable(build_market_brief(data))
    assert snap["alerts"] == jsonable(build_alerts(data, load_preferences().get("thresholds", {})))
    assert snap["health_summary"] == jsonable(build_health_summary(merge_source_health(None, data["_health"])))
    assert snap["regime_history"] == [["2026-12-03", 61], ["2026-12-04", None]]
    assert snap["downloads"]["summary_md"].strip()
    assert snap["last_updated"]


def test_full_snapshot_is_strict_json():
    _, snap = _full()
    text = json.dumps(snap, allow_nan=False, ensure_ascii=False)
    assert json.loads(text) == snap


def test_jsonable_missing_stays_missing():
    import math

    out = jsonable({"a": math.nan, "b": float("inf"), "c": (1, None), "d": datetime(2026, 12, 4, tzinfo=timezone.utc)})
    assert out == {"a": None, "b": None, "c": [1, None], "d": "2026-12-04T00:00:00+00:00"}


def test_hub_snapshot_v1_unchanged_by_v2():
    """Kontrol Merkezi'nin okuduğu v1 dosyası aynen kalır."""
    analytics = _payload("selective_mixed")
    assert build_snapshot(analytics, GENERATED_AT)["schema"] == SCHEMA_VERSION == 1


def test_v2_failure_does_not_block_v1(monkeypatch, tmp_path):
    import scripts.export_snapshot as mod
    import services.market_data as md

    monkeypatch.setattr(md, "load_terminal_data", lambda key="": json.loads(json.dumps(INPUTS["selective_mixed"])))

    def _boom(*a, **k):
        raise RuntimeError("v2 bozuk")

    monkeypatch.setattr(mod, "build_full_snapshot", _boom)
    v1, v2 = tmp_path / "hub.json", tmp_path / "full.json"
    assert mod.main(["--out", str(v1), "--full-out", str(v2)]) == 0
    assert json.loads(v1.read_text("utf-8"))["schema"] == 1
    assert not v2.exists()


# ── On-chain anlık görüntüsü (onchain_snapshot.json) ──

import pandas as pd  # noqa: E402

from domain.onchain_analytics import OnchainAnalytics  # noqa: E402
from scripts.export_snapshot import ONCHAIN_SCHEMA_VERSION, build_onchain_snapshot  # noqa: E402
from services.onchain_data import OnchainDataResult  # noqa: E402


def _oc_inputs():
    oc = OnchainAnalytics(
        latest={"PriceUSD": 90000.5, "CapMVRVCur": 1.8, "NUPL_Est": float("nan")},
        trends={"CapMVRVCur": "up"},
        score=57,
        regime="NEUTRAL",
        positive_drivers=["MVRV makul"],
        negative_drivers=[],
        neutral_drivers=["Puell nötr"],
        warnings=[],
        derived_columns=["NUPL_Est"],
        coverage_pct=91.7,
        as_of_date="2026-12-20",
    )
    times = pd.to_datetime(["2024-12-30", "2025-01-01", "2025-01-02"])
    df = pd.DataFrame(
        {"time": times, "PriceUSD": [1.0, 2.0, 3.0], "CapMVRVCur": [1.1, float("inf"), 1.3], "Other": [0, 0, 0]}
    )
    usdt = OnchainDataResult(
        df=pd.DataFrame({"CapMrktCurUSD": [1.0, 2.5, None]}),
        source_status="live",
        missing_columns=[],
        latest_date="2026-12-20",
        fetched_at="2026-12-21 10:00",
        data_age_days=1,
    )
    empty = OnchainDataResult(
        df=pd.DataFrame(), source_status="unavailable", missing_columns=["X"], latest_date=None, fetched_at=None
    )
    return oc, usdt, empty, df


def test_onchain_snapshot_carries_outputs_and_chart_window():
    oc, usdt, empty, df = _oc_inputs()
    snap = build_onchain_snapshot(oc, usdt, usdt, empty, df, GENERATED_AT)
    assert snap["schema"] == ONCHAIN_SCHEMA_VERSION == 1
    assert snap["oc"]["score"] == 57 and snap["oc"]["latest"]["NUPL_Est"] is None
    assert snap["oc"]["coverage_pct"] == 91.7
    # Grafik penceresi uygulamadaki gibi 2025-01-01'den başlar; yalnızca grafik kolonları; sonsuz → None.
    assert snap["charts"]["time"] == ["2025-01-01", "2025-01-02"]
    assert snap["charts"]["PriceUSD"] == [2.0, 3.0]
    assert snap["charts"]["CapMVRVCur"] == [None, 1.3]
    assert "Other" not in snap["charts"]
    # Kaynak bilgisi; stablecoin paneli için son piyasa değeri (uygulamadaki gibi son geçerli değer).
    assert snap["results"]["usdt"]["cap_last"] == 2.5
    assert snap["results"]["usdc"]["source_status"] == "unavailable"
    assert snap["results"]["usdc"]["cap_last"] is None
    assert snap["results"]["usdc"]["missing_columns"] == ["X"]
    json.dumps(snap, allow_nan=False)


def test_onchain_failure_does_not_block_others(monkeypatch, tmp_path):
    import scripts.export_snapshot as mod
    import services.market_data as md

    monkeypatch.setattr(md, "load_terminal_data", lambda key="": json.loads(json.dumps(INPUTS["selective_mixed"])))

    def _boom(*a, **k):
        raise RuntimeError("coin metrics yok")

    monkeypatch.setattr(mod, "load_onchain", _boom)
    v1, oc = tmp_path / "hub.json", tmp_path / "oc.json"
    assert mod.main(["--out", str(v1), "--onchain-out", str(oc)]) == 0
    assert v1.exists() and not oc.exists()
