"""Elero command packet construction utilities."""

from struct import pack

from ..const import (
    POSITION_CLOSED,
    POSITION_INTERMEDIATE,
    POSITION_OPEN,
    POSITION_TILT_VENTILATION,
)
from .command_packet import CommandPacket
from .command_type import CommandType

_MIN_CHANNEL = 1
_MAX_CHANNEL = 15


class CommandUtil:
    """Translate high-level commands into Elero Easy protocol packets."""

    @staticmethod
    def create_channel_bits(*channel_ids: int) -> bytes:
        """Return the validated 15-channel bitmap."""
        if not channel_ids:
            raise ValueError("At least one channel is required")

        channels = 0
        for channel_id in channel_ids:
            if not _MIN_CHANNEL <= channel_id <= _MAX_CHANNEL:
                raise ValueError(
                    f"Channel {channel_id} is outside the supported range 1..15"
                )
            channels |= 1 << (channel_id - 1)
        return pack(">H", channels)

    @staticmethod
    def create_packet(command_type: CommandType, *channel_ids: int) -> CommandPacket:
        """Construct a protocol packet."""
        if command_type == CommandType.CHECK:
            return CommandPacket([0xAA, 0x02, CommandPacket.EASY_CHECK])

        channel_bits = CommandUtil.create_channel_bits(*channel_ids)
        if command_type == CommandType.INFO:
            return CommandPacket([0xAA, 0x04, CommandPacket.EASY_INFO, *channel_bits])

        return CommandPacket(
            [
                0xAA,
                0x05,
                CommandPacket.EASY_SEND,
                *channel_bits,
                CommandUtil.get_command_byte(command_type),
            ]
        )

    @staticmethod
    def get_command_byte(command_type: CommandType) -> int:
        """Return the Easy protocol byte for a movement command."""
        command_bytes = {
            CommandType.DOWN: 0x40,
            CommandType.INTERMEDIATE: 0x44,
            CommandType.STOP: 0x10,
            CommandType.UP: 0x20,
            CommandType.VENTILATION: 0x24,
        }
        try:
            return command_bytes[command_type]
        except KeyError as err:
            raise ValueError(f"Unhandled command type {command_type}") from err

    @staticmethod
    def get_requested_position(command_type: CommandType) -> int | None:
        """Return the known target position for a movement command."""
        return {
            CommandType.UP: POSITION_OPEN,
            CommandType.INTERMEDIATE: POSITION_INTERMEDIATE,
            CommandType.VENTILATION: POSITION_TILT_VENTILATION,
            CommandType.DOWN: POSITION_CLOSED,
        }.get(command_type)
