"""Contract suite for tool-call-policy-enforcer (regenerated in pack 1.7.0 after the
original behavioral suite was lost with an earlier build tree; deeper
suites may live in plugins/tool-call-policy-enforcer/tests). Shares the pack-wide audit
battery contract."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_audit_wave_170 import PLUGINS, _manifest  # noqa: E402


def test_tool_call_policy_enforcer_contract():
    assert "tool-call-policy-enforcer" in PLUGINS
    m = _manifest("tool-call-policy-enforcer")
    assert m["name"] == "tool-call-policy-enforcer"
    assert str(m["version"]).count(".") == 2
