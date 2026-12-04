"""Tests for Elero command packet construction."""

from __future__ import annotations

import pytest

from custom_components.elero.command.command_packet import CommandPacket
from custom_components.elero.command.command_type import CommandType
from custom_components.elero.command.command_util import CommandUtil


def test_channel_bitmap_uses_one_based_channel_numbers() -> None:
    assert CommandUtil.create_channel_bits(1, 8, 9, 15) == bytes.fromhex("4181")


def test_duplicate_channels_do_not_carry_into_another_bit() -> None:
    assert CommandUtil.create_channel_bits(1, 1) == bytes.fromhex("0001")


@pytest.mark.parametrize("channel", [0, -1, 16, 99])
def test_channel_bitmap_rejects_out_of_range_channels(channel: int) -> None:
    with pytest.raises(ValueError, match="supported range"):
        CommandUtil.create_channel_bits(channel)


def test_channel_bitmap_requires_a_channel() -> None:
    with pytest.raises(ValueError, match="At least one channel"):
        CommandUtil.create_channel_bits()


def test_check_packet_does_not_require_a_channel() -> None:
    packet = CommandUtil.create_packet(CommandType.CHECK)
    assert packet.get_bytes() == bytes.fromhex("AA024A0A")
    assert packet.is_easy_check()
    assert packet.get_response_length() == 6


def test_info_packet_contains_channel_bitmap_and_checksum() -> None:
    packet = CommandUtil.create_packet(CommandType.INFO, 1, 15)
    assert packet.get_bytes() == bytes.fromhex("AA044E4001C3")
    assert packet.get_response_length() == 7


@pytest.mark.parametrize(
    ("command_type", "command_byte"),
    [
        (CommandType.DOWN, 0x40),
        (CommandType.INTERMEDIATE, 0x44),
        (CommandType.STOP, 0x10),
        (CommandType.UP, 0x20),
        (CommandType.VENTILATION, 0x24),
    ],
)
def test_movement_packet_contains_expected_command_byte(
    command_type: CommandType, command_byte: int
) -> None:
    packet = CommandUtil.create_packet(command_type, 3)
    payload = packet.get_bytes()
    assert payload[:5] == bytes.fromhex("AA054C0004")
    assert payload[5] == command_byte
    assert sum(payload) % 256 == 0


def test_packet_checksum_balances_frame() -> None:
    packet = CommandPacket([0xAA, 0x02, CommandPacket.EASY_CHECK])
    assert sum(packet.get_bytes()) % 256 == 0
