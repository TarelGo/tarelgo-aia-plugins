"""p2_cross_plugins: the p2-cross-plugins plugin belongs to the closed-source Pro pack and
is NOT shipped in the free pack — the battery skips it cleanly (the
free-pack contract battery is tests/test_audit_wave_170.py)."""
import pytest


@pytest.mark.skip(reason="pro-pack plugin (p2-cross-plugins) not shipped in the free pack")
def test_p2_cross_plugins_pro_plugin_skipped():
    assert True
