"""Contract suite for service-onboarder (regenerated in pack 1.7.0 after the
original behavioral suite was lost with an earlier build tree; deeper
suites may live in plugins/service-onboarder/tests). Shares the pack-wide audit
battery contract."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_audit_wave_170 import PLUGINS, _manifest  # noqa: E402


def test_service_onboarder_contract():
    assert "service-onboarder" in PLUGINS
    m = _manifest("service-onboarder")
    assert m["name"] == "service-onboarder"
    assert str(m["version"]).count(".") == 2
