# tests/test_build_info.py
"""Build metadata for the GUI, the Inferno fork and Statime.

An installed copy has no .git directory, so the installer writes
inferno_gui/build_metadata.json next to the package. That file wins when
it is valid; otherwise the build info comes from live `git` queries and
falls back to "unknown". The About/settings view renders three lines:
which GUI build, which Inferno fork build and which Statime build is in
use.

Run: python3 -m pytest tests/test_build_info.py -q
"""
import json
import os
import subprocess
import sys
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from inferno_gui.core.build_info import (  # noqa: E402
    InfernoInfo,
    RepoInfo,
    StatimeInfo,
    _parse_repo_label,
    format_build_info_lines,
    format_build_info_text,
    get_gui_build_info,
    get_inferno_build_info,
    get_statime_build_info,
)

PLUGIN_NAME = "libasound_module_pcm_inferno.so"

_GIT_IDENTITY_ENV = {
    "GIT_AUTHOR_NAME": "Test",
    "GIT_AUTHOR_EMAIL": "test@example.com",
    "GIT_COMMITTER_NAME": "Test",
    "GIT_COMMITTER_EMAIL": "test@example.com",
}


def _git(repo: Path, *args: str) -> str:
    """Run git in `repo` with a hermetic identity; return stripped stdout."""
    result = subprocess.run(
        ["git", "-c", f"safe.directory={repo}", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        env={**os.environ, **_GIT_IDENTITY_ENV},
        timeout=10,
        check=True,
    )
    return result.stdout.strip()


@pytest.fixture
def git_repo(tmp_path: Path) -> Path:
    """A throwaway repo on branch `test-branch` with one commit."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "test-branch")
    _git(repo, "commit", "--allow-empty", "-m", "init")
    return repo


def _short_head(repo: Path) -> str:
    return _git(repo, "rev-parse", "--short", "HEAD")


# ── git subprocess safety ─────────────────────────────────────────
def test_run_git_uses_safe_directory_and_short_timeout(monkeypatch, tmp_path):
    """Git must accept checkouts owned by another user (installer/root
    scenarios) and never hang the About view."""
    import inferno_gui.core.build_info as build_info

    calls = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return subprocess.CompletedProcess(cmd, 0, stdout="main\n", stderr="")

    monkeypatch.setattr(build_info.subprocess, "run", fake_run)

    assert build_info._run_git(tmp_path, "rev-parse", "HEAD") == "main"

    cmd, kwargs = calls[0]
    assert cmd == [
        "git",
        "-c",
        f"safe.directory={tmp_path}",
        "-C",
        str(tmp_path),
        "rev-parse",
        "HEAD",
    ]
    assert kwargs["timeout"] == 2


def test_run_git_resolves_symlink_for_safe_directory(monkeypatch, tmp_path):
    """Git compares canonical paths, while -C keeps the caller's path."""
    import inferno_gui.core.build_info as build_info

    repo = tmp_path / "repo"
    repo.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(repo, target_is_directory=True)
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="main\n", stderr="")

    monkeypatch.setattr(build_info.subprocess, "run", fake_run)

    assert build_info._run_git(alias, "rev-parse", "HEAD") == "main"
    assert calls[0] == [
        "git",
        "-c",
        f"safe.directory={repo.resolve()}",
        "-C",
        str(alias),
        "rev-parse",
        "HEAD",
    ]


@pytest.mark.parametrize(
    "error",
    [
        UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte"),
        OSError("git is not installed"),
        subprocess.TimeoutExpired("git", 2),
    ],
)
def test_run_git_never_raises(monkeypatch, tmp_path, error):
    """Even an unexpected error type (e.g. a decode failure) is swallowed."""
    import inferno_gui.core.build_info as build_info

    def boom(*args, **kwargs):
        raise error

    monkeypatch.setattr(build_info.subprocess, "run", boom)

    assert build_info._run_git(tmp_path, "rev-parse", "HEAD") is None


def test_gui_info_unknown_when_git_fails_unexpectedly(monkeypatch, tmp_path):
    import inferno_gui.core.build_info as build_info

    def boom(*args, **kwargs):
        raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte")

    monkeypatch.setattr(build_info.subprocess, "run", boom)

    info = get_gui_build_info(
        repo_root=tmp_path, metadata_path=tmp_path / "missing.json"
    )

    assert info == RepoInfo(branch="unknown", commit="unknown")


# ── GUI build info ────────────────────────────────────────────────
def test_metadata_wins_over_git(git_repo, tmp_path):
    metadata = tmp_path / "build_metadata.json"
    metadata.write_text(
        json.dumps({"branch": "installer-branch", "commit": "deadbee"}),
        encoding="utf-8",
    )

    info = get_gui_build_info(repo_root=git_repo, metadata_path=metadata)

    assert info == RepoInfo(branch="installer-branch", commit="deadbee")


def test_git_fallback_in_temp_repo(git_repo, tmp_path):
    info = get_gui_build_info(
        repo_root=git_repo, metadata_path=tmp_path / "missing.json"
    )

    assert info == RepoInfo(branch="test-branch", commit=_short_head(git_repo))


def test_unknown_when_neither_metadata_nor_git(tmp_path):
    info = get_gui_build_info(
        repo_root=tmp_path / "not-a-repo",
        metadata_path=tmp_path / "missing.json",
    )

    assert info == RepoInfo(branch="unknown", commit="unknown")


@pytest.mark.parametrize(
    "payload",
    [
        "not json at all",
        "[]",
        "null",
        '{"branch": "only-branch"}',
        '{"branch": "", "commit": ""}',
        '{"branch": 1, "commit": "abc1234"}',
    ],
)
def test_invalid_metadata_falls_back_to_git(payload, git_repo, tmp_path):
    metadata = tmp_path / "build_metadata.json"
    metadata.write_text(payload, encoding="utf-8")

    info = get_gui_build_info(repo_root=git_repo, metadata_path=metadata)

    assert info == RepoInfo(branch="test-branch", commit=_short_head(git_repo))


