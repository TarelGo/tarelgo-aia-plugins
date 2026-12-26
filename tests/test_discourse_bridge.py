"""Contract suite for discourse-bridge (regenerated in pack 1.7.0 after the
original behavioral suite was lost with an earlier build tree; deeper
suites may live in plugins/discourse-bridge/tests). Shares the pack-wide audit
battery contract."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_audit_wave_170 import PLUGINS, _manifest  # noqa: E402


def test_discourse_bridge_contract():
    assert "discourse-bridge" in PLUGINS
    m = _manifest("discourse-bridge")
    assert m["name"] == "discourse-bridge"
    assert str(m["version"]).count(".") == 2
