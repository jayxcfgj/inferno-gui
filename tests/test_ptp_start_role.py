# tests/test_ptp_start_role.py
"""PTP start enforces the statime role for the selected PTP version.

v1 must be slave-only; v2 may be master.  Settings save already writes
slave-only/priority1 (Task 3), but a stale config must be corrected on
every PTP start even without opening/saving Settings.  PTP start must
NOT overwrite priority1: that value is owned by Settings.

Run: QT_QPA_PLATFORM=offscreen /tmp/opencode/inferno-dev/bin/python -m pytest tests/test_ptp_start_role.py -q
"""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
import tomllib
from PyQt6.QtCore import QProcess
from PyQt6.QtWidgets import QApplication

# Keep the QApplication alive module-wide (no premature GC).
_app = QApplication.instance() or QApplication(sys.argv)


FLAT_CONFIG = """\
domain = 0
loglevel = "info"
slave-only = false
priority1 = 200

[[port]]
interface = "eth0"
"""

LEGACY_CONFIG = """\
[global]
slave-only = false
domain = 0

[port]
interface = "eth0"
"""


@pytest.fixture
def user_home(monkeypatch, tmp_path):
    """Redirect both get_actual_user_home references to a fresh fake home."""
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    import inferno_gui.core.app_settings as app_settings
    import inferno_gui.core.config as config
    monkeypatch.setattr(app_settings, "get_actual_user_home", lambda: fake_home)
    monkeypatch.setattr(config, "get_actual_user_home", lambda: fake_home)
    return fake_home


def _load_toml(path: Path) -> dict:
    with open(path, "rb") as f:
        return tomllib.load(f)


class _Signal:
    """Minimal stand-in for a Qt signal (only connect is needed)."""

    def connect(self, *args, **kwargs):
        pass


class FakeQProcess:
    """Stand-in for QProcess: no real processes, sudo check succeeds."""

    ProcessState = QProcess.ProcessState
    readyReadStandardOutput = _Signal()
    readyReadStandardError = _Signal()
    finished = _Signal()

    def start(self, *args, **kwargs):
        pass

    def waitForFinished(self, timeout=None):
        return True

    def exitCode(self):
        return 0

    def state(self):
        return QProcess.ProcessState.Running

    def terminate(self):
        pass

    def kill(self):
        pass


def _make_tab(monkeypatch, user_home, config_path: Path | None = None):
    """Build a ControlTab with mocked external dependencies."""
    import inferno_gui.core.config as cfg_mod
    import inferno_gui.ui.control_tab as ct_mod
    from inferno_gui.ui.control_tab import ControlTab

    monkeypatch.setattr(ct_mod, "QProcess", FakeQProcess)
    monkeypatch.setattr(cfg_mod, "get_statime_binary", lambda: Path("/bin/sh"))
    if config_path is not None:
        monkeypatch.setattr(cfg_mod, "get_default_statime_config",
                            lambda v="v2": config_path)
    # Avoid real `ip` subprocesses and unrelated .asoundrc writes on start.
    monkeypatch.setattr(cfg_mod, "get_available_interfaces", lambda: [])
    monkeypatch.setattr(cfg_mod, "get_interface_ip", lambda iface: None)

    ct = ControlTab()
    _app.processEvents()
    monkeypatch.setattr(ct, "_create_pipewire_nodes", lambda: None)
    monkeypatch.setattr(ct, "_destroy_pipewire_nodes", lambda: None)
    return ct


# ── _update_statime_config role enforcement ──────────────────────────


def test_update_config_v1_forces_slave_only_flat(user_home, monkeypatch, tmp_path):
    path = tmp_path / "inferno-ptpv1.toml"
    path.write_text(FLAT_CONFIG)
    ct = _make_tab(monkeypatch, user_home, path)

    ct._update_statime_config(path, "eth1", "v1")

    data = _load_toml(path)
    assert data["slave-only"] is True
    assert data["priority1"] == 200, "start must not overwrite priority1"
    assert data["port"][0]["interface"] == "eth1"


def test_update_config_v2_forces_master_allowed_flat(
        user_home, monkeypatch, tmp_path):
    path = tmp_path / "inferno-ptpv2.toml"
    path.write_text(FLAT_CONFIG.replace("slave-only = false",
                                        "slave-only = true"))
    ct = _make_tab(monkeypatch, user_home, path)

    ct._update_statime_config(path, "eth1", "v2")

    data = _load_toml(path)
    assert data["slave-only"] is False
    assert data["priority1"] == 200, "start must not overwrite priority1"
    assert data["port"][0]["interface"] == "eth1"


def test_update_config_legacy_global(user_home, monkeypatch, tmp_path):
    path = tmp_path / "inferno-ptpv1.toml"
    path.write_text(LEGACY_CONFIG)
    ct = _make_tab(monkeypatch, user_home, path)

    ct._update_statime_config(path, "eth1", "v1")

    data = _load_toml(path)
    assert data["global"]["slave-only"] is True
    assert "slave-only" not in data, "legacy shape must stay under [global]"
    assert "priority1" not in data["global"], "start must not add priority1"


def test_update_config_missing_file_not_created(user_home, monkeypatch, tmp_path):
    path = tmp_path / "missing.toml"
    ct = _make_tab(monkeypatch, user_home, path)

    ct._update_statime_config(path, "eth1", "v1")

    assert not path.exists(), "missing config must not be created"


def test_update_config_malformed_toml_untouched_warning(
        user_home, monkeypatch, tmp_path):
    path = tmp_path / "broken.toml"
    raw = b"not = [valid"
    path.write_bytes(raw)
    ct = _make_tab(monkeypatch, user_home, path)

    ct._update_statime_config(path, "eth1", "v1")

    assert path.read_bytes() == raw
    assert "Warning: Could not update config" in ct.terminal_output.toPlainText()


def test_update_config_unrecognized_shape_untouched_warning(
        user_home, monkeypatch, tmp_path):
    path = tmp_path / "unrelated.toml"
    raw = b'foo = "bar"\n'
    path.write_bytes(raw)
    ct = _make_tab(monkeypatch, user_home, path)

    ct._update_statime_config(path, "eth1", "v1")

    assert path.read_bytes() == raw, "unrecognized shape must not be rewritten"
    assert "global" not in _load_toml(path)
    assert "Warning: Could not update config" in ct.terminal_output.toPlainText()


# ── start_ptp passes the selected PTP version ────────────────────────


def test_start_ptp_passes_selected_version(user_home, monkeypatch, tmp_path):
    path = tmp_path / "inferno-ptpv1.toml"
    path.write_text(FLAT_CONFIG)
    ct = _make_tab(monkeypatch, user_home, path)
    ct.interface_combo.addItem("eth0 (no IP)", "eth0")
    ct.interface_combo.setCurrentIndex(
        ct.interface_combo.findData("eth0"))
    ct.ptp_v1_radio.setChecked(True)

    ct.start_ptp()

    data = _load_toml(path)
    assert data["slave-only"] is True
    assert data["priority1"] == 200
    assert data["port"][0]["interface"] == "eth0"
