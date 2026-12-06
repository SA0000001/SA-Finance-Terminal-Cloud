"""Sadeleştirilmiş Özet görünümü (ui/overview.py) testleri."""

import json

from domain.analytics import build_analytics_payload
from tests.test_audit_regressions import BASE
from ui.overview import (
    confidence_word,
    decision_card_html,
    factor_strip_html,
    levels_html,
    load_regime_history,
    sparkline_svg,
)


def test_decision_card_shows_single_turkish_verdict_and_quality():
    analytics = build_analytics_payload(dict(BASE))
    html = decision_card_html(analytics, history=[50, 55, 60])
    assert "Bugünkü karar" in html
    assert any(word in html for word in ("Uygun", "Seçici", "Kenarda kal"))
    assert "Veri kalitesi" in html
    assert "<svg" in html


def test_decision_card_marks_unavailable_regime():
    analytics = build_analytics_payload({})
    html = decision_card_html(analytics, history=[])
    assert "Veri yetersiz" in html
    assert ">—<" in html


def test_factor_strip_shows_dash_for_unavailable_factor():
    analytics = build_analytics_payload({})
    html = factor_strip_html(analytics["scores"], {})
    assert "Veri yok; skora katılmadı" in html
    assert "—" in html


def test_factor_strip_uses_data_not_generic_text():
    data = dict(BASE)
    analytics = build_analytics_payload(dict(data))
    html = factor_strip_html(analytics["scores"], data)
    assert "Funding" in html and "Hisse" in html and "kripto" in html


def test_go_with_low_signal_alignment_shows_divergence_note():
    analytics = build_analytics_payload(dict(BASE))
    analytics["decision"]["verdict"]["verdict"] = "EVET"
    analytics["scores"]["confidence"] = 20
    html = decision_card_html(analytics, history=[])
    assert "Sinyal uyumu" in html
    assert "sinyaller ayrışıyor" in html
    assert "Güven" not in html


def test_no_divergence_note_when_alignment_is_fine_or_verdict_not_go():
    analytics = build_analytics_payload(dict(BASE))
    analytics["decision"]["verdict"]["verdict"] = "EVET"
    analytics["scores"]["confidence"] = 70
    assert "ov-note" not in decision_card_html(analytics, history=[])
    analytics["decision"]["verdict"]["verdict"] = "DİKKAT"
    analytics["scores"]["confidence"] = 20
    assert "ov-note" not in decision_card_html(analytics, history=[])


def test_levels_without_orderbook():
    assert "Order book seviyesi yok" in levels_html({}, {"invalidate_conditions": []})


def test_confidence_word_bands():
    assert confidence_word(20)[0] == "Düşük"
    assert confidence_word(50)[0] == "Orta"
    assert confidence_word(80)[0] == "Yüksek"


def test_regime_history_reads_archive(tmp_path):
    for day, score in (("2026-12-01", "40"), ("2026-12-02", "45"), ("2026-12-03", "-")):
        (tmp_path / f"{day}_2245.json").write_text(json.dumps({"regime": {"score": score}}), encoding="utf-8")
    assert load_regime_history(tmp_path) == [40, 45]
    assert load_regime_history(tmp_path / "missing") == []


def test_sparkline_empty_state():
    assert "henüz yok" in sparkline_svg([42])
