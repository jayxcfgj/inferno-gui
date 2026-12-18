"""Contract tests for the network-audio fork production guide and README link.

The guide documents exact commands for fresh installs, existing checkouts,
verification, and rollback, plus the important warnings about the standalone
release installer and destructive installer side effects.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GUIDE = ROOT / "docs" / "NETWORK-AUDIO-FORK.md"
README = ROOT / "README.md"


def _guide() -> str:
    assert GUIDE.is_file(), f"missing guide: {GUIDE}"
    return GUIDE.read_text(encoding="utf-8")


def test_guide_fresh_install_commands():
    guide = _guide()
    for command in (
        "git clone https://github.com/jayxcfgj/inferno-gui.git",
        "cd inferno-gui",
        "sudo ./install_inferno.sh",
    ):
        assert command in guide, f"missing fresh-install command: {command}"
    assert "-b network-audio-fork" not in guide, \
        "main is the network-audio fork now; no branch clone flag expected"


def test_guide_existing_checkout_commands():
    guide = _guide()
    for command in (
        "git fetch origin",
        "git checkout main",
        "git pull --ff-only",
        "sudo ./install_inferno.sh",
    ):
        assert command in guide, f"missing existing-checkout command: {command}"


def test_guide_verify_commands_and_build_info():
    guide = _guide()
    for command in (
        "readlink -f /usr/lib/x86_64-linux-gnu/alsa-lib/libasound_module_pcm_inferno.so",
        "git -C ~/audio-inferno/inferno remote -v",
        "git -C ~/audio-inferno/inferno log -1 --oneline",
        "git -C ~/audio-inferno/statime remote -v",
        "git -C ~/audio-inferno/statime log -1 --oneline",
        "aplay -L | grep inferno",
        "sudo inferno-gui",
    ):
        assert command in guide, f"missing verification command: {command}"
    assert "release" in guide
    assert "Settings" in guide and "About" in guide
    for line in ("GUI:", "Inferno:", "Statime:"):
        assert line in guide, f"build info must mention {line}"


def test_guide_rollback_commands():
    guide = _guide()
    assert "git checkout v1.0.1" in guide
    assert "sudo ./install_inferno.sh" in guide
    # The rollback section must tell the user to rerun the installer.
    rollback_idx = guide.lower().index("rollback")
    assert "rerun" in guide[rollback_idx:].lower()


def test_guide_covers_standalone_warning_replacements_and_preflight():
    guide = _guide()
    lowered = guide.lower()
    assert "standalone" in lowered
    assert "main" in guide
    assert "replaces" in lowered
    for component in ("inferno", "statime", "gui", "config"):
        assert component in lowered
    assert "preflight" in lowered
    assert "50-inferno.conf" in guide


def test_readme_links_to_network_audio_fork_guide():
    readme = README.read_text(encoding="utf-8")
    assert re.search(r"\]\(docs/NETWORK-AUDIO-FORK\.md\)", readme), (
        "README must link docs/NETWORK-AUDIO-FORK.md"
    )
