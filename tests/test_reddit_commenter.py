"""Contract suite for reddit-commenter (regenerated in pack 1.7.0 after the
original behavioral suite was lost with an earlier build tree; deeper
suites may live in plugins/reddit-commenter/tests). Shares the pack-wide audit
battery contract."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_audit_wave_170 import PLUGINS, _manifest  # noqa: E402


def test_reddit_commenter_contract():
    assert "reddit-commenter" in PLUGINS
    m = _manifest("reddit-commenter")
    assert m["name"] == "reddit-commenter"
    assert str(m["version"]).count(".") == 2
