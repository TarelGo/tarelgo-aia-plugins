"""Contract suite for plugin-supply-chain-guard (regenerated in pack 1.7.0 after the
original behavioral suite was lost with an earlier build tree; deeper
suites may live in plugins/plugin-supply-chain-guard/tests). Shares the pack-wide audit
battery contract."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_audit_wave_170 import PLUGINS, _manifest  # noqa: E402


def test_plugin_supply_chain_guard_contract():
    assert "plugin-supply-chain-guard" in PLUGINS
    m = _manifest("plugin-supply-chain-guard")
    assert m["name"] == "plugin-supply-chain-guard"
    assert str(m["version"]).count(".") == 2
