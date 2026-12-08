import json

from services import preferences as preferences_module


def test_load_preferences_merges_new_dxy_threshold_with_legacy_file(tmp_path, monkeypatch):
    legacy_path = tmp_path / "preferences.json"
    legacy_path.write_text(
        json.dumps(
            {
                "view_mode": "Basit",
                "thresholds": {
                    "funding_above": 0.02,
                    "vix_above": 27.0,
                    "etf_flow_below": -50.0,
                },
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(preferences_module, "PREFERENCES_PATH", legacy_path)

    loaded = preferences_module.load_preferences()

    assert loaded["view_mode"] == "Basit"
    assert loaded["thresholds"]["funding_above"] == 0.02
    assert loaded["thresholds"]["vix_above"] == 27.0
    assert loaded["thresholds"]["etf_flow_below"] == -50.0
    assert loaded["thresholds"]["dxy_above"] == 103.0


def test_load_preferences_rejects_invalid_types(tmp_path, monkeypatch):
    bad_path = tmp_path / "preferences.json"
    bad_path.write_text(
        json.dumps(
            {
                "view_mode": 42,
                "pinned_metrics": "BTC_P",
                "report_depth": "<script>",
                "thresholds": {"funding_above": "yuksek", "vix_above": None, "dxy_above": 104.5, "unknown": 1},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(preferences_module, "PREFERENCES_PATH", bad_path)

    loaded = preferences_module.load_preferences()
    defaults = preferences_module.DEFAULT_PREFERENCES

    assert loaded["view_mode"] == defaults["view_mode"]
    assert loaded["pinned_metrics"] == defaults["pinned_metrics"]
    assert loaded["report_depth"] == defaults["report_depth"]
    assert loaded["thresholds"]["funding_above"] == defaults["thresholds"]["funding_above"]
    assert loaded["thresholds"]["vix_above"] == defaults["thresholds"]["vix_above"]
    assert loaded["thresholds"]["dxy_above"] == 104.5
    assert "unknown" not in loaded["thresholds"]


def test_load_preferences_rejects_non_object_file(tmp_path, monkeypatch):
    bad_path = tmp_path / "preferences.json"
    bad_path.write_text("[1, 2, 3]", encoding="utf-8")
    monkeypatch.setattr(preferences_module, "PREFERENCES_PATH", bad_path)

    assert preferences_module.load_preferences() == preferences_module.DEFAULT_PREFERENCES


def test_default_preferences_are_not_mutated_by_callers(tmp_path, monkeypatch):
    monkeypatch.setattr(preferences_module, "PREFERENCES_PATH", tmp_path / "missing.json")
    loaded = preferences_module.load_preferences()
    loaded["thresholds"]["vix_above"] = 99.0
    loaded["pinned_metrics"].append("X")

    assert preferences_module.DEFAULT_PREFERENCES["thresholds"]["vix_above"] == 25.0
    assert "X" not in preferences_module.DEFAULT_PREFERENCES["pinned_metrics"]
