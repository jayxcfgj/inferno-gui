# tests/test_mdns_goodbye.py
"""Unit tests: GUI-side mDNS goodbye (core/discovery_kick.py).

Inferno's responder never sends mDNS goodbye packets (TTL 0), so a
stopped instance keeps showing as online in NetAudio for up to its
4500 s record TTL.  After the Inferno PipeWire nodes are confirmed
destroyed the GUI multicasts a PTR-only goodbye response (TTL 0) from
the selected Dante interface.

Under test:
- build_mdns_goodbye_packet(): pure DNS response builder (no I/O).
- send_mdns_goodbye(): multicast PTR goodbye three times; tries source
  port 5353; must NEVER raise (best-effort, like the discovery probe).

Run: QT_QPA_PLATFORM=offscreen /tmp/opencode/inferno-dev/bin/python \
    -m pytest tests/test_mdns_goodbye.py -q
"""
import logging
import os
import socket
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from inferno_gui.core.discovery_kick import (
    DEFAULT_GOODBYE_SERVICE_TYPES,
    build_mdns_goodbye_packet,
    send_mdns_goodbye,
)

# ── build_mdns_goodbye_packet: pure packet builder ────────────────────


def _expected_answer(owner: bytes, host_label: bytes) -> bytes:
    rdata = host_label + owner
    return (
        owner
        + b"\x00\x0c"                # TYPE = PTR (12)
        + b"\x00\x01"                # CLASS = IN (1)
        + b"\x00\x00\x00\x00"        # TTL = 0 (goodbye)
        + len(rdata).to_bytes(2, "big")
        + rdata
    )


def test_default_goodbye_packet_is_exact_wire_format():
    """Flags 0x8400 response+AA, QDCOUNT 0, two PTR answers (TTL 0,
    class IN) for arc+cmc with the hostname as one label in RDATA."""
    owner_arc = b"\x0d_netaudio-arc\x04_udp\x05local\x00"
    owner_cmc = b"\x0d_netaudio-cmc\x04_udp\x05local\x00"
    host = b"\x07inferno"
    header = (
        b"\x00\x00"        # ID = 0
        b"\x84\x00"        # flags 0x8400 (QR=1 response, AA=1)
        b"\x00\x00"        # QDCOUNT = 0
        b"\x00\x02"        # ANCOUNT = 2
        b"\x00\x00"        # NSCOUNT = 0
        b"\x00\x00"        # ARCOUNT = 0
    )
    expected = (
        header
        + _expected_answer(owner_arc, host)
        + _expected_answer(owner_cmc, host)
    )
    packet = build_mdns_goodbye_packet("inferno")
    assert DEFAULT_GOODBYE_SERVICE_TYPES == (
        "_netaudio-arc._udp.local",
        "_netaudio-cmc._udp.local",
    )
    assert packet == expected
    assert len(packet) == 152


def test_custom_service_types_single_answer():
    packet = build_mdns_goodbye_packet(
        "inferno", ("_http._tcp.local",))
    assert packet[:12] == (
        b"\x00\x00\x84\x00\x00\x00\x00\x01\x00\x00\x00\x00")
    owner = b"\x05_http\x04_tcp\x05local\x00"
    assert packet[12:] == _expected_answer(owner, b"\x07inferno")


def test_hostname_with_dot_stays_one_label():
    """Inferno registers the friendly hostname as a SINGLE DNS label,
    so dots inside it must not become separate labels."""
    packet = build_mdns_goodbye_packet(
        "my.device", ("_netaudio-arc._udp.local",))
    assert (
        b"\x09my.device\x0d_netaudio-arc\x04_udp\x05local\x00" in packet
    )
    assert b"\x02my\x06device" not in packet


def test_long_ascii_hostname_truncated_to_31_bytes():
    packet = build_mdns_goodbye_packet(
        "a" * 40, ("_netaudio-arc._udp.local",))
    assert (
        b"\x1f" + b"a" * 31 + b"\x0d_netaudio-arc\x04_udp\x05local\x00"
        in packet
    )
    assert b"\x1f" + b"a" * 32 not in packet


def test_unicode_hostname_truncated_on_utf8_char_boundary():
    # "ü" is 2 UTF-8 bytes: 15 chars fit in 31 bytes (30), 16 would be 32.
    packet = build_mdns_goodbye_packet(
        "ü" * 20, ("_netaudio-arc._udp.local",))
    expected_2byte = bytes([30]) + ("ü" * 15).encode("utf-8")
    assert (
        expected_2byte + b"\x0d_netaudio-arc\x04_udp\x05local\x00" in packet
    )
    # 4-byte emoji: 7 chars fit (28 bytes), 8 would be 32.
    packet4 = build_mdns_goodbye_packet(
        "😀" * 10, ("_netaudio-arc._udp.local",))
    expected_4byte = bytes([28]) + ("😀" * 7).encode("utf-8")
    assert (
        expected_4byte + b"\x0d_netaudio-arc\x04_udp\x05local\x00" in packet4
    )


def test_empty_hostname_is_rejected():
    with pytest.raises(ValueError):
        build_mdns_goodbye_packet("")


