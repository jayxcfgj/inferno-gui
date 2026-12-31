# tests/test_ptp_cleanup.py
"""Lifecycle-Tests: Inferno-PipeWire-Nodes werden auch bei PTP-Prozess-Tod
aufgeraeumt, und die Node-Erkennung parst Bloecke statt Index-Paare.

Regression: endet statime von selbst (z. B. externer PTP-Konflikt), rief
`_ptp_finished` bisher kein `_destroy_pipewire_nodes()` auf. Die
Inferno_sink/Inferno_source-Nodes blieben am Leben und hielten ueber den
ALSA-Plugin-DeviceServer mDNS-Heartbeats am Senden -> NetAudio zeigte
`inferno.local.` weiterhin online.

Run: QT_QPA_PLATFORM=offscreen /tmp/opencode/inferno-dev/bin/python -m pytest tests/test_ptp_cleanup.py -q
"""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PyQt6.QtCore import QProcess, QSettings

# QSettings-Speicher auf ein Temp-Verzeichnis umleiten (siehe test_node_args).
_TEMPS = tempfile.mkdtemp(prefix="inferno-gui-test-settings-")
QSettings.setPath(QSettings.Format.NativeFormat, QSettings.Scope.UserScope, _TEMPS)

_APP = None


def _get_app():
    global _APP
    from PyQt6.QtWidgets import QApplication

    _APP = QApplication.instance() or QApplication(sys.argv)
    return _APP


class _Signal:
    def connect(self, *args, **kwargs):
        pass


class _FakeQProcess:
    """QProcess-Ersatz: keine echten Prozesse, sudo-Check liefert 0."""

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

    def readAllStandardOutput(self):
        return b""

    def readAllStandardError(self):
        return b""


class _FakeResult:
    def __init__(self, stdout="", stderr="", returncode=0):
        self.stdout = stdout
        self.stderr = stderr
        self.returncode = returncode


def _make_tab(monkeypatch, config_name="inferno", config_load_result=True):
    """ControlTab mit gemockten Externals; _destroy bleibt standardmaessig
    unangetastet, damit Tests es gezielt mocken koennen.

    InfernoConfig und send_mdns_goodbye werden deterministisch gemockt
    (kein Zugriff auf die echte ~/.asoundrc, kein echtes Netzwerk-I/O);
    goodbye-Aufrufe landen in ``ct._goodbye_calls``.
    """
    _get_app()

    import inferno_gui.core.config as cfg_mod
    import inferno_gui.ui.control_tab as ct_mod
    from inferno_gui.ui.control_tab import ControlTab

    class _FakeInfernoConfig:
        name = config_name

        def __init__(self, config_path=None):
            self.config_path = config_path
            self.load_calls = 0

        def load(self):
            self.load_calls += 1
            return config_load_result

    goodbye_calls = []

    def _fake_send_goodbye(interface_ip, hostname, **kwargs):
        goodbye_calls.append(
            {"interface_ip": interface_ip, "hostname": hostname, **kwargs})

    monkeypatch.setattr(ct_mod, "QProcess", _FakeQProcess)
    monkeypatch.setattr(ct_mod, "InfernoConfig", _FakeInfernoConfig)
    monkeypatch.setattr(ct_mod, "send_mdns_goodbye", _fake_send_goodbye)
    monkeypatch.setattr(cfg_mod, "get_available_interfaces", lambda: [])
    monkeypatch.setattr(cfg_mod, "get_interface_ip", lambda iface: None)
    monkeypatch.setattr(cfg_mod, "get_statime_binary", lambda: Path("/bin/sh"))
    config_tmp = Path(tempfile.mkdtemp(prefix="inferno-test-cfg-")) / "statime-v2.toml"
    monkeypatch.setattr(cfg_mod, "get_default_statime_config",
                        lambda v="v2": config_tmp)

    ct = ControlTab()
    _get_app().processEvents()
    ct._goodbye_calls = goodbye_calls

    # Deterministisch gewaehlte Schnittstelle mit bekannter IP.
    ct.interface_combo.blockSignals(True)
    ct.interface_combo.addItem("eth-test", "eth-test")
    ct.interface_combo.setCurrentIndex(ct.interface_combo.findData("eth-test"))
    ct.interface_combo.blockSignals(False)
    ct._interface_ips["eth-test"] = "192.168.7.42"
    return ct


