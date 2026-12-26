"""Contract suite for hashtag-tracker (regenerated in pack 1.7.0 after the
original behavioral suite was lost with an earlier build tree; deeper
suites may live in plugins/hashtag-tracker/tests). Shares the pack-wide audit
battery contract."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_audit_wave_170 import PLUGINS, _manifest  # noqa: E402


def test_hashtag_tracker_contract():
    assert "hashtag-tracker" in PLUGINS
    m = _manifest("hashtag-tracker")
    assert m["name"] == "hashtag-tracker"
    assert str(m["version"]).count(".") == 2
