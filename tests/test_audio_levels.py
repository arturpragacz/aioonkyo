"""Verify main-zone dialog enhancement and subwoofer trim frames."""

# Standard-library tests without pytest or third-party dependencies.
# ruff: noqa: INP001, PT009, PT027

import asyncio
import unittest

from aioonkyo import Code, Kind, Zone, command, query, status
from aioonkyo.protocol import EISCPHeader, EISCPPacket, OnkyoISCPMessageError, read_message


def packet(message: bytes) -> bytes:
    """Build a complete receiver reply with normal eISCP terminators."""
    payload = b"!1" + message + b"\x1a\r\n"
    return EISCPHeader(data_size=len(payload)).raw + payload


def parse(message: bytes) -> status.Status:
    """Parse a reply through the public packet decoder."""
    return EISCPPacket.parse_status(packet(message)).iscp.message


class TestAudioLevels(unittest.TestCase):
    """Check the main-zone queries, step commands and levels."""

    def test_queries_and_unavailable_replies(self) -> None:
        """Each query has only a main-zone mapping and a typed N/A route."""
        for request, code, kind in (
            (query.DialogLevel(), Code.VOC, Kind.DIALOG_LEVEL),
            (query.SubwooferLevel(), Code.SWL, Kind.SUBWOOFER_LEVEL),
        ):
            with self.subTest(code=code):
                self.assertIs(request.zone, Zone.MAIN)
                self.assertIs(request.code, code)
                self.assertEqual(request.raw, code.raw + b"QSTN")
                self.assertIsNone(Code.get_from_kind_zone(kind, Zone.ZONE2))
                unavailable = parse(code.raw + b"N/A")
                if not isinstance(unavailable, status.NotAvailable):
                    self.fail("Expected an unavailable status")
                self.assertIs(unavailable.kind, kind)
        with self.assertRaises(TypeError):
            command.DialogLevel(zone=Zone.ZONE2, level=2)
        with self.assertRaises(TypeError):
            command.SubwooferStep(zone=Zone.ZONE2, direction="up")

    def test_dialog(self) -> None:
        """Use exactly two hexadecimal digits for dialog levels."""
        for level in range(6):
            request = command.DialogLevel(level=level)
            self.assertEqual(request.raw, f"VOC0{level}".encode())
            message = parse(request.raw)
            if not isinstance(message, status.DialogLevel):
                self.fail("Expected a dialog level")
            self.assertEqual(message.level, level)
            self.assertEqual(message.raw, request.raw)
        for invalid in (-1, 6, 1.0, False, True, None, "01"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                command.DialogLevel(level=invalid)

    def test_subwoofer_steps(self) -> None:
        """Report signed half-steps, including canonical and signed zeros."""
        self.assertEqual(command.SubwooferStep(direction="up").raw, b"SWLUP")
        self.assertEqual(command.SubwooferStep(direction="down").raw, b"SWLDOWN")
        for steps in range(-30, 25):
            message = parse(f"SWL{steps:+03X}".encode())
            if not isinstance(message, status.SubwooferLevel):
                self.fail("Expected a subwoofer trim")
            self.assertEqual(message.steps, steps)
        for zero in (b"000", b"+00", b"-00"):
            message = parse(b"SWL" + zero)
            if not isinstance(message, status.SubwooferLevel):
                self.fail("Expected a subwoofer trim")
            self.assertEqual(message.steps, 0)
            self.assertEqual(message.parameter, zero)
        for invalid in ("", "up\n", "DOWN", "MVL00", True, None, []):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                command.SubwooferStep(direction=invalid)

    def test_invalid_responses(self) -> None:
        """Reject invalid widths, signs, ranges and malformed values."""
        for frame in (
            b"VOC06",
            b"VOC01 ",
            b"VOC1",
            b"VOC+1",
            b"VOC-1",
            b"VOC00\n",
            b"SWL-1F",
            b"SWL+19",
            b"SWL+1",
            b"SWL-1",
            b"SWL00",
            b"SWL001",
            b"SWL+0a",
            b"SWL-0Z",
            b"SWL 00",
            b"SWL+00\n",
        ):
            with self.subTest(frame=frame), self.assertRaises(OnkyoISCPMessageError):
                parse(frame)


class TestAudioLevelStream(unittest.IsolatedAsyncioTestCase):
    """Verify the shared stream remains usable after invalid responses."""

    async def test_interleaved_replies(self) -> None:
        """Accept unrelated frames and recover after malformed ones."""
        reader = asyncio.StreamReader()
        for raw in (b"PWR01", b"SWL99", b"VOC00", b"VOC09", b"MVL00", b"SWL-01"):
            reader.feed_data(packet(raw))
        reader.feed_eof()
        with self.assertLogs("aioonkyo.protocol", level="ERROR") as logs:
            for expected in (
                status.Power,
                status.DialogLevel,
                status.Volume,
                status.SubwooferLevel,
            ):
                self.assertIsInstance(await read_message(reader), expected)
        self.assertEqual(len(logs.records), 2)
