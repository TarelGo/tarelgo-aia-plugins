"""Contract suite for medium-publisher (regenerated in pack 1.7.0 after the
original behavioral suite was lost with an earlier build tree; deeper
suites may live in plugins/medium-publisher/tests). Shares the pack-wide audit
battery contract."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_audit_wave_170 import PLUGINS, _manifest  # noqa: E402


def test_medium_publisher_contract():
    assert "medium-publisher" in PLUGINS
    m = _manifest("medium-publisher")
    assert m["name"] == "medium-publisher"
    assert str(m["version"]).count(".") == 2
