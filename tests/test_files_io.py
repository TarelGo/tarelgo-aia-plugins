"""Contract suite for files-io (regenerated in pack 1.7.0 after the
original behavioral suite was lost with an earlier build tree; deeper
suites may live in plugins/files-io/tests). Shares the pack-wide audit
battery contract."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_audit_wave_170 import PLUGINS, _manifest  # noqa: E402


def test_files_io_contract():
    assert "files-io" in PLUGINS
    m = _manifest("files-io")
    assert m["name"] == "files-io"
    assert str(m["version"]).count(".") == 2
