"""Offline tests for the main-zone temporary all-channel EQ commands and replies."""

# Standard-library unittest suite. No test dependencies required.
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
    """Parse an entire eISCP packet through the public status decoder."""
    return EISCPPacket.parse_status(packet(message)).iscp.message


class TestGraphicEQ(unittest.TestCase):
    """Check the main-zone query and temporary all-channel EQ reply."""

    def test_main_zone_query(self) -> None:
        """The graphic EQ is only on the main zone."""
        request = query.GraphicEQ()
        packet = EISCPPacket.from_instruction_message(request)
        self.assertEqual(packet.iscp.raw, b"!1ACEQSTN\r\n")
        self.assertIs(request.zone, Zone.MAIN)
        self.assertIs(request.code, Code.ACE)
        self.assertIs(request.kind, Kind.GRAPHIC_EQ)
        self.assertEqual(request.raw, b"ACEQSTN")
        self.assertIsNone(Code.get_from_kind_zone(Kind.GRAPHIC_EQ, Zone.ZONE2))
        with self.assertRaises(TypeError):
            command.GraphicEQ(zone=Zone.ZONE2, bands_db=(0,) * 9)

    def test_order_range_and_zero_forms(self) -> None:
        """Decode ascending bands and preserve the exact reply on the wire."""
        frame = b"ACE-18-0F-01000+00-00+01+0A+18"
        message = parse(frame)
        if not isinstance(message, status.GraphicEQ):
            self.fail("Expected a typed EQ reply")
        self.assertIs(message.zone, Zone.MAIN)
        self.assertIs(message.kind, Kind.GRAPHIC_EQ)
        self.assertEqual(message.raw, frame)
        self.assertEqual(message.bands_db, (-12.0, -7.5, -0.5, 0, 0, 0, 0.5, 5.0, 12.0))

    def test_every_legal_half_step(self) -> None:
        """Check all 49 supported half-decibel levels."""
        for step in range(-24, 25):
            with self.subTest(step=step):
                band = f"{step:+03X}".encode() if step else b"000"
                message = parse(b"ACE" + band * 9)
                if not isinstance(message, status.GraphicEQ):
                    self.fail("Expected a typed EQ reply")
                self.assertEqual(message.bands_db, (step / 2,) * 9)
                self.assertEqual(
                    command.GraphicEQ(bands_db=message.bands_db).raw, b"ACE" + band * 9
                )

    def test_reject_invalid_eq_commands(self) -> None:
        """Reject partial curves, mutable inputs, non-numbers and off-grid values."""
        for invalid in (None, "000" * 9, [0.0] * 9, (0.0,) * 8, (0.0,) * 10):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                command.GraphicEQ(bands_db=invalid)
        for invalid in (None, False, True, "0", 1.25, -12.5, 12.5, float("inf"), float("nan")):
            for pos in range(9):
                values = (0,) * pos + (invalid,) + (0,) * (8 - pos)
                with self.subTest(invalid=invalid, pos=pos), self.assertRaises(ValueError):
                    command.GraphicEQ(bands_db=values)

    def test_set_eq_in_frequency_order(self) -> None:
        """Encode mixed signs in half-decibel units and preserve band order."""
        request = command.GraphicEQ(bands_db=(-12, -7.5, -0.5, 0, -0.0, 0.0, 0.5, 5, 12))
        self.assertEqual(request.raw, b"ACE-18-0F-01000000000+01+0A+18")

    def test_invalid_curves(self) -> None:
        """Reject malformed lengths, signs, characters and out-of-range bands."""
        zero = b"000" * 9
        for payload in (b"", zero[:-3], zero[:-1], zero + b"000", zero + b"\n"):
            with self.subTest(payload=payload), self.assertRaises(OnkyoISCPMessageError):
                parse(b"ACE" + payload)
        for band in (b"+19", b"-19", b"001", b"+0a", b"+0G", b"0_1", b" 01", b"+ 0"):
            for index in range(9):
                payload = b"000" * index + band + b"000" * (8 - index)
                with (
                    self.subTest(band=band, index=index),
                    self.assertRaises(OnkyoISCPMessageError),
                ):
                    parse(b"ACE" + payload)

    def test_not_available_and_unknown_codes(self) -> None:
        """Keep the normal unavailable and raw reply paths intact."""
        message = parse(b"ACEN/A")
        if not isinstance(message, status.NotAvailable):
            self.fail("Expected the standard unavailable reply")
        self.assertIs(message.kind, Kind.GRAPHIC_EQ)
        self.assertIs(message.zone, Zone.MAIN)
        self.assertIsInstance(parse(b"XXX012"), status.Raw)


class TestGraphicEQStream(unittest.IsolatedAsyncioTestCase):
    """Exercise the stream reader with power, volume and graphic EQ packets."""

    async def test_malformed_frame_does_not_drop_next_reply(self) -> None:
        """A malformed EQ frame should yield a recoverable parsing error."""
        reader = asyncio.StreamReader()
        for message in (b"PWR01", b"MVL00", b"ACEbad", b"ACE" + b"000" * 9, b"MVL000"):
            reader.feed_data(packet(message))
        reader.feed_eof()
        self.assertIsInstance(await read_message(reader), status.Power)
        self.assertIsInstance(await read_message(reader), status.Volume)
        with self.assertLogs("aioonkyo.protocol", level="ERROR"):
            self.assertIsInstance(await read_message(reader), status.GraphicEQ)
        self.assertIsInstance(await read_message(reader), status.Volume)


if __name__ == "__main__":
    unittest.main()
