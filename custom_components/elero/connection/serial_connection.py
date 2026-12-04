"""Asynchronous local serial transport for Elero devices."""

from __future__ import annotations

import asyncio
import logging

import serial_asyncio_fast
from serial import SerialException

from .config import SerialConfig
from .connection import Connection

_LOGGER = logging.getLogger(__name__)


class SerialConnection(Connection):
    """Direct serial connection to an Elero transmitter."""

    def __init__(self, serial_config: SerialConfig) -> None:
        super().__init__(serial_config.device)
        self._serial_config = serial_config

    async def open_connection(self) -> None:
        """Open the configured serial stream with the proven pyserial backend."""
        if self.is_open():
            return

        _LOGGER.debug("Opening serial connection to %s", self._port_name)
        try:
            reader, writer = await serial_asyncio_fast.open_serial_connection(
                url=self._serial_config.device,
                baudrate=self._serial_config.baudrate,
                bytesize=self._serial_config.bytesize,
                stopbits=self._serial_config.stopbits,
                parity=self._serial_config.parity,
            )
            self._reader = reader
            self._writer = writer
        except asyncio.CancelledError:
            raise
        except (OSError, TimeoutError, ValueError, SerialException) as err:
            _LOGGER.debug(
                "Failed to open serial port %s: %s",
                self._port_name,
                err,
                exc_info=True,
            )
            await self.close()
            raise SerialConnectionError(
                f"Failed to open serial port {self._port_name}: {err}"
            ) from err


class SerialConnectionError(Exception):
    """Raised when a local serial connection cannot be opened."""
