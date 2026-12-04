"""Asynchronous local serial transport for Elero devices."""

from __future__ import annotations

import asyncio
import logging

import serialx

from .config import SerialConfig
from .connection import Connection

_LOGGER = logging.getLogger(__name__)


class SerialConnection(Connection):
    """Direct serial connection to an Elero transmitter."""

    def __init__(self, serial_config: SerialConfig) -> None:
        super().__init__(serial_config.device)
        self._serial_config = serial_config

    async def open_connection(self) -> None:
        """Open the configured serial stream."""
        if self.is_open():
            return

        _LOGGER.debug("Opening serial connection to %s", self._port_name)
        try:
            reader, writer = await serialx.open_serial_connection(
                url=self._serial_config.device,
                baudrate=self._serial_config.baudrate,
                byte_size=self._serial_config.bytesize,
                stopbits=serialx.StopBits(self._serial_config.stopbits),
                parity=serialx.Parity(self._serial_config.parity),
            )
            self._reader = reader
            self._writer = writer
        except asyncio.CancelledError:
            raise
        except (
            OSError,
            TimeoutError,
            ValueError,
            serialx.SerialException,
            serialx.UnsupportedSetting,
        ) as err:
            await self.close()
            raise SerialConnectionError(
                f"Failed to open serial port {self._port_name}"
            ) from err


class SerialConnectionError(Exception):
    """Raised when a local serial connection cannot be opened."""
