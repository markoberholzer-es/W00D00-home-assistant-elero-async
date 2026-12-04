"""Tests for the serialx transport adapter."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

import pytest
import serialx

from custom_components.elero.connection.config import SerialConfig
from custom_components.elero.connection.serial_connection import (
    SerialConnection,
    SerialConnectionError,
)


class FakeWriter:
    def __init__(self) -> None:
        self.closing = False
        self.closed = False

    def is_closing(self) -> bool:
        return self.closing

    def close(self) -> None:
        self.closing = True
        self.closed = True

    async def wait_closed(self) -> None:
        return None


async def test_open_uses_native_serialx_arguments(monkeypatch) -> None:
    reader = asyncio.StreamReader()
    writer = FakeWriter()
    open_connection = AsyncMock(return_value=(reader, writer))
    monkeypatch.setattr(serialx, "open_serial_connection", open_connection)
    connection = SerialConnection(
        SerialConfig(
            serial_number="serial",
            device="/dev/ttyUSB0",
            baudrate=38400,
            bytesize=8,
            parity="N",
            stopbits=1.0,
        )
    )

    await connection.open_connection()

    open_connection.assert_awaited_once_with(
        url="/dev/ttyUSB0",
        baudrate=38400,
        byte_size=8,
        parity=serialx.Parity.NONE,
        stopbits=serialx.StopBits.ONE,
    )
    assert connection.reader is reader
    assert connection.writer is writer
    assert connection.is_open()
    await connection.close()
    assert writer.closed


async def test_open_wraps_serialx_errors(monkeypatch) -> None:
    monkeypatch.setattr(
        serialx,
        "open_serial_connection",
        AsyncMock(side_effect=FileNotFoundError("missing")),
    )
    connection = SerialConnection(
        SerialConfig(serial_number="serial", device="/dev/missing")
    )

    with pytest.raises(SerialConnectionError, match="Failed to open"):
        await connection.open_connection()
    assert not connection.is_open()


async def test_open_propagates_cancellation(monkeypatch) -> None:
    monkeypatch.setattr(
        serialx,
        "open_serial_connection",
        AsyncMock(side_effect=asyncio.CancelledError),
    )
    connection = SerialConnection(
        SerialConfig(serial_number="serial", device="/dev/ttyUSB0")
    )

    with pytest.raises(asyncio.CancelledError):
        await connection.open_connection()


async def test_default_serial_settings_convert_to_serialx_enums(monkeypatch) -> None:
    reader = asyncio.StreamReader()
    writer = FakeWriter()
    open_connection = AsyncMock(return_value=(reader, writer))
    monkeypatch.setattr(serialx, "open_serial_connection", open_connection)
    connection = SerialConnection(
        SerialConfig(serial_number="serial", device="/dev/ttyUSB0")
    )

    await connection.open_connection()

    assert open_connection.await_args.kwargs["parity"] is serialx.Parity.NONE
    assert open_connection.await_args.kwargs["stopbits"] is serialx.StopBits.ONE
    await connection.close()
