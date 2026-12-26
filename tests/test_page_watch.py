"""Contract suite for page-watch (regenerated in pack 1.7.0 after the
original behavioral suite was lost with an earlier build tree; deeper
suites may live in plugins/page-watch/tests). Shares the pack-wide audit
battery contract."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_audit_wave_170 import PLUGINS, _manifest  # noqa: E402


def test_page_watch_contract():
    assert "page-watch" in PLUGINS
    m = _manifest("page-watch")
    assert m["name"] == "page-watch"
    assert str(m["version"]).count(".") == 2
