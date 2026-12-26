"""Contract suite for utm-link-builder (regenerated in pack 1.7.0 after the
original behavioral suite was lost with an earlier build tree; deeper
suites may live in plugins/utm-link-builder/tests). Shares the pack-wide audit
battery contract."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_audit_wave_170 import PLUGINS, _manifest  # noqa: E402


def test_utm_link_builder_contract():
    assert "utm-link-builder" in PLUGINS
    m = _manifest("utm-link-builder")
    assert m["name"] == "utm-link-builder"
    assert str(m["version"]).count(".") == 2
