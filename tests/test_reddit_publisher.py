"""Contract suite for reddit-publisher (regenerated in pack 1.7.0 after the
original behavioral suite was lost with an earlier build tree; deeper
suites may live in plugins/reddit-publisher/tests). Shares the pack-wide audit
battery contract."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_audit_wave_170 import PLUGINS, _manifest  # noqa: E402


def test_reddit_publisher_contract():
    assert "reddit-publisher" in PLUGINS
    m = _manifest("reddit-publisher")
    assert m["name"] == "reddit-publisher"
    assert str(m["version"]).count(".") == 2
