"""Contract suite for security-regression-runner (regenerated in pack 1.7.0 after the
original behavioral suite was lost with an earlier build tree; deeper
suites may live in plugins/security-regression-runner/tests). Shares the pack-wide audit
battery contract."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_audit_wave_170 import PLUGINS, _manifest  # noqa: E402


def test_security_regression_runner_contract():
    assert "security-regression-runner" in PLUGINS
    m = _manifest("security-regression-runner")
    assert m["name"] == "security-regression-runner"
    assert str(m["version"]).count(".") == 2
