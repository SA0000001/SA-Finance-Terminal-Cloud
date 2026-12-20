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
