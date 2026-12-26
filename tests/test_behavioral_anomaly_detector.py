"""Contract suite for behavioral-anomaly-detector (regenerated in pack 1.7.0 after the
original behavioral suite was lost with an earlier build tree; deeper
suites may live in plugins/behavioral-anomaly-detector/tests). Shares the pack-wide audit
battery contract."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_audit_wave_170 import PLUGINS, _manifest  # noqa: E402


def test_behavioral_anomaly_detector_contract():
    assert "behavioral-anomaly-detector" in PLUGINS
    m = _manifest("behavioral-anomaly-detector")
    assert m["name"] == "behavioral-anomaly-detector"
    assert str(m["version"]).count(".") == 2
