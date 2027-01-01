"""Verify bounded main-zone sleep timers and countdown replies."""

# Standard-library tests without pytest or third-party dependencies.
# ruff: noqa: INP001, PT009, PT027

import unittest

from aioonkyo import Code, Kind, Zone, command, query, status
from aioonkyo.protocol import EISCPHeader, EISCPPacket, OnkyoISCPMessageError


def parse(message: bytes) -> status.Status:
    """Decode a complete eISCP timer packet."""
    payload = b"!1" + message + b"\x1a\r\n"
    packet = EISCPHeader(data_size=len(payload)).raw + payload
    return EISCPPacket.parse_status(packet).iscp.message


class TestSleepTimer(unittest.TestCase):
    """Verify one main-zone timer independent of playback."""

    def test_sleep_query(self) -> None:
        """Keep the query on the main zone and accept an unavailable reply."""
        request = query.SleepTimer()
        self.assertIs(request.zone, Zone.MAIN)
        self.assertIs(request.code, Code.SLP)
        self.assertEqual(request.raw, b"SLPQSTN")
        self.assertIsNone(Code.get_from_kind_zone(Kind.SLEEP_TIMER, Zone.ZONE2))
        unavailable = parse(b"SLPN/A")
        if not isinstance(unavailable, status.NotAvailable):
            self.fail("Expected an unavailable timer")
        self.assertIs(unavailable.kind, Kind.SLEEP_TIMER)
        with self.assertRaises(TypeError):
            command.SleepTimer(zone=Zone.ZONE2, minutes=30)

    def test_sleep(self) -> None:
        """Restrict setters to presets but read every valid countdown minute."""
        for minutes, raw in ((0, b"OFF"), (30, b"1E"), (60, b"3C"), (90, b"5A")):
            request = command.SleepTimer(minutes=minutes)
            self.assertEqual(request.raw, b"SLP" + raw)
        for raw, minutes in [(b"OFF", 0), *((f"{i:02X}".encode(), i) for i in range(91))]:
            message = parse(b"SLP" + raw)
            if not isinstance(message, status.SleepTimer):
                self.fail("Expected a timer reading")
            self.assertEqual(message.minutes, minutes)
            self.assertEqual(message.parameter, raw)
        for invalid in (1, 29, 91, 30.0, False, True, None, "OFF"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                command.SleepTimer(minutes=invalid)

    def test_bad_sleep_reply(self) -> None:
        """Reject out-of-range, lowercase, and malformed countdown values."""
        for frame in (b"SLP5B", b"SLP5a", b"SLP1", b"SLP001", b"SLP+1", b"SLPOFF "):
            with self.subTest(frame=frame), self.assertRaises(OnkyoISCPMessageError):
                parse(frame)