# Realistischer `pw-cli ls Node`-Output: normale Nodes, ein Node-Block ohne
# node.name (frueher verschob das die Index-Paarung), dann die Inferno-Nodes.
_LS_WITH_INFERNO = (
    '\tid 42, type PipeWire:Interface:Node/3\n'
    '\t\tfactory.name = "support.null-audio-sink"\n'
    '\t\tnode.name = "alsa_output.usb-headset"\n'
    '\t\tmedia.class = "Audio/Sink"\n'
    '\tid 77, type PipeWire:Interface:Node/3\n'
    '\t\tfactory.name = "client-node"\n'
    '\t\tmedia.class = "Audio/Source/Virtual"\n'
    '\tid 102, type PipeWire:Interface:Node/3\n'
    '\t\tnode.name = "alsa_input.pci"\n'
    '\tid 201, type PipeWire:Interface:Node/3\n'
    '\t\tnode.name = "Inferno_source"\n'
    '\t\tmedia.class = "Audio/Source"\n'
    '\tid 334, type PipeWire:Interface:Node/3\n'
    '\t\tnode.name = "Inferno_sink"\n'
    '\t\tmedia.class = "Audio/Sink"\n'
)

_LS_AFTER_DESTROY = (
    '\tid 42, type PipeWire:Interface:Node/3\n'
    '\t\tnode.name = "alsa_output.usb-headset"\n'
    '\t\tmedia.class = "Audio/Sink"\n'
    '\tid 77, type PipeWire:Interface:Node/3\n'
    '\t\tfactory.name = "client-node"\n'
    '\tid 102, type PipeWire:Interface:Node/3\n'
    '\t\tnode.name = "alsa_input.pci"\n'
)

_LS_REMAINING_INFERNO = (
    '\tid 42, type PipeWire:Interface:Node/3\n'
    '\t\tnode.name = "alsa_output.usb-headset"\n'
    '\tid 334, type PipeWire:Interface:Node/3\n'
    '\t\tnode.name = "Inferno_sink"\n'
)


def _patch_pw_cli(monkeypatch, results):
    """subprocess.run fuer pw-cli der Reihe nach mocks; Befehle aufzeichnen."""
    import inferno_gui.ui.control_tab as ct_mod

    calls = []
    queue = list(results)

    def _run(args, **kwargs):
        calls.append(list(args))
        if queue:
            item = queue.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        return _FakeResult()

    monkeypatch.setattr(ct_mod.subprocess, "run", _run)
    return calls


def test_destroy_parses_blocks_and_verifies_removal(monkeypatch):
    ct = _make_tab(monkeypatch)
    sentinel_factory = object()
    ct._probe_socket_factory = sentinel_factory
    ct._pipewire_nodes_active = True
    calls = _patch_pw_cli(monkeypatch, [
        _FakeResult(stdout=_LS_WITH_INFERNO),
        _FakeResult(returncode=0),
        _FakeResult(returncode=0),
        _FakeResult(stdout=_LS_AFTER_DESTROY),
    ])

    ct._destroy_pipewire_nodes()

    destroy_calls = [c for c in calls if c[:2] == ["pw-cli", "destroy"]]
    assert len(destroy_calls) == 2
    assert {c[2] for c in destroy_calls} == {"201", "334"}
    assert ct._pipewire_nodes_active is False

    log = ct.terminal_output.toPlainText()
    assert "Destroyed Inferno_source (ID: 201)" in log
    assert "Destroyed Inferno_sink (ID: 334)" in log
    assert "Verified: no Inferno PipeWire nodes remain" in log
    # Verifikation hat stattgefunden (ls -> 2x destroy -> ls).
    assert calls[0] == ["pw-cli", "ls", "Node"]
    assert calls[-1] == ["pw-cli", "ls", "Node"]
    assert ct._goodbye_calls == [{
        "interface_ip": "192.168.7.42",
        "hostname": "inferno",
        "socket_factory": sentinel_factory,
    }]


