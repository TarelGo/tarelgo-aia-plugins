"""Contract suite for discourse-lead-tracker (regenerated in pack 1.7.0 after the
original behavioral suite was lost with an earlier build tree; deeper
suites may live in plugins/discourse-lead-tracker/tests). Shares the pack-wide audit
battery contract."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_audit_wave_170 import PLUGINS, _manifest  # noqa: E402


def test_discourse_lead_tracker_contract():
    assert "discourse-lead-tracker" in PLUGINS
    m = _manifest("discourse-lead-tracker")
    assert m["name"] == "discourse-lead-tracker"
    assert str(m["version"]).count(".") == 2
