"""Tests für den Statime Log-Parser (State-Übergänge + Severity, reines Python, kein Qt)."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from inferno_gui.core.log_parser import (
    LogSeverity,
    StatimeLogParser,
    format_log_entry,
)

EST = ("2026-11-12T14:33:21.123456Z  TRACE statime::filters::kalman: "
       "Estimated offset -123.45ns+-12.3ns, freq 1.234+-0.567, delay 4567.8+-12.3")
TRANS_SLAVE = ("2026-11-12T14:33:22.123456Z  INFO statime::port: "
               "new state for port 0: Listening -> Slave")
TRANS_LISTEN = ("2026-11-12T14:33:30.123456Z  INFO statime::port: "
                "new state for port 0: Slave -> Listening")


def test_state_transition_parsed_uppercase():
    p = StatimeLogParser()
    e = p.parse_line(TRANS_SLAVE)
    assert e is not None and e.state == 'SLAVE'
    assert p.get_sync_status()['state'] == 'SLAVE'
    assert p._counters['state_changes'] == 1


def test_state_transition_clears_pending_metrics():
    p = StatimeLogParser()
    p.parse_line(EST)
    assert p.get_sync_status()['offset_ns'] is not None   # Fixture füllt Pending
    p.parse_line(TRANS_LISTEN)
    s = p.get_sync_status()
    assert s['state'] == 'LISTENING'
    assert s['offset_ns'] is None and s['freq_ppb'] is None and s['path_delay_ns'] is None


def test_same_state_transition_keeps_pending_metrics():
    """Wiederholter gleicher State ("Slave -> Slave") ist KEIN echter
    Uebergang: die Pending-Metriken duerfen nicht geloescht werden."""
    p = StatimeLogParser()
    p.parse_line(EST)
    p.parse_line(TRANS_SLAVE)         # echter Wechsel (None -> Slave): räumt auf
    p.parse_line(EST)                 # Pending neu füllen
    p.parse_line(TRANS_SLAVE)         # dieselbe Transitionszeile nochmal
    s = p.get_sync_status()
    assert s['state'] == 'SLAVE'
    assert s['offset_ns'] is not None
    assert s['freq_ppb'] is not None
    assert s['path_delay_ns'] is not None


def test_no_state_inference_from_metrics():
    p = StatimeLogParser()
    p.parse_line(EST)
    assert p.get_sync_status()['state'] == 'UNKNOWN'      # keine SLAVE-Erfindung


def test_severity_from_level_prefix():
    p = StatimeLogParser()
    e = p.parse_line("2026-11-12T14:33:21.123456Z ERROR statime::clock: Could not adjust clock frequency")
    assert e.severity == LogSeverity.ERROR
    assert p._counters['errors'] == 1
    e2 = p.parse_line("2026-11-12T14:33:21.123456Z  WARN statime::port: Duplicate sync message")
    assert e2.severity == LogSeverity.WARNING
    assert p._counters['warnings'] == 1


def test_message_text_error_word_is_not_error():
    p = StatimeLogParser()
    e = p.parse_line("2026-11-12T14:33:21.123456Z TRACE statime::socket: could not parse packet: ParseError detail")
    assert e.severity == LogSeverity.INFO
    assert p._counters['errors'] == 0


def test_estimated_line_metrics_signed_and_converted():
    p = StatimeLogParser()
    e = p.parse_line(EST)
    assert e.offset_ns == -123        # signiert + gerundet (alt: 123 via abs/int)
    assert e.freq_ppb == 1234         # 1.234 ppm → 1234 ppb (alt: 1)
    assert e.path_delay_ns == 4568    # round(4567.8) (alt: 4567)


def test_sub_ppm_frequency():
    p = StatimeLogParser()
    e = p.parse_line(EST.replace("freq 1.234", "freq 0.4"))
    assert e.freq_ppb == 400          # 0.4 ppm → 400 ppb (alt: 0)


def test_summary_message_includes_all_pending_metrics():
    p = StatimeLogParser(filter_interval=0.0)
    p.parse_line(EST)                 # Pending füllen
    e = p.parse_line("2026-11-12T14:33:25.123456Z  INFO statime::port: plain info line")
    assert e is not None
    assert "offset=-123ns" in e.message
    assert "freq=1234ppb" in e.message
    assert "path_delay=4568ns" in e.message   # alt: kein Pending-Fallback → fehlt


def test_summary_entry_keeps_zero_offset():
    p = StatimeLogParser(filter_interval=0.0)
    p.parse_line(EST)                                  # Pending -123
    zero = EST.replace("offset -123.45", "offset 0")
    e = p.parse_line(zero)
    assert e.offset_ns == 0                            # alt: `0 or pending` → -123


EST_5000 = EST.replace("offset -123.45", "offset 5000.0")


def test_summary_state_uses_display_label():
    """Summary-Zeile zeigt das Display-Label aus sync_state (state=
    Uncalibrated, alt: state=SLAVE) - derselbe Text wie im Control-Tab.
    Der Raw-State bleibt unveraendert am Entry-Objekt fuer Consumer."""
    p = StatimeLogParser(filter_interval=0.0)
    p.parse_line(TRANS_SLAVE)
    e = p.parse_line(EST_5000)
    assert e is not None
    assert "state=Uncalibrated" in e.message
    assert e.state == "SLAVE"      # Raw-State bleibt am Entry fuer Consumer


GUARD = ("2026-12-16T18:34:30.099341Z  WARN log: GUARD: detected abrupt change: "
         "-11024143 ns, delaying send log.target=\"statime\"")
INTERCLOCK = ("2026-12-16T18:48:51.131310Z  WARN log: Intermediate interclock "
              "measurement: rejecting delay 1110566.46 log.target=\"statime\"")
DELAYRESP = ("2026-12-16T18:40:23.137926Z  WARN log: Unexpected DelayResp v1 "
             "message log.target=\"statime::port::slave\"")
GUARD_CAPTURED = "[18:34:30.099341] " + GUARD


@pytest.mark.parametrize("line", [GUARD, INTERCLOCK, DELAYRESP])
def test_benign_warn_patterns_become_hints(line):
    p = StatimeLogParser()
    e = p.parse_line(line)
    assert e is not None
    assert e.severity == LogSeverity.HINT
    assert e.message.startswith('Note:')
    assert 'Note:' in e.message
    assert 'Hinweis:' not in e.message
    assert 'WARN' not in e.message
    assert '2026-12-16T' not in e.message
    assert e.raw == line
    assert p.get_sync_status()['hints'] == 1
    assert p._counters['warnings'] == 0
    assert p.get_aggregate_severity() == LogSeverity.INFO


def test_captured_timestamp_prefix_classified_like_live():
    p = StatimeLogParser()
    e = p.parse_line(GUARD_CAPTURED)
    assert e is not None
    assert e.severity == LogSeverity.HINT
    assert e.message.startswith('Note:')
    assert '2026-12-16T' not in e.message
    assert p.get_sync_status()['hints'] == 1
    assert e.raw == GUARD_CAPTURED
    assert p.get_aggregate_severity() == LogSeverity.INFO


def test_live_guard_format_has_single_timestamp():
    p = StatimeLogParser()
    e = p.parse_line(GUARD)
    assert e is not None
    out = format_log_entry(e)
    assert out.startswith('[18:34:30.099341] Note: log: GUARD:')
    assert out.count('2026-12-16T') == 0
    assert 'Hinweis:' not in out


def test_captured_guard_format_has_single_timestamp():
    p = StatimeLogParser()
    e = p.parse_line(GUARD_CAPTURED)
    assert e is not None
    out = format_log_entry(e)
    assert out.startswith('[18:34:30.099341] Note: log: GUARD:')
    assert out.count('[18:34:30.099341]') == 1
    assert out.count('2026-12-16T') == 0


def test_live_warning_format_has_single_timestamp():
    p = StatimeLogParser()
    line = "2026-12-16T18:34:30.099341Z  WARN statime::port: Duplicate sync message"
    e = p.parse_line(line)
    assert e is not None
    assert e.message == "WARN statime::port: Duplicate sync message"
    out = format_log_entry(e)
    assert out == (
        "[18:34:30.099341] WARN statime::port: Duplicate sync message"
    )
    assert out.count('[18:34:30.099341]') == 1
    assert e.raw == line


def test_non_matching_warn_stays_warning():
    p = StatimeLogParser()
    e = p.parse_line("2026-12-16T18:34:30.099341Z  WARN statime::port: Duplicate sync message")
    assert e is not None
    assert e.severity == LogSeverity.WARNING
    assert p._counters['warnings'] == 1
    assert p.get_sync_status()['hints'] == 0


def test_error_and_info_with_matching_text_are_not_hints():
    p = StatimeLogParser()
    e_err = p.parse_line(GUARD.replace("WARN", "ERROR"))
    e_info = p.parse_line(GUARD.replace("WARN", "INFO"))
    assert e_err.severity == LogSeverity.ERROR
    assert e_info.severity == LogSeverity.INFO
    assert e_err.severity != LogSeverity.HINT
    assert e_info.severity != LogSeverity.HINT
    assert p.get_sync_status()['hints'] == 0


def test_hint_message_uses_note_before_200_char_cap():
    p = StatimeLogParser()
    e = p.parse_line(GUARD + " " + "x" * 300)
    assert e is not None
    assert len(e.message) == 200
    assert 'Note:' in e.message
    assert 'Hinweis:' not in e.message
    assert 'WARN' not in e.message
    assert '2026-12-16T' not in e.message


def test_reset_clears_hints():
    p = StatimeLogParser()
    p.parse_line(GUARD)
    p.reset_counters()
    assert p.get_sync_status()['hints'] == 0
    assert p._counters['warnings'] == 0
    p.parse_line(GUARD)
    p.reset_all()
    assert p.get_sync_status()['hints'] == 0
    assert p._counters['warnings'] == 0


def test_mixed_hint_and_real_warning_aggregate_is_warning():
    p = StatimeLogParser()
    p.parse_line(GUARD)
    p.parse_line("2026-12-16T18:34:30.099341Z  WARN statime::port: Duplicate sync message")
    assert p.get_aggregate_severity() == LogSeverity.WARNING
    assert p.get_sync_status()['hints'] == 1
    assert p._counters['warnings'] == 1