def test_destroy_keeps_flag_true_when_nodes_remain(monkeypatch):
    ct = _make_tab(monkeypatch)
    ct._pipewire_nodes_active = True
    calls = _patch_pw_cli(monkeypatch, [
        _FakeResult(stdout=_LS_WITH_INFERNO),
        _FakeResult(returncode=0),
        _FakeResult(returncode=0),
        _FakeResult(stdout=_LS_REMAINING_INFERNO),
    ])

    ct._destroy_pipewire_nodes()

    # Destroy wurde versucht, aber die Verifikation sieht noch Inferno_sink.
    assert len([c for c in calls if c[:2] == ["pw-cli", "destroy"]]) == 2
    assert ct._pipewire_nodes_active is True
    log = ct.terminal_output.toPlainText()
    assert "still present" in log
    assert "Inferno_sink (ID: 334)" in log
    assert ct._goodbye_calls == [], \
        "no goodbye while Inferno nodes are still present"


def test_destroy_no_nodes_found_clears_flag(monkeypatch):
    ct = _make_tab(monkeypatch)
    sentinel_factory = object()
    ct._probe_socket_factory = sentinel_factory
    ct._pipewire_nodes_active = True
    calls = _patch_pw_cli(monkeypatch, [
        _FakeResult(stdout=_LS_AFTER_DESTROY),
    ])

    ct._destroy_pipewire_nodes()

    assert calls == [["pw-cli", "ls", "Node"]]
    assert ct._pipewire_nodes_active is False
    assert "No Inferno PipeWire nodes found to destroy" in ct.terminal_output.toPlainText()
    assert ct._goodbye_calls == [{
        "interface_ip": "192.168.7.42",
        "hostname": "inferno",
        "socket_factory": sentinel_factory,
    }]


def test_destroy_timeout_leaves_flag_unchanged(monkeypatch):
    import subprocess

    ct = _make_tab(monkeypatch)
    ct._pipewire_nodes_active = True
    _patch_pw_cli(monkeypatch, [subprocess.TimeoutExpired("pw-cli", 5)])

    ct._destroy_pipewire_nodes()

    assert ct._pipewire_nodes_active is True
    assert "timed out" in ct.terminal_output.toPlainText()
    assert ct._goodbye_calls == [], "timeout must not send a goodbye"


def test_destroy_verify_nonzero_rc_does_not_send_goodbye(monkeypatch):
    ct = _make_tab(monkeypatch)
    ct._pipewire_nodes_active = True
    _patch_pw_cli(monkeypatch, [
        _FakeResult(stdout=_LS_WITH_INFERNO),
        _FakeResult(returncode=0),
        _FakeResult(returncode=0),
        _FakeResult(stdout=_LS_AFTER_DESTROY, stderr="error",
                    returncode=1),
    ])

    ct._destroy_pipewire_nodes()

    assert ct._pipewire_nodes_active is True
    assert "Could not verify PipeWire node removal" in ct.terminal_output.toPlainText()
    assert ct._goodbye_calls == [], \
        "failed verification must not send a goodbye"


def test_destroy_verify_timeout_does_not_send_goodbye(monkeypatch):
    import subprocess

    ct = _make_tab(monkeypatch)
    ct._pipewire_nodes_active = True
    _patch_pw_cli(monkeypatch, [
        _FakeResult(stdout=_LS_WITH_INFERNO),
        _FakeResult(returncode=0),
        _FakeResult(returncode=0),
        subprocess.TimeoutExpired("pw-cli", 5),
    ])

    ct._destroy_pipewire_nodes()

    assert ct._pipewire_nodes_active is True
    assert ct._goodbye_calls == [], "verify timeout must not send a goodbye"


