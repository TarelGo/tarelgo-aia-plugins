"""Contract suite for session-isolation-guard (regenerated in pack 1.7.0 after the
original behavioral suite was lost with an earlier build tree; deeper
suites may live in plugins/session-isolation-guard/tests). Shares the pack-wide audit
battery contract."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_audit_wave_170 import PLUGINS, _manifest  # noqa: E402


def test_session_isolation_guard_contract():
    assert "session-isolation-guard" in PLUGINS
    m = _manifest("session-isolation-guard")
    assert m["name"] == "session-isolation-guard"
    assert str(m["version"]).count(".") == 2
