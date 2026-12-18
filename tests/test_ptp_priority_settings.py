"""Settings tab: PTPv2-only Priority 1 setting and role-aware statime config save.

Covers the Settings tab Priority 1 contract:
- default 251, range 0-255, exact form label and tooltip
- disabled on PTPv1 selection and while inferno is running (both directions)
- QSettings persistence (key `priority1`), reset to 251
- dirty tracking includes the spinbox
- save writes slave-only (v1 true / v2 false) + priority1 (v2 only) in
  flat [[port]] and legacy [global] config layouts, leaving unrelated
  keys intact and malformed configs untouched byte for byte.

Run: QT_QPA_PLATFORM=offscreen python -m pytest tests/test_ptp_priority_settings.py -q
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from PyQt6.QtWidgets import QApplication, QMessageBox

from inferno_gui.core.app_settings import user_settings

# Hold a module-level reference: a temporary QApplication() expression is
# garbage-collected immediately, which aborts later widget construction.
_app = QApplication.instance() or QApplication(sys.argv)

TOOLTIP = (
    "Lower value = higher priority (PTPv2 only; default 251). "
    "PTPv1 always runs slave-only and can never become Grand Master."
)
LABEL = "Priority 1 (PTPv2 only):"


def _ensure_app() -> QApplication:
    return _app


def _fake_interfaces(monkeypatch, ifaces, ips=None):
    """Force the detected interface list and IPs (same pattern as
    tests/test_interface_persistence.py)."""
    import inferno_gui.core.config as config
    import inferno_gui.ui.settings_tab as settings_tab
    ips = ips or {}
    monkeypatch.setattr(config, "get_available_interfaces", lambda: list(ifaces))
    monkeypatch.setattr(config, "get_interface_ip", lambda iface: ips.get(iface))
    monkeypatch.setattr(settings_tab, "get_available_interfaces", lambda: list(ifaces))
    monkeypatch.setattr(settings_tab, "get_interface_ip", lambda iface: ips.get(iface))


@pytest.fixture
def user_home(monkeypatch, tmp_path):
    """Redirect both get_actual_user_home references to a fresh fake home."""
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    import inferno_gui.core.app_settings as app_settings
    import inferno_gui.core.config as config
    monkeypatch.setattr(app_settings, "get_actual_user_home", lambda: fake_home)
    monkeypatch.setattr(config, "get_actual_user_home", lambda: fake_home)
    settings = user_settings("control")
    settings.clear()
    settings.sync()
    return fake_home


@pytest.fixture
def silenced_dialogs(monkeypatch):
    """Make save/reset modal dialogs return immediately (offscreen tests)."""
    monkeypatch.setattr(
        QMessageBox, "information",
        staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok),
    )
    monkeypatch.setattr(
        QMessageBox, "question",
        staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes),
    )


def _make_tab(monkeypatch, home):
    """Build a SettingsTab against the fake home."""
    _fake_interfaces(monkeypatch, ["eth0"], {"eth0": "10.0.0.1"})
    from inferno_gui.ui.settings_tab import SettingsTab
    st = SettingsTab()
    _ensure_app().processEvents()
    return st


# The installer's exact per-version [global]/[port]-table templates
# (byte for byte, guarded in tests/test_log_level_locked.py).
INSTALLER_TEMPLATE_V1 = (
    "# statime PTPv1 configuration for Inferno\n"
    "# IEEE 1588-2002\n"
    "\n"
    "[global]\n"
    "domain = 0\n"
    'interface = "eth0"\n'
    'log_level = "trace"\n'
    "\n"
    "[port]\n"
    "sync_interval = 0\n"
    "announce_interval = 1\n"
    "announce_receipt_timeout = 3\n"
    'delay_mechanism = "E2E"\n'
)
INSTALLER_TEMPLATE_V2 = (
    "# statime PTPv2 configuration for Inferno\n"
    "# IEEE 1588-2008\n"
    "\n"
    "[global]\n"
    "domain = 0\n"
    'interface = "eth0"\n'
    'log_level = "trace"\n'
    "two_step_flag = true\n"
    "\n"
    "[port]\n"
    "sync_interval = 0\n"
    "announce_interval = 1\n"
    "announce_receipt_timeout = 3\n"
    'delay_mechanism = "E2E"\n'
)

FLAT_CONFIG = (
    "domain = 0\n"
    'loglevel = "trace"\n'
    "priority1 = 200\n"
    'interface = "eth0"\n'
    'custom = "keep"\n'
    "\n"
    "[[port]]\n"
    'interface = "eth0"\n'
)


def _write_statime_configs(content_v1: str, content_v2: str) -> None:
    """Create both statime config files with the given text."""
    from inferno_gui.core.config import get_default_statime_config
    for ptp_ver, content in (("v1", content_v1), ("v2", content_v2)):
        path = get_default_statime_config(ptp_ver)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)


def test_priority1_defaults_and_form_row(user_home, monkeypatch):
    st = _make_tab(monkeypatch, user_home)

    assert st.priority1.value() == 251
    assert st.priority1.minimum() == 0
    assert st.priority1.maximum() == 255
    form = st.ptp_domain.parentWidget().layout()
    label = form.labelForField(st.priority1)
    assert label is not None
    assert label.text() == LABEL
    assert st.priority1.toolTip() == TOOLTIP
    assert st.priority1.isEnabled() is True


def test_priority1_disabled_on_ptp_v1(user_home, monkeypatch):
    st = _make_tab(monkeypatch, user_home)
    assert st.ptp_v2_radio.isChecked() is True

    st.ptp_v1_radio.setChecked(True)
    assert st.priority1.isEnabled() is False

    st.ptp_v2_radio.setChecked(True)
    assert st.priority1.isEnabled() is True


def test_priority1_disabled_while_running(user_home, monkeypatch):
    st = _make_tab(monkeypatch, user_home)
    st.ptp_v2_radio.setChecked(True)

    st.set_running_state(True)
    assert st.priority1.isEnabled() is False
    st.set_running_state(False)
    assert st.priority1.isEnabled() is True

    st.ptp_v1_radio.setChecked(True)
    assert st.priority1.isEnabled() is False
    st.set_running_state(True)
    st.set_running_state(False)
    assert st.priority1.isEnabled() is False


def test_priority1_persistence_load_save_reset(
        user_home, monkeypatch, silenced_dialogs):
    st = _make_tab(monkeypatch, user_home)
    st.priority1.setValue(42)
    st.save_settings()
    assert user_settings("control").value("priority1", None, type=int) == 42

    from inferno_gui.ui.settings_tab import SettingsTab
    st2 = SettingsTab()
    _ensure_app().processEvents()
    assert st2.priority1.value() == 42

    st2.reset_to_defaults()
    assert st2.priority1.value() == 251
    assert user_settings("control").value("priority1", None, type=int) == 251


def test_priority1_dirty_tracking(user_home, monkeypatch, silenced_dialogs):
    st = _make_tab(monkeypatch, user_home)
    assert st.has_unsaved_changes() is False

    st.priority1.setValue(42)
    assert st.has_unsaved_changes() is True

    st.save_settings()
    assert st.has_unsaved_changes() is False


def test_save_writes_role_and_priority_flat(
        user_home, monkeypatch, silenced_dialogs):
    _make_tab(monkeypatch, user_home)
    import tomllib

    from inferno_gui.core.config import get_default_statime_config
    from inferno_gui.ui.settings_tab import SettingsTab

    _write_statime_configs(FLAT_CONFIG, FLAT_CONFIG)
    st = SettingsTab()
    _ensure_app().processEvents()
    st.priority1.setValue(42)
    st.save_settings()

    v1 = tomllib.loads(get_default_statime_config("v1").read_text())
    v2 = tomllib.loads(get_default_statime_config("v2").read_text())

    assert v1["slave-only"] is True
    assert v1["priority1"] == 200
    assert v2["slave-only"] is False
    assert v2["priority1"] == 42

    for data in (v1, v2):
        assert data["domain"] == 0
        assert data["loglevel"] == "trace"
        assert data["custom"] == "keep"
        assert isinstance(data["port"], list)
        assert data["port"][0]["interface"] == "eth0"


@pytest.mark.parametrize(
    "content",
    [
        '[[port]]\ninterface = "eth0"\n',
        'domain = 0\n\n[[port]]\ninterface = "eth0"\n',
    ],
    ids=["port-only", "missing-loglevel"],
)
def test_save_flat_config_with_missing_optional_keys_stays_flat(
        user_home, monkeypatch, silenced_dialogs, content):
    _make_tab(monkeypatch, user_home)
    import tomllib

    from inferno_gui.core.config import get_default_statime_config
    from inferno_gui.ui.settings_tab import SettingsTab

    _write_statime_configs(content, content)
    st = SettingsTab()
    _ensure_app().processEvents()
    st.ptp_domain.setValue(7)
    st.sync_interval.setValue(-1)
    st.announce_interval.setValue(2)
    st.priority1.setValue(42)
    st.save_settings()

    configs = {
        ver: tomllib.loads(get_default_statime_config(ver).read_text())
        for ver in ("v1", "v2")
    }
    assert configs["v1"]["slave-only"] is True
    assert configs["v2"]["slave-only"] is False
    assert "priority1" not in configs["v1"]
    assert configs["v2"]["priority1"] == 42
    for data in configs.values():
        assert data["domain"] == 7
        assert data["loglevel"] == "trace"
        assert "log_level" not in data
        assert "global" not in data
        assert data["port"][0]["interface"] == "eth0"
        assert data["port"][0]["sync-interval"] == -1
        assert data["port"][0]["announce-interval"] == 2


def test_save_legacy_global_with_canonical_loglevel_preserves_key(
        user_home, monkeypatch, silenced_dialogs):
    _make_tab(monkeypatch, user_home)
    import tomllib

    from inferno_gui.core.config import get_default_statime_config
    from inferno_gui.ui.settings_tab import SettingsTab

    content = (
        "[global]\n"
        "domain = 0\n"
        'loglevel = "info"\n'
        'interface = "eth0"\n'
        "\n[port]\n"
        "sync_interval = 0\n"
        "announce_interval = 1\n"
    )
    _write_statime_configs(content, content)
    st = SettingsTab()
    _ensure_app().processEvents()
    st.save_settings()

    for ver in ("v1", "v2"):
        data = tomllib.loads(get_default_statime_config(ver).read_text())
        assert data["global"]["loglevel"] == "trace"
        assert "log_level" not in data["global"]
        assert "loglevel" not in data
        assert "log_level" not in data


def test_save_writes_role_and_priority_legacy_global(
        user_home, monkeypatch, silenced_dialogs):
    _make_tab(monkeypatch, user_home)
    import tomllib

    from inferno_gui.core.config import get_default_statime_config
    from inferno_gui.ui.settings_tab import SettingsTab

    _write_statime_configs(INSTALLER_TEMPLATE_V1, INSTALLER_TEMPLATE_V2)
    st = SettingsTab()
    _ensure_app().processEvents()
    st.priority1.setValue(42)
    st.save_settings()

    v1 = tomllib.loads(get_default_statime_config("v1").read_text())
    v2 = tomllib.loads(get_default_statime_config("v2").read_text())

    assert v1["global"]["slave-only"] is True
    assert v2["global"]["slave-only"] is False
    assert v2["global"]["priority1"] == 42
    assert "priority1" not in v1["global"]
    for data in (v1, v2):
        assert "slave-only" not in data
        assert "priority1" not in data
        assert data["global"]["interface"] == "eth0"
        assert data["global"]["domain"] == 0
        assert data["global"]["log_level"] == "trace"
        assert data["port"]["sync_interval"] == 0
        assert data["port"]["announce_interval"] == 1
        assert data["port"]["announce_receipt_timeout"] == 3
        assert data["port"]["delay_mechanism"] == "E2E"
    assert v2["global"]["two_step_flag"] is True


def test_save_skips_unrelated_malformed_config(
        user_home, monkeypatch, silenced_dialogs):
    st = _make_tab(monkeypatch, user_home)
    from inferno_gui.core.config import get_default_statime_config

    _write_statime_configs('foo = "bar"\n', 'foo = "bar"\n')
    paths = {
        ver: get_default_statime_config(ver) for ver in ("v1", "v2")
    }
    before = {ver: path.read_bytes() for ver, path in paths.items()}

    st.ptp_domain.setValue(9)
    st.save_settings()

    for ver, path in paths.items():
        after = path.read_bytes()
        assert after == before[ver], f"{ver} config was modified: {after!r}"
        assert b"global" not in after
        assert b"slave-only" not in after
        assert b"priority1" not in after
        assert b"domain" not in after