def test_send_mdns_goodbye_uses_default_name_when_config_missing(monkeypatch):
    ct = _make_tab(monkeypatch, config_name="Inferno",
                   config_load_result=False)
    sentinel_factory = object()
    ct._probe_socket_factory = sentinel_factory

    ct._send_mdns_goodbye()

    assert ct._goodbye_calls == [{
        "interface_ip": "192.168.7.42",
        "hostname": "Inferno",
        "socket_factory": sentinel_factory,
    }]


def test_send_mdns_goodbye_error_is_logged_and_swallowed(monkeypatch):
    ct = _make_tab(monkeypatch)
    import inferno_gui.ui.control_tab as ct_mod

    def _broken_config(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(ct_mod, "InfernoConfig", _broken_config)

    ct._send_mdns_goodbye()

    assert ct._goodbye_calls == []
    assert "Warning: Could not send mDNS goodbye: boom" \
        in ct.terminal_output.toPlainText()


def test_ptp_finished_destroys_nodes_on_unexpected_exit(monkeypatch):
    ct = _make_tab(monkeypatch)
    calls = []

    def _fake_destroy():
        calls.append(True)
        ct._pipewire_nodes_active = False

    monkeypatch.setattr(ct, "_destroy_pipewire_nodes", _fake_destroy)
    ct._pipewire_nodes_active = True
    ct.is_ptp_running = True
    stopped = []
    ct.ptp_stopped.connect(lambda: stopped.append(True))

    ct._ptp_finished(1, QProcess.ExitStatus.CrashExit)

    assert calls == [True]
    assert stopped == [True]
    assert ct._pipewire_nodes_active is False


def test_ptp_finished_cleans_up_even_if_not_was_running(monkeypatch):
    ct = _make_tab(monkeypatch)
    calls = []
    monkeypatch.setattr(
        ct, "_destroy_pipewire_nodes",
        lambda: (calls.append(True), setattr(ct, "_pipewire_nodes_active", False)))
    ct._pipewire_nodes_active = True
    ct.is_ptp_running = False

    ct._ptp_finished(1, 0)

    assert calls == [True]


def test_ptp_finished_startup_failure_without_nodes_no_destroy(monkeypatch):
    ct = _make_tab(monkeypatch)
    calls = []
    monkeypatch.setattr(ct, "_destroy_pipewire_nodes", lambda: calls.append(True))
    ct._pipewire_nodes_active = False
    ct.is_ptp_running = False

    ct._ptp_finished(1, QProcess.ExitStatus.CrashExit)

    assert calls == []


def test_stop_ptp_destroys_only_when_nodes_active(monkeypatch):
    ct = _make_tab(monkeypatch)
    calls = []
    monkeypatch.setattr(ct, "_destroy_pipewire_nodes", lambda: calls.append(True))

    ct._pipewire_nodes_active = False
    ct._ptp_starting = False
    ct.is_ptp_running = False
    ct.stop_ptp()
    assert calls == []

    ct._pipewire_nodes_active = True
    ct.stop_ptp()
    assert calls == [True]


def test_stop_ptp_no_duplicate_destroy_after_finished(monkeypatch):
    ct = _make_tab(monkeypatch)
    calls = []

    def _fake_destroy():
        calls.append(True)
        ct._pipewire_nodes_active = False

    monkeypatch.setattr(ct, "_destroy_pipewire_nodes", _fake_destroy)
    ct._pipewire_nodes_active = True
    ct.is_ptp_running = True

    class _FinishingProcess:
        def terminate(self):
            pass

        def waitForFinished(self, timeout=None):
            # Prozess endet waehrend waitForFinished -> _ptp_finished
            # raeumt Nodes auf und loescht den Flag.
            ct._ptp_finished(0, QProcess.ExitStatus.NormalExit)
            return True

        def kill(self):
            pass

    ct.ptp_process = _FinishingProcess()

    ct.stop_ptp()

    assert calls == [True]
    assert ct._pipewire_nodes_active is False
