"""Structural contract tests for the network-audio fork switch in the installer.

The installer clones network-audio/inferno (dev), builds the ALSA plugin in
release mode from the repository root, and refuses to run when leftovers from
the fork's own install.sh --pipewire setup are present.
"""
import re
import shlex
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "install_inferno.sh"


def _content() -> str:
    return SCRIPT.read_text(encoding="utf-8")


def _section(start_marker: str) -> str:
    """Return the body of a top-level bash function (up to its column-0 closing brace)."""
    return _content().split(start_marker, 1)[1].split("\n}", 1)[0]


def test_inferno_clone_uses_network_audio_dev_branch():
    content = _content()
    assert (
        'run_cmd "git clone --recursive -b dev '
        'https://github.com/network-audio/inferno \\"$INFERNO_DIR\\""'
    ) in content
    assert "network-audio fork, dev branch" in content
    # The old fork/branch must be gone (jayxcfgj/inferno-gui stays).
    assert not re.search(r"github\.com/jayxcfgj/inferno(?![-\w])", content)
    assert "fix/arc-rx-paging-netaudio" not in content


def test_statime_clone_and_build_stay_on_debug():
    body = _section("step_build_statime_inferno() {")
    assert (
        'run_cmd "git clone --recurse-submodules -b inferno-dev '
        'https://github.com/teodly/statime \\"$STATIME_DIR\\""'
    ) in body
    assert 'run_cmd "cd \\"$STATIME_DIR\\" && cargo build"' in body
    assert "target/debug/statime" in body


def test_plugin_builds_release_from_repo_root():
    content = _content()
    build_body = _section("step_build_inferno_plugin() {")
    assert (
        'run_cmd "cd \\"$INFERNO_DIR\\" && cargo build --release '
        '-p alsa_pcm_inferno"'
    ) in build_body
    assert (
        '"$INFERNO_DIR/target/release/libasound_module_pcm_inferno.so"'
        in build_body
    )
    # The old subdirectory/debug build must be gone.
    assert 'cd \\"$INFERNO_DIR/alsa_pcm_inferno\\" && cargo build' not in content
    assert "target/debug/libasound_module_pcm_inferno.so" not in content


def test_alsa_plugin_install_symlinks_release_plugin():
    body = _section("step_install_alsa_plugin() {")
    assert (
        'local plugin_src='
        '"$INFERNO_DIR/target/release/libasound_module_pcm_inferno.so"'
    ) in body
    assert 'run_cmd_sudo "ln -sf \\"$plugin_src\\" \\"$plugin_dst\\""' in body
    assert "target/debug/libasound_module_pcm_inferno.so" not in body


def test_preflight_guard_checks_both_paths_and_exits():
    body = _section("preflight_check_fork_conflicts() {")
    assert (
        'local pw_conf='
        '"$ACTUAL_HOME/.config/pipewire/pipewire.conf.d/50-inferno.conf"'
    ) in body
    assert 'local alsa_conf="/etc/alsa/conf.d/50-inferno.conf"' in body
    assert 'if [ -e "$pw_conf" ] || [ -L "$pw_conf" ]; then' in body
    assert 'if [ -e "$alsa_conf" ] || [ -L "$alsa_conf" ]; then' in body
    assert "exit 1" in body
    assert "GUI is the sole manager" in body
    assert "Inferno_sink/Inferno_source" in body
    assert "install.sh" in body
    assert "--pipewire/ALSA" in body
    assert "systemctl --user daemon-reload" in body
    assert "systemctl --user restart pipewire" in body
    assert "inferno-clock.conf" in body
    assert "rm -f" in body


def test_preflight_guard_only_prints_cleanup_commands():
    """The guard must not delete user files itself: every rm -f line is guidance."""
    body = _section("preflight_check_fork_conflicts() {")
    rm_lines = [ln for ln in body.splitlines() if "rm -f" in ln]
    assert len(rm_lines) >= 2
    for line in rm_lines:
        assert line.lstrip().startswith("log_error"), line


def test_preflight_guard_runs_at_start_of_inferno_block():
    main_body = _section("main() {")
    update_idx = main_body.index("step_system_update")
    block_marker = 'if [ "$install_inferno" = "true" ]; then'
    block_idx = main_body.rindex(block_marker, 0, update_idx)
    guard_idx = main_body.index("preflight_check_fork_conflicts", block_idx)
    assert block_idx < guard_idx < update_idx
    # Nothing but the explanatory comment may precede the guard in the block.
    prefix_lines = main_body[block_idx:guard_idx].splitlines()[1:]
    for line in prefix_lines:
        stripped = line.strip()
        assert not stripped or stripped.startswith("#"), line


def test_installer_never_runs_the_fork_install_script_or_copies_its_conf():
    content = _content()
    assert "os_integration/pipewire/50-inferno.conf" not in content
    assert not re.search(
        r"(?m)^\s*(?:run_cmd(?:_sudo)?|run_as_user(?:_interactive)?|sudo|bash)\b"
        r"[^\n]*install\.sh[^\n]*--pipewire",
        content,
    ), "fork install.sh --pipewire must never be invoked"
    assert not re.search(
        r"(?m)^\s*(?:run_cmd(?:_sudo)?|run_as_user(?:_interactive)?|sudo|cp|install)\b"
        r"[^\n]*50-inferno\.conf",
        content,
    ), "50-inferno.conf must never be copied by the installer"


def test_installer_shell_syntax_is_valid():
    proc = subprocess.run(
        ["bash", "-n", str(SCRIPT)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr


def _preflight_definition() -> str:
    match = re.search(
        r"^preflight_check_fork_conflicts\(\) \{\n.*?^\}$",
        _content(),
        re.MULTILINE | re.DOTALL,
    )
    assert match, "preflight_check_fork_conflicts function missing"
    return match.group(0)


def _run_preflight(actual_home: Path) -> subprocess.CompletedProcess:
    script = "\n".join(
        (
            "set -euo pipefail",
            "TEST_MODE=true",
            f"ACTUAL_HOME={shlex.quote(str(actual_home))}",
            'log_info() { echo "INFO: $*"; }',
            'log_error() { echo "ERROR: $*" >&2; }',
            'log_success() { echo "SUCCESS: $*"; }',
            _preflight_definition(),
            "preflight_check_fork_conflicts",
        )
    )
    return subprocess.run(
        ["bash"], input=script, capture_output=True, text=True, check=False
    )


def test_preflight_passes_harmlessly_when_files_are_absent(tmp_path):
    if Path("/etc/alsa/conf.d/50-inferno.conf").exists():
        pytest.skip("host has a real /etc/alsa/conf.d/50-inferno.conf")
    proc = _run_preflight(tmp_path / "home")
    assert proc.returncode == 0, proc.stderr
    assert "no network-audio fork PipeWire/ALSA leftovers found" in proc.stdout


def test_preflight_aborts_on_user_pipewire_conf_without_deleting_it(tmp_path):
    home = tmp_path / "home"
    conflict = home / ".config/pipewire/pipewire.conf.d/50-inferno.conf"
    conflict.parent.mkdir(parents=True)
    conflict.write_text("# network-audio fork PipeWire nodes\n", encoding="utf-8")

    proc = _run_preflight(home)

    assert proc.returncode == 1
    assert "sole manager" in proc.stderr
    assert "install.sh" in proc.stderr
    assert "--pipewire" in proc.stderr
    assert str(conflict) in proc.stderr
    assert "rm -f" in proc.stderr
    assert "systemctl --user restart pipewire" in proc.stderr
    assert conflict.exists(), "the guard must not delete user files"
