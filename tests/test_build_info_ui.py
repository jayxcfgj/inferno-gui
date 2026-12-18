# tests/test_build_info_ui.py
"""Build info in the Settings tab and the About dialog.

The Settings tab shows the three-line build info inside the Config Files
group (after the ALSA plugin status) and the About dialog shows the same
text under the version label, so users can tell which GUI build, which
Inferno fork build and which Statime build they are running.

Run: QT_QPA_PLATFORM=offscreen python3 -m pytest tests/test_build_info_ui.py -q
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pathlib import Path

import pytest
from PyQt6.QtWidgets import QApplication, QGroupBox, QLabel

ROOT = Path(__file__).resolve().parent.parent

# Hold a module-level reference: a temporary QApplication() expression is
# garbage-collected immediately, which aborts later widget construction.
_app = QApplication.instance() or QApplication(sys.argv)

# Exact three-line text the UI must display (format_build_info_text shape).
BUILD_INFO_TEXT = (
    "GUI: network-audio-fork @ bc05f29\n"
    "Inferno: network-audio/inferno dev @ 4e1ba25 (release)\n"
    "Statime: teodly/statime inferno-dev @ 244f20a"
)

# The About dialog's fixed size (tests/test_about_dialog.py geometry probe).
ABOUT_SIZE = (460, 520)


@pytest.fixture
def user_home(monkeypatch, tmp_path):
    """Redirect QSettings/get_actual_user_home to a fresh fake home
    (pattern from tests/test_settings_latency.py)."""
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    import inferno_gui.core.app_settings as app_settings
    import inferno_gui.core.config as config
    monkeypatch.setattr(app_settings, "get_actual_user_home", lambda: fake_home)
    monkeypatch.setattr(config, "get_actual_user_home", lambda: fake_home)
    settings = app_settings.user_settings("control")
    settings.clear()
    settings.sync()
    return fake_home


def _fake_interfaces(monkeypatch):
    import inferno_gui.core.config as config
    import inferno_gui.ui.settings_tab as settings_tab
    monkeypatch.setattr(config, "get_available_interfaces", lambda: ["eth0"])
    monkeypatch.setattr(config, "get_interface_ip", lambda iface: "10.0.0.1")
    monkeypatch.setattr(settings_tab, "get_available_interfaces", lambda: ["eth0"])
    monkeypatch.setattr(settings_tab, "get_interface_ip", lambda iface: "10.0.0.1")


def _make_tab(monkeypatch):
    _fake_interfaces(monkeypatch)
    from inferno_gui.ui.settings_tab import SettingsTab
    st = SettingsTab()
    _app.processEvents()
    return st


def test_settings_build_info_label(user_home, monkeypatch):
    """Settings tab: word-wrapped build info label in Config Files, after
    the ALSA plugin status."""
    monkeypatch.setattr(
        "inferno_gui.ui.settings_tab.format_build_info_text",
        lambda: BUILD_INFO_TEXT,
        raising=False,
    )
    st = _make_tab(monkeypatch)

    label = st.build_info_label
    assert isinstance(label, QLabel)
    assert label.text() == BUILD_INFO_TEXT
    assert label.wordWrap() is True
    assert "color: #aaa" in label.styleSheet()
    assert "font-size: 11px" in label.styleSheet()

    # Same group as the config-file buttons, i.e. the Config Files group.
    parent = st.asoundrc_btn.parentWidget()
    assert isinstance(parent, QGroupBox)
    assert parent.title() == "Config Files"
    assert label.parentWidget() is parent

    # Inserted after the ALSA plugin status label.
    config_layout = parent.layout()
    assert config_layout.indexOf(label) > config_layout.indexOf(
        st.alsa_plugin_status
    )


def test_about_build_info_label(user_home, monkeypatch):
    """About dialog: a label with the same three-line build info text."""
    monkeypatch.setattr(
        "inferno_gui.ui.about_dialog.format_build_info_text",
        lambda: BUILD_INFO_TEXT,
        raising=False,
    )
    from inferno_gui.ui.about_dialog import AboutDialog
    dlg = AboutDialog()
    dlg.show()
    _app.processEvents()

    texts = [lbl.text() for lbl in dlg.findChildren(QLabel)]
    assert BUILD_INFO_TEXT in texts

    assert (dlg.width(), dlg.height()) == ABOUT_SIZE, (
        f"fixed size changed: {dlg.width()}x{dlg.height()}"
    )


def test_description_uses_dante_only_wording():
    """The product description presents Inferno as an unofficial Dante
    virtual soundcard; pyproject metadata matches and drops the AES67
    keyword."""
    from inferno_gui.core.version import __description__

    assert __description__ == (
        "A Linux desktop tool for managing Inferno, an unofficial Dante "
        "virtual soundcard, with PipeWire."
    )
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert f'description = "{__description__}"' in pyproject
    assert '"aes67"' not in pyproject
