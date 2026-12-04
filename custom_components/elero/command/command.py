"""Queued Elero command model."""

from __future__ import annotations

import asyncio
from itertools import count

from ..response.response_status import ResponseStatus
from .command_packet import CommandPacket
from .command_type import CommandType
from .command_util import CommandUtil

_SEQUENCE = count()
CommandResult = dict[int, ResponseStatus | None]


class Command:
    """A command, its priority, packet, and completion future."""

    COMMAND_STOP_PRIORITY = 30
    COMMAND_PRIORITY = 20
    FAST_INFO_PRIORITY = 10
    INFO_PRIORITY = 0

    def __init__(
        self, command_type: CommandType, *channel_ids: int, priority: int
    ) -> None:
        self._channel_ids = channel_ids
        self._command_type = command_type
        self._priority = priority
        self._sequence = next(_SEQUENCE)
        self._packet = CommandUtil.create_packet(command_type, *channel_ids)
        self._future: asyncio.Future[CommandResult] = (
            asyncio.get_running_loop().create_future()
        )

    def __str__(self) -> str:
        return (
            f"Command {self._command_type.name} on channels {self._channel_ids} "
            f"with priority {self._priority}"
        )

    def get_priority(self) -> int:
        """Return the scheduling priority."""
        return self._priority

    def get_channel_ids(self) -> tuple[int, ...]:
        """Return target channel IDs."""
        return self._channel_ids

    def get_command_type(self) -> CommandType:
        """Return the command type."""
        return self._command_type

    def get_package(self) -> CommandPacket:
        """Return the encoded packet."""
        return self._packet

    def get_future(self) -> asyncio.Future[CommandResult]:
        """Return the command completion future."""
        return self._future

    def __lt__(self, other: Command) -> bool:
        """Order higher priorities first and equal priorities FIFO."""
        if self._priority != other._priority:
            return self._priority > other._priority
        return self._sequence < other._sequence
