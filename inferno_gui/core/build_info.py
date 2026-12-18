"""Build metadata for the GUI itself, the Inferno fork and Statime.

An installed copy has no ``.git`` directory: the installer writes
``inferno_gui/build_metadata.json`` next to the package, and that file is
the authoritative source there. A development checkout has no metadata
file, so the values come from live ``git`` queries instead. Every lookup
degrades to ``"unknown"`` rather than raising — the About view must render
even on a broken/partial install.
"""

import json
import logging
import subprocess
from dataclasses import dataclass
from pathlib import Path

from inferno_gui.core.config import (
    get_inferno_dir,
    get_inferno_plugin,
    get_statime_dir,
)

logger = logging.getLogger(__name__)

UNKNOWN = "unknown"
PLUGIN_NOT_BUILT = "not built"
METADATA_FILENAME = "build_metadata.json"

# inferno_gui/ — the installer drops build_metadata.json here.
_PACKAGE_DIR = Path(__file__).resolve().parent.parent
# Repository root of a source checkout (inferno_gui/core/build_info.py).
_REPO_ROOT = Path(__file__).resolve().parents[2]

_GIT_TIMEOUT = 2


@dataclass(frozen=True)
class RepoInfo:
    """Branch/commit of a git checkout."""

    branch: str
    commit: str


@dataclass(frozen=True)
class InfernoInfo:
    """Build state of the managed Inferno fork and its ALSA plugin."""

    repo: str
    branch: str
    commit: str
    plugin_mode: str
    plugin_path: str


@dataclass(frozen=True)
class StatimeInfo:
    """Build state of the managed Statime PTP daemon checkout."""

    repo: str
    branch: str
    commit: str


def _run_git(repo_dir: Path, *args: str) -> str | None:
    """Run a git command in ``repo_dir``; ``None`` on any failure.

    ``safe.directory`` is passed alongside ``-C`` because the installer
    (or a root-run GUI) may inspect a checkout owned by another user;
    without it git refuses the repo and every field degrades to
    ``"unknown"``. Any error — including decode errors from a broken git
    installation — is swallowed so the About view always renders.
    """
    try:
        safe_dir = repo_dir.resolve()
    except OSError:
        safe_dir = repo_dir
    try:
        result = subprocess.run(
            [
                "git",
                "-c",
                f"safe.directory={safe_dir}",
                "-C",
                str(repo_dir),
                *args,
            ],
            capture_output=True,
            text=True,
            timeout=_GIT_TIMEOUT,
        )
    except Exception as exc:
        logger.debug("git %s failed in %s: %s", " ".join(args), repo_dir, exc)
        return None
    if result.returncode != 0:
        return None
    output = result.stdout.strip()
    return output or None


def _read_metadata(metadata_path: Path) -> RepoInfo | None:
    """Parse installer-written metadata; ``None`` if absent or invalid."""
    try:
        raw = json.loads(metadata_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict):
        return None
    branch = raw.get("branch")
    commit = raw.get("commit")
    if not isinstance(branch, str) or not isinstance(commit, str):
        return None
    branch = branch.strip()
    commit = commit.strip()
    if not branch or not commit:
        return None
    return RepoInfo(branch=branch, commit=commit)


def _parse_repo_label(remote: str) -> str:
    """Reduce a git remote URL to the last two path segments.

    Handles ``https://host/org/repo(.git)``, ``ssh://git@host/org/repo``
    and scp-like ``git@host:org/repo(.git)`` forms.
    """
    remote = (remote or "").strip()
    if not remote:
        return UNKNOWN

    if "://" in remote:
        # scheme://[user@]host[:port]/org/repo
        without_scheme = remote.split("://", 1)[1]
        _, _, path = without_scheme.partition("/")
    elif "@" in remote.split(":", 1)[0]:
        # scp-like git@host:org/repo
        _, _, path = remote.partition(":")
    else:
        path = remote

    path = path.strip("/")
    if path.endswith(".git"):
        path = path[:-4]
    segments = [segment for segment in path.split("/") if segment]
    if len(segments) >= 2:
        return "/".join(segments[-2:])
    if segments:
        return segments[0]
    return UNKNOWN


def get_gui_build_info(
    repo_root: Path | None = None,
    metadata_path: Path | None = None,
) -> RepoInfo:
    """Return the GUI's branch/commit.

    Installer metadata wins when valid; otherwise query git in
    ``repo_root``; otherwise ``"unknown"``.
    """
    metadata_file = (
        Path(metadata_path)
        if metadata_path is not None
        else _PACKAGE_DIR / METADATA_FILENAME
    )
    metadata = _read_metadata(metadata_file)
    if metadata is not None:
        return metadata

    root = Path(repo_root) if repo_root is not None else _REPO_ROOT
    branch = _run_git(root, "rev-parse", "--abbrev-ref", "HEAD") or UNKNOWN
    commit = _run_git(root, "rev-parse", "--short", "HEAD") or UNKNOWN
    return RepoInfo(branch=branch, commit=commit)


def get_inferno_build_info(
    inferno_dir: Path | None = None,
    plugin_path: Path | None = None,
) -> InfernoInfo:
    """Return the managed Inferno fork's remote label, branch, commit and
    how (or whether) its ALSA plugin was built."""
    directory = Path(inferno_dir) if inferno_dir is not None else get_inferno_dir()
    plugin = Path(plugin_path) if plugin_path is not None else get_inferno_plugin()

    remote = _run_git(directory, "remote", "get-url", "origin")
    repo = _parse_repo_label(remote) if remote else UNKNOWN
    branch = _run_git(directory, "rev-parse", "--abbrev-ref", "HEAD") or UNKNOWN
    commit = _run_git(directory, "rev-parse", "--short", "HEAD") or UNKNOWN

    if not plugin.exists():
        plugin_mode = PLUGIN_NOT_BUILT
    else:
        parent_name = plugin.parent.name
        if parent_name == "release":
            plugin_mode = "release"
        elif parent_name == "debug":
            plugin_mode = "debug"
        else:
            plugin_mode = UNKNOWN

    return InfernoInfo(
        repo=repo,
        branch=branch,
        commit=commit,
        plugin_mode=plugin_mode,
        plugin_path=str(plugin),
    )


def get_statime_build_info(statime_dir: Path | None = None) -> StatimeInfo:
    """Return the managed Statime fork's remote label, branch and commit."""
    directory = Path(statime_dir) if statime_dir is not None else get_statime_dir()

    remote = _run_git(directory, "remote", "get-url", "origin")
    repo = _parse_repo_label(remote) if remote else UNKNOWN
    branch = _run_git(directory, "rev-parse", "--abbrev-ref", "HEAD") or UNKNOWN
    commit = _run_git(directory, "rev-parse", "--short", "HEAD") or UNKNOWN

    return StatimeInfo(repo=repo, branch=branch, commit=commit)


def format_build_info_lines() -> tuple[str, str, str]:
    """Three display lines for the About/settings view."""
    gui = get_gui_build_info()
    inferno = get_inferno_build_info()
    statime = get_statime_build_info()
    return (
        f"GUI: {gui.branch} @ {gui.commit}",
        f"Inferno: {inferno.repo} {inferno.branch} @ {inferno.commit} ({inferno.plugin_mode})",
        f"Statime: {statime.repo} {statime.branch} @ {statime.commit}",
    )


def format_build_info_text() -> str:
    """The three build info lines joined by a newline."""
    return "\n".join(format_build_info_lines())