@pytest.mark.parametrize("service_type", [
    "_netaudio-arc..local",
    ".local",
    "local.",
    "",
])
def test_empty_service_labels_are_rejected(service_type):
    with pytest.raises(ValueError):
        build_mdns_goodbye_packet("inferno", (service_type,))


# ── send_mdns_goodbye: best-effort multicast response ────────────────


class FakeSocket:
    """Records setsockopt/bind/sendto/close; no real I/O ever happens."""

    def __init__(self, family, sock_type, bind_error=None, send_error=None):
        assert family == socket.AF_INET, "goodbye must use IPv4"
        assert sock_type == socket.SOCK_DGRAM, "goodbye must use UDP"
        self.setsockopt_calls = []
        self.bind_calls = []
        self.sent = []
        self.closed = False
        self._bind_error = bind_error
        self._send_error = send_error

    def setsockopt(self, level, optname, value):
        self.setsockopt_calls.append((level, optname, value))

    def bind(self, addr):
        self.bind_calls.append(addr)
        if self._bind_error is not None:
            raise self._bind_error

    def sendto(self, data, addr):
        if self._send_error is not None:
            raise self._send_error
        self.sent.append((bytes(data), addr))

    def close(self):
        self.closed = True


class FakeSocketFactory:
    """Injectable socket factory: hands out FakeSockets."""

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.sockets = []

    def __call__(self, family, sock_type):
        sock = FakeSocket(family, sock_type, **self.kwargs)
        self.sockets.append(sock)
        return sock


def test_send_goodbye_binds_sets_options_and_sends_three_times():
    factory = FakeSocketFactory()
    send_mdns_goodbye(
        "192.168.7.42", "inferno", socket_factory=factory)
    assert len(factory.sockets) == 1, "one goodbye = one socket"
    sock = factory.sockets[0]
    assert sock.bind_calls == [("", 5353)]
    calls = sock.setsockopt_calls
    assert (socket.SOL_SOCKET, socket.SO_REUSEADDR, 1) in calls
    if hasattr(socket, "SO_REUSEPORT"):
        assert (socket.SOL_SOCKET, socket.SO_REUSEPORT, 1) in calls
    assert (socket.IPPROTO_IP, socket.IP_MULTICAST_IF,
            socket.inet_aton("192.168.7.42")) in calls
    assert (socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255) in calls
    assert (socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 1) in calls
    expected = build_mdns_goodbye_packet("inferno")
    assert len(sock.sent) == 3, "goodbye is sent three times"
    for packet, addr in sock.sent:
        assert addr == ("224.0.0.251", 5353)
        assert packet == expected
    assert sock.closed, "socket must be closed after the goodbye"


def test_send_goodbye_without_interface_and_custom_service_types():
    factory = FakeSocketFactory()
    send_mdns_goodbye(
        None,
        "inferno",
        ("_http._tcp.local",),
        socket_factory=factory,
    )
    sock = factory.sockets[0]
    assert all(opt != socket.IP_MULTICAST_IF
               for (_lvl, opt, _val) in sock.setsockopt_calls)
    expected = build_mdns_goodbye_packet(
        "inferno", ("_http._tcp.local",))
    assert [packet for packet, _addr in sock.sent] == [expected] * 3
    assert sock.closed


def test_send_goodbye_continues_when_bind_fails():
    factory = FakeSocketFactory(bind_error=OSError("address in use"))
    send_mdns_goodbye(
        "192.168.7.42", "inferno", socket_factory=factory)
    sock = factory.sockets[0]
    assert sock.bind_calls == [("", 5353)]
    assert len(sock.sent) == 3, "bind failure must fall back to ephemeral port"
    assert sock.closed


def test_send_goodbye_swallows_socket_creation_error(caplog):
    def broken_factory(family, sock_type):
        raise OSError("cannot create socket")

    with caplog.at_level(logging.WARNING,
                         logger="inferno_gui.core.discovery_kick"):
        send_mdns_goodbye(None, "inferno", socket_factory=broken_factory)
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert warnings, "socket error must be logged as a warning"
    assert any("goodbye" in r.getMessage() for r in warnings)


def test_send_goodbye_swallows_send_error_and_closes(caplog):
    factory = FakeSocketFactory(send_error=OSError("network unreachable"))
    with caplog.at_level(logging.WARNING,
                         logger="inferno_gui.core.discovery_kick"):
        send_mdns_goodbye(
            "192.168.7.42", "inferno", socket_factory=factory)
    assert factory.sockets[0].closed, "socket must be closed even on error"
    assert any(
        r.levelno == logging.WARNING and "goodbye" in r.getMessage()
        for r in caplog.records
    )


def test_send_goodbye_swallows_invalid_hostname(caplog):
    factory = FakeSocketFactory()
    with caplog.at_level(logging.WARNING,
                         logger="inferno_gui.core.discovery_kick"):
        send_mdns_goodbye(None, "", socket_factory=factory)
    assert factory.sockets == [], "invalid hostname must not open a socket"
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert warnings
    assert any("goodbye" in r.getMessage() for r in warnings)
