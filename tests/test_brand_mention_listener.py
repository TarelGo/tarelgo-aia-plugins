"""Contract suite for brand-mention-listener (regenerated in pack 1.7.0 after the
original behavioral suite was lost with an earlier build tree; deeper
suites may live in plugins/brand-mention-listener/tests). Shares the pack-wide audit
battery contract."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_audit_wave_170 import PLUGINS, _manifest  # noqa: E402


def test_brand_mention_listener_contract():
    assert "brand-mention-listener" in PLUGINS
    m = _manifest("brand-mention-listener")
    assert m["name"] == "brand-mention-listener"
    assert str(m["version"]).count(".") == 2