# ── remote URL → owner/repo label ─────────────────────────────────
@pytest.mark.parametrize(
    "remote, expected",
    [
        ("https://github.com/teodly/inferno.git", "teodly/inferno"),
        ("https://github.com/teodly/inferno", "teodly/inferno"),
        ("https://gitlab.example.com/group/sub/repo.git", "sub/repo"),
        ("git@github.com:teodly/inferno.git", "teodly/inferno"),
        ("git@github.com:teodly/inferno", "teodly/inferno"),
        ("ssh://git@github.com/teodly/inferno.git", "teodly/inferno"),
        ("", "unknown"),
        ("   ", "unknown"),
    ],
)
def test_parse_repo_label(remote, expected):
    assert _parse_repo_label(remote) == expected


def test_inferno_repo_label_read_from_origin(git_repo):
    plugin = git_repo / "target" / "release" / PLUGIN_NAME
    plugin.parent.mkdir(parents=True)
    plugin.write_bytes(b"")

    _git(git_repo, "remote", "add", "origin",
         "https://github.com/teodly/inferno.git")
    https_info = get_inferno_build_info(inferno_dir=git_repo, plugin_path=plugin)
    assert https_info.repo == "teodly/inferno"

    _git(git_repo, "remote", "set-url", "origin",
         "git@github.com:teodly/inferno.git")
    scp_info = get_inferno_build_info(inferno_dir=git_repo, plugin_path=plugin)
    assert scp_info.repo == "teodly/inferno"

    assert https_info.branch == "test-branch"
    assert https_info.commit == _short_head(git_repo)


# ── Inferno build info + plugin mode ──────────────────────────────
def _inferno_info(git_repo, plugin_path):
    return get_inferno_build_info(inferno_dir=git_repo, plugin_path=plugin_path)


@pytest.mark.parametrize(
    "subdir, expected_mode",
    [
        (Path("target") / "release", "release"),
        (Path("target") / "debug", "debug"),
        (Path("target") / "custom", "unknown"),
    ],
)
def test_plugin_mode_from_parent_dir(git_repo, subdir, expected_mode):
    plugin = git_repo / subdir / PLUGIN_NAME
    plugin.parent.mkdir(parents=True)
    plugin.write_bytes(b"")

    info = _inferno_info(git_repo, plugin)

    assert info.plugin_mode == expected_mode
    assert info.plugin_path == str(plugin)


def test_plugin_not_built(git_repo):
    plugin = git_repo / "target" / "release" / PLUGIN_NAME
    assert not plugin.exists()

    info = _inferno_info(git_repo, plugin)

    assert info.plugin_mode == "not built"


def test_inferno_unknown_without_git(tmp_path):
    plugin = tmp_path / "nowhere" / PLUGIN_NAME

    info = get_inferno_build_info(
        inferno_dir=tmp_path / "not-a-fork", plugin_path=plugin
    )

    assert (info.repo, info.branch, info.commit) == ("unknown", "unknown", "unknown")
    assert info.plugin_mode == "not built"
    assert info.plugin_path == str(plugin)


# ── Statime build info ───────────────────────────────────────────
def test_statime_repo_label_read_from_origin(git_repo):
    _git(git_repo, "remote", "add", "origin",
         "https://github.com/teodly/statime.git")

    info = get_statime_build_info(statime_dir=git_repo)

    assert info.repo == "teodly/statime"
    assert info.branch == "test-branch"
    assert info.commit == _short_head(git_repo)


def test_statime_unknown_without_git(tmp_path):
    info = get_statime_build_info(statime_dir=tmp_path / "missing")

    assert (info.repo, info.branch, info.commit) == ("unknown", "unknown", "unknown")


# ── Formatting ────────────────────────────────────────────────────
def test_exact_formatted_lines(monkeypatch):
    import inferno_gui.core.build_info as build_info

    monkeypatch.setattr(
        build_info,
        "get_gui_build_info",
        lambda: RepoInfo(branch="network-audio-fork", commit="abc1234"),
    )
    monkeypatch.setattr(
        build_info,
        "get_inferno_build_info",
        lambda: InfernoInfo(
            repo="network-audio/inferno",
            branch="dev",
            commit="def5678",
            plugin_mode="release",
            plugin_path="/home/user/audio-inferno/inferno/target/release/x.so",
        ),
    )
    monkeypatch.setattr(
        build_info,
        "get_statime_build_info",
        lambda: StatimeInfo(
            repo="teodly/statime",
            branch="inferno-dev",
            commit="1234567",
        ),
    )

    lines = format_build_info_lines()

    assert lines == (
        "GUI: network-audio-fork @ abc1234",
        "Inferno: network-audio/inferno dev @ def5678 (release)",
        "Statime: teodly/statime inferno-dev @ 1234567",
    )
    assert format_build_info_text() == (
        "GUI: network-audio-fork @ abc1234\n"
        "Inferno: network-audio/inferno dev @ def5678 (release)\n"
        "Statime: teodly/statime inferno-dev @ 1234567"
    )


def test_dataclasses_are_frozen():
    with pytest.raises(FrozenInstanceError):
        RepoInfo(branch="b", commit="c").branch = "x"
    with pytest.raises(FrozenInstanceError):
        InfernoInfo(
            repo="r", branch="b", commit="c", plugin_mode="debug", plugin_path="p"
        ).plugin_path = "other"
    with pytest.raises(FrozenInstanceError):
        StatimeInfo(repo="r", branch="b", commit="c").commit = "other"
