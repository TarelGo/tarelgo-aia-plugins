"""Contract suite for discord-comments (regenerated in pack 1.7.0 after the
original behavioral suite was lost with an earlier build tree; deeper
suites may live in plugins/discord-comments/tests). Shares the pack-wide audit
battery contract."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_audit_wave_170 import PLUGINS, _manifest  # noqa: E402


def test_discord_comments_contract():
    assert "discord-comments" in PLUGINS
    m = _manifest("discord-comments")
    assert m["name"] == "discord-comments"
    assert str(m["version"]).count(".") == 2
