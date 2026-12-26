"""Contract suite for example-hello (regenerated in pack 1.7.0 after the
original behavioral suite was lost with an earlier build tree; deeper
suites may live in plugins/example-hello/tests). Shares the pack-wide audit
battery contract."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_audit_wave_170 import PLUGINS, _manifest  # noqa: E402


def test_example_hello_contract():
    assert "example-hello" in PLUGINS
    m = _manifest("example-hello")
    assert m["name"] == "example-hello"
    assert str(m["version"]).count(".") == 2
