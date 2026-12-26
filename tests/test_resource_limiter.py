"""Contract suite for resource-limiter (regenerated in pack 1.7.0 after the
original behavioral suite was lost with an earlier build tree; deeper
suites may live in plugins/resource-limiter/tests). Shares the pack-wide audit
battery contract."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_audit_wave_170 import PLUGINS, _manifest  # noqa: E402


def test_resource_limiter_contract():
    assert "resource-limiter" in PLUGINS
    m = _manifest("resource-limiter")
    assert m["name"] == "resource-limiter"
    assert str(m["version"]).count(".") == 2
