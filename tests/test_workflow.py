"""Faz 2 — bülten workflow'u: slot planlı cron'dan, çakışma koruması, rebase (K3, K4, P15)."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "daily-macro-bulletin.yml"


def _text() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


def test_workflow_has_concurrency_group():
    text = _text()
    assert "\nconcurrency:" in text
    assert "group: bulletin" in text
    assert "cancel-in-progress: false" in text


def test_workflow_slot_not_from_wall_clock():
    text = _text()
    assert "date -u +%H" not in text
    assert "BULLETIN_SCHEDULE: ${{ github.event.schedule }}" in text


def test_workflow_rebases_before_push():
    text = _text()
    assert "git pull --rebase" in text
    assert text.index("git pull --rebase") < text.index("git push")


def test_generated_artifacts_are_gitignored():
    ignored = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "reports/telemetry/" in ignored
    assert "reports/snapshots/" in ignored
