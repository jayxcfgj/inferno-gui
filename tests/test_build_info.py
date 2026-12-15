# tests/test_build_info.py
"""Build metadata for the GUI and the Inferno fork.

An installed copy has no .git directory, so the installer writes
inferno_gui/build_metadata.json next to the package. That file wins when
it is valid; otherwise the build info comes from live `git` queries and
falls back to "unknown". The About/settings view renders two lines:
which GUI build and which Inferno fork build is in use.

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
    _parse_repo_label,
    format_build_info_lines,
    format_build_info_text,
    get_gui_build_info,
    get_inferno_build_info,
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
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        env={**os.environ, **_GIT_IDENTITY_ENV},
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
            repo="teodly/inferno",
            branch="master",
            commit="def5678",
            plugin_mode="release",
            plugin_path="/home/user/audio-inferno/inferno/target/release/x.so",
        ),
    )

    lines = format_build_info_lines()

    assert lines == (
        "GUI: network-audio-fork @ abc1234",
        "Inferno: teodly/inferno master @ def5678 (release)",
    )
    assert format_build_info_text() == (
        "GUI: network-audio-fork @ abc1234\n"
        "Inferno: teodly/inferno master @ def5678 (release)"
    )


def test_dataclasses_are_frozen():
    with pytest.raises(FrozenInstanceError):
        RepoInfo(branch="b", commit="c").branch = "x"
    with pytest.raises(FrozenInstanceError):
        InfernoInfo(
            repo="r", branch="b", commit="c", plugin_mode="debug", plugin_path="p"
        ).plugin_path = "other"
