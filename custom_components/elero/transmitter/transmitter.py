"""High-level asynchronous Elero transmitter interface."""

from __future__ import annotations

import asyncio
import logging
import time

from serial.tools import list_ports
from serial.tools.list_ports_common import ListPortInfo

from ..command.command import Command, CommandResult
from ..command.command_queue import (
    CommandPreemptedError,
    CommandQueue,
    CommandQueueClosedError,
)
from ..command.command_type import CommandType
from ..connection.config import Ser2NetConfig, SerialConfig
from ..connection.connection import (
    Connection,
    EleroConnectionError,
    EleroResponseTimeoutError,
)
from ..connection.ser2net_connection import (
    Ser2NetConnection,
    Ser2NetConnectionError,
)
from ..connection.serial_connection import SerialConnection, SerialConnectionError
from ..const import BRAND, COMMAND_TIMEOUT, PRODUCT
from ..response.response import Response
from ..response.response_status import ResponseStatus

_LOGGER = logging.getLogger(__name__)


class EleroTransmitter:
    """Manage one connection, command queue, and learned-channel state."""

    def __init__(
        self,
        serial_config: SerialConfig | None = None,
        ser2net_config: Ser2NetConfig | None = None,
        timeout: float = COMMAND_TIMEOUT,
    ) -> None:
        if (serial_config is None) == (ser2net_config is None):
            raise ValueError(
                "Exactly one of serial_config or ser2net_config must be provided"
            )
        if timeout <= 0:
            raise ValueError("timeout must be greater than zero")

        self._learned_channels: dict[int, ResponseStatus | None] = {}
        self._serial_number = (
            serial_config.serial_number
            if serial_config is not None
            else ser2net_config.serial_number  # type: ignore[union-attr]
        )
        self._timeout = timeout
        self._connection: Connection = (
            SerialConnection(serial_config)
            if serial_config is not None
            else Ser2NetConnection(ser2net_config)  # type: ignore[arg-type]
        )
        self._command_queue = CommandQueue()
        self._command_queue.start(self._process_command_from_queue)

    async def _process_command_from_queue(self, command: Command) -> CommandResult:
        """Process one queued command."""
        try:
            return await self._process_command(command)
        except EleroResponseTimeoutError as err:
            raise TransmitterResponseTimeoutError(str(err)) from err
        except EleroConnectionError as err:
            raise TransmitterConnectionError(str(err)) from err

    async def async_open_serial(self) -> bool:
        """Open the transport within the configured timeout."""
        try:
            await asyncio.wait_for(
                self._connection.open_connection(), timeout=self._timeout
            )
        except asyncio.CancelledError:
            raise
        except TimeoutError as err:
            await self._connection.close()
            raise TransmitterConnectionError(
                f"Timed out after {self._timeout:g}s opening Elero transmitter "
                f"{self._serial_number}"
            ) from err
        except (
            OSError,
            SerialConnectionError,
            Ser2NetConnectionError,
        ) as err:
            raise TransmitterConnectionError(
                f"Failed to open Elero transmitter {self._serial_number}: {err}"
            ) from err

        if self._connection.is_open():
            await asyncio.sleep(0.1)
        return self._connection.is_open()

    async def async_close(self) -> None:
        """Stop queued work and close the transport."""
        await self._command_queue.close()
        await self._connection.close()

    def get_transmitter_state(self) -> bool:
        """Return whether the transport is open."""
        return self._connection.is_open()

    def get_serial_number(self) -> str:
        """Return the configured transmitter identifier."""
        return self._serial_number

    async def _await_command(self, command: Command) -> CommandResult:
        """Await a command and translate queue shutdown into a connection error."""
        try:
            return await command.get_future()
        except CommandPreemptedError as err:
            raise TransmitterCommandPreemptedError(str(err)) from err
        except CommandQueueClosedError as err:
            raise TransmitterConnectionError("Elero command queue was closed") from err

    async def async_check(self) -> int:
        """Discover learned channels."""
        command = Command(
            CommandType.CHECK,
            priority=Command.FAST_INFO_PRIORITY,
        )
        self._command_queue.add_command(command)
        await self._await_command(command)
        return len(self._learned_channels)

    def _set_learned_channels(self, channels: list[int]) -> None:
        """Replace learned channels while preserving existing statuses."""
        channel_set = set(channels)
        self._learned_channels = {
            channel: self._learned_channels.get(channel)
            for channel in sorted(channel_set)
        }
        _LOGGER.debug(
            "Taught channels on transmitter %s: %s",
            self._serial_number,
            ", ".join(map(str, self._learned_channels)),
        )

    def get_learned_channels(self) -> list[int]:
        """Return a snapshot of learned channel IDs."""
        return list(self._learned_channels)

    async def async_change_request_command(
        self, channel: int, command_type: CommandType
    ) -> CommandResult:
        """Send one movement command."""
        priority = (
            Command.COMMAND_STOP_PRIORITY
            if command_type == CommandType.STOP
            else Command.COMMAND_PRIORITY
        )
        command = Command(command_type, int(channel), priority=priority)
        self._command_queue.add_command(command)
        return await self._await_command(command)

    async def async_info(self, *channel_ids: int) -> CommandResult:
        """Request status for one or more channels."""
        command = Command(
            CommandType.INFO,
            *channel_ids,
            priority=Command.INFO_PRIORITY,
        )
        self._command_queue.add_command(command)
        return await self._await_command(command)

    async def _process_command(self, command: Command) -> CommandResult:
        """Send a packet and update the learned-channel snapshot."""
        if not self._connection.is_open():
            raise TransmitterConnectionError("Elero transmitter is not connected")

        packet = command.get_package()
        started = time.monotonic()
        response = await self._connection.send_packet(packet, self._timeout)
        duration = time.monotonic() - started

        if duration > 0.8 * self._timeout:
            _LOGGER.warning(
                "Slow response for channels %s on transmitter %s: %.1f seconds",
                command.get_channel_ids(),
                self._serial_number,
                duration,
            )

        if command.get_command_type() == CommandType.CHECK:
            self._set_learned_channels(response.get_channel_ids())
        else:
            self._process_response(response)
        return dict(self._learned_channels)

    def _process_response(self, response: Response) -> None:
        """Apply a response status to already learned channels."""
        for channel in response.get_channel_ids():
            if channel in self._learned_channels:
                self._learned_channels[channel] = response.get_status()

    @staticmethod
    async def async_get_serial_devices(hass) -> dict[str, ListPortInfo]:
        """Discover local serial devices without blocking the event loop."""
        return await hass.async_add_executor_job(EleroTransmitter.get_serial_devices)

    @staticmethod
    def get_serial_devices() -> dict[str, ListPortInfo]:
        """Return connected Elero transmitter sticks keyed by device path."""
        return {
            port.device: port
            for port in list_ports.comports(include_links=True)
            if port.manufacturer == BRAND
            and port.product == PRODUCT
            and port.serial_number
        }


class TransmitterCommandPreemptedError(Exception):
    """Raised when STOP supersedes an active command response wait."""


class TransmitterResponseTimeoutError(Exception):
    """Raised when a receiver does not return a radio response in time."""


class TransmitterConnectionError(Exception):
    """Raised when transmitter communication fails."""
