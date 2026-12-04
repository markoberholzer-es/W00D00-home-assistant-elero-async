"""Tests for persistent Elero response framing."""

from __future__ import annotations

import asyncio

import pytest

from custom_components.elero.command.command_type import CommandType
from custom_components.elero.command.command_util import CommandUtil
from custom_components.elero.connection.connection import (
    Connection,
    EleroConnectionError,
    EleroResponseTimeoutError,
)
from custom_components.elero.response.response_status import ResponseStatus


def _frame(*values: int) -> bytes:
    data = bytearray(values)
    data.append((-sum(data)) % 256)
    return bytes(data)


class FakeConnection(Connection):
    async def open_connection(self) -> None:
        """The framing tests inject a reader directly."""


class FakeWriter:
    def __init__(self) -> None:
        self.closed = False
        self.payloads: list[bytes] = []

    def is_closing(self) -> bool:
        return self.closed

    def write(self, payload: bytes) -> None:
        self.payloads.append(payload)

    async def drain(self) -> None:
        return None

    def close(self) -> None:
        self.closed = True

    async def wait_closed(self) -> None:
        return None


def test_extract_frame_waits_for_partial_data() -> None:
    connection = FakeConnection("test")
    expected = _frame(0xAA, 0x04, 0x4B, 0x00, 0x01)
    connection._read_buffer.extend(b"noise" + expected[:3])
    assert connection._extract_frame() is None

    connection._read_buffer.extend(expected[3:])
    assert connection._extract_frame() == expected


def test_invalid_checksum_resynchronizes_at_embedded_frame() -> None:
    connection = FakeConnection("test")
    valid = _frame(0xAA, 0x04, 0x4B, 0x00, 0x01)
    connection._read_buffer.extend(bytes.fromhex("AA0500") + valid)

    assert connection._extract_frame() == valid
    assert connection._read_buffer == bytearray()


def test_invalid_length_resynchronizes() -> None:
    connection = FakeConnection("test")
    valid = _frame(0xAA, 0x04, 0x4B, 0x00, 0x01)
    connection._read_buffer.extend(bytes.fromhex("AA99") + valid)
    assert connection._extract_frame() == valid


def test_confirm_frame_matches_check_packet() -> None:
    packet = CommandUtil.create_packet(CommandType.CHECK)
    frame = _frame(0xAA, 0x04, ResponseStatus.EASY_CONFIRM.value, 0x00, 0x05)

    response = Connection._analyze_frame(packet, frame)
    assert response is not None
    assert response.get_channel_ids() == [1, 3]
    assert response.get_status() is None


def test_confirm_frame_does_not_match_info_packet() -> None:
    packet = CommandUtil.create_packet(CommandType.INFO, 1)
    frame = _frame(0xAA, 0x04, ResponseStatus.EASY_CONFIRM.value, 0x00, 0x01)
    assert Connection._analyze_frame(packet, frame) is None


def test_ack_must_match_requested_channels() -> None:
    packet = CommandUtil.create_packet(CommandType.INFO, 1)
    matching = _frame(
        0xAA,
        0x05,
        ResponseStatus.EASY_ACK.value,
        0x00,
        0x01,
        ResponseStatus.TOP.value,
    )
    unrelated = _frame(
        0xAA,
        0x05,
        ResponseStatus.EASY_ACK.value,
        0x00,
        0x02,
        ResponseStatus.TOP.value,
    )

    response = Connection._analyze_frame(packet, matching)
    assert response is not None
    assert response.get_status() is ResponseStatus.TOP
    assert Connection._analyze_frame(packet, unrelated) is None


async def test_read_frame_combines_multiple_chunks() -> None:
    connection = FakeConnection("test")
    reader = asyncio.StreamReader()
    connection._reader = reader
    expected = _frame(0xAA, 0x04, 0x4B, 0x00, 0x01)

    read_task = asyncio.create_task(connection._read_frame())
    reader.feed_data(expected[:2])
    await asyncio.sleep(0)
    assert not read_task.done()

    reader.feed_data(expected[2:])
    assert await read_task == expected


async def test_read_frame_reports_eof() -> None:
    connection = FakeConnection("test")
    reader = asyncio.StreamReader()
    reader.feed_eof()
    connection._reader = reader

    with pytest.raises(EleroConnectionError, match="closed unexpectedly"):
        await connection._read_frame()


async def test_response_timeout_keeps_transport_open() -> None:
    connection = FakeConnection("test")
    reader = asyncio.StreamReader()
    writer = FakeWriter()
    connection._reader = reader
    connection._writer = writer
    packet = CommandUtil.create_packet(CommandType.INFO, 6)

    with pytest.raises(EleroResponseTimeoutError, match=r"after 0\.01s"):
        await connection.send_packet(packet, timeout=0.01)

    assert connection.is_open()
    assert not writer.closed
    assert writer.payloads == [packet.get_bytes()]

    next_packet = CommandUtil.create_packet(CommandType.INFO, 7)
    next_request = asyncio.create_task(connection.send_packet(next_packet, timeout=0.1))
    await asyncio.sleep(0)
    delayed_channel_6 = _frame(
        0xAA,
        0x05,
        ResponseStatus.EASY_ACK.value,
        0x00,
        0x20,
        ResponseStatus.BOTTOM.value,
    )
    channel_7_response = _frame(
        0xAA,
        0x05,
        ResponseStatus.EASY_ACK.value,
        0x00,
        0x40,
        ResponseStatus.TOP.value,
    )
    reader.feed_data(delayed_channel_6 + channel_7_response)

    response = await next_request
    assert response.get_channel_ids() == [7]
    assert response.get_status() is ResponseStatus.TOP
    assert connection.is_open()
    assert writer.payloads == [packet.get_bytes(), next_packet.get_bytes()]
    await connection.close()
