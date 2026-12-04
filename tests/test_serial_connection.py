"""Tests for the local pyserial-asyncio-fast transport adapter."""

from __future__ import annotations

import asyncio
import fcntl
import os
import pty
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import serial_asyncio_fast

from custom_components.elero.connection.config import SerialConfig
from custom_components.elero.connection.serial_connection import (
    SerialConnection,
    SerialConnectionError,
)
from custom_components.elero.transmitter import transmitter as transmitter_module
from custom_components.elero.transmitter.transmitter import (
    EleroTransmitter,
    TransmitterConnectionError,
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


async def test_open_uses_pyserial_asyncio_fast_arguments(monkeypatch) -> None:
    reader = asyncio.StreamReader()
    writer = FakeWriter()
    open_connection = AsyncMock(return_value=(reader, writer))
    monkeypatch.setattr(serial_asyncio_fast, "open_serial_connection", open_connection)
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
        bytesize=8,
        parity="N",
        stopbits=1.0,
    )
    assert connection.reader is reader
    assert connection.writer is writer
    assert connection.is_open()
    await connection.close()
    assert writer.closed


async def test_open_wraps_backend_errors(monkeypatch) -> None:
    monkeypatch.setattr(
        serial_asyncio_fast,
        "open_serial_connection",
        AsyncMock(side_effect=FileNotFoundError("missing")),
    )
    connection = SerialConnection(
        SerialConfig(serial_number="serial", device="/dev/missing")
    )

    with pytest.raises(SerialConnectionError) as error:
        await connection.open_connection()
    assert "/dev/missing" in str(error.value)
    assert "missing" in str(error.value)
    assert not connection.is_open()


async def test_open_propagates_cancellation(monkeypatch) -> None:
    monkeypatch.setattr(
        serial_asyncio_fast,
        "open_serial_connection",
        AsyncMock(side_effect=asyncio.CancelledError),
    )
    connection = SerialConnection(
        SerialConfig(serial_number="serial", device="/dev/ttyUSB0")
    )

    with pytest.raises(asyncio.CancelledError):
        await connection.open_connection()


async def test_default_serial_settings_are_backend_compatible(monkeypatch) -> None:
    reader = asyncio.StreamReader()
    writer = FakeWriter()
    open_connection = AsyncMock(return_value=(reader, writer))
    monkeypatch.setattr(serial_asyncio_fast, "open_serial_connection", open_connection)
    connection = SerialConnection(
        SerialConfig(serial_number="serial", device="/dev/ttyUSB0")
    )

    await connection.open_connection()

    assert open_connection.await_args.kwargs["parity"] == "N"
    assert open_connection.await_args.kwargs["stopbits"] == 1.0
    await connection.close()


async def test_open_allows_existing_advisory_lock() -> None:
    master_fd, slave_fd = pty.openpty()
    device = os.ttyname(slave_fd)
    lock_fd = os.open(device, os.O_RDWR | os.O_NOCTTY)
    fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    connection = SerialConnection(SerialConfig(serial_number="serial", device=device))

    try:
        await connection.open_connection()
        assert connection.is_open()
    finally:
        await connection.close()
        os.close(lock_fd)
        os.close(master_fd)
        os.close(slave_fd)


async def test_transmitter_open_error_preserves_root_cause(monkeypatch) -> None:
    open_error = SerialConnectionError(
        "Failed to open serial port /dev/missing: device is busy"
    )
    monkeypatch.setattr(
        SerialConnection,
        "open_connection",
        AsyncMock(side_effect=open_error),
    )
    transmitter = EleroTransmitter(
        serial_config=SerialConfig(
            serial_number="AU00TZ8Z",
            device="/dev/missing",
        )
    )

    try:
        with pytest.raises(TransmitterConnectionError) as error:
            await transmitter.async_open_serial()
        assert "AU00TZ8Z" in str(error.value)
        assert "/dev/missing" in str(error.value)
        assert "device is busy" in str(error.value)
    finally:
        await transmitter.async_close()


async def test_transmitter_open_timeout_has_explicit_diagnostic(monkeypatch) -> None:
    async def never_opens(_connection) -> None:
        await asyncio.Event().wait()

    monkeypatch.setattr(SerialConnection, "open_connection", never_opens)
    transmitter = EleroTransmitter(
        serial_config=SerialConfig(
            serial_number="AU00TZ8Z",
            device="/dev/missing",
        ),
        timeout=0.01,
    )

    try:
        with pytest.raises(TransmitterConnectionError) as error:
            await transmitter.async_open_serial()
        assert "Timed out after 0.01s" in str(error.value)
        assert "AU00TZ8Z" in str(error.value)
    finally:
        await transmitter.async_close()


def test_serial_discovery_filters_for_elero_sticks(monkeypatch) -> None:
    matching = SimpleNamespace(
        device="/dev/serial/by-id/elero",
        manufacturer="elero GmbH",
        product="Transmitter Stick",
        serial_number="AU00TZ8Z",
    )
    wrong_product = SimpleNamespace(
        device="/dev/ttyUSB1",
        manufacturer="elero GmbH",
        product="Other",
        serial_number="other",
    )
    missing_serial = SimpleNamespace(
        device="/dev/ttyUSB2",
        manufacturer="elero GmbH",
        product="Transmitter Stick",
        serial_number=None,
    )

    monkeypatch.setattr(
        transmitter_module.list_ports,
        "comports",
        lambda *, include_links: (
            [matching, wrong_product, missing_serial] if include_links else []
        ),
    )

    assert EleroTransmitter.get_serial_devices() == {matching.device: matching}
