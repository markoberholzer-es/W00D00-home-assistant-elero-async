"""Tests for coordinator polling, commands, and reconnect behavior."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest
from homeassistant.helpers.update_coordinator import UpdateFailed

from custom_components.elero.command.command_type import CommandType
from custom_components.elero.const import FAST_INTERVAL, REGULAR_INTERVAL
from custom_components.elero.coordinator import EleroDataUpdateCoordinator
from custom_components.elero.response.response_status import ResponseStatus
from custom_components.elero.transmitter.transmitter import (
    TransmitterCommandPreemptedError,
    TransmitterConnectionError,
    TransmitterResponseTimeoutError,
)


@dataclass
class FakeEntry:
    unique_id: str = "SERIAL"
    entry_id: str = "entry"
    data: dict = field(
        default_factory=lambda: {
            "address": "/dev/ttyUSB0",
            "timeout": 1.0,
            "baud_rate": 38400,
            "byte_size": 8,
            "parity": "N",
            "stop_bits": 1.0,
        }
    )
    options: dict = field(default_factory=dict)


class FakeTransmitter:
    def __init__(
        self,
        statuses: dict[int, ResponseStatus],
        *,
        fail_info: bool = False,
        timeout_channels: set[int] | None = None,
        timeout_commands: set[int] | None = None,
        preempt_channels: set[int] | None = None,
        preempt_commands: set[int] | None = None,
        timeout_once_channels: set[int] | None = None,
    ) -> None:
        self.statuses = statuses
        self.timeout_once_channels = timeout_once_channels or set()
        self.fail_info = fail_info
        self.timeout_channels = timeout_channels or set()
        self.timeout_commands = timeout_commands or set()
        self.preempt_channels = preempt_channels or set()
        self.preempt_commands = preempt_commands or set()
        self.info_calls: list[int] = []
        self.command_calls: list[tuple[int, CommandType]] = []
        self.closed = False
        self.opened = False

    async def async_open_serial(self) -> bool:
        self.opened = True
        return True

    async def async_check(self) -> int:
        return len(self.statuses)

    async def async_close(self) -> None:
        self.closed = True

    def get_serial_number(self) -> str:
        return "SERIAL"

    def get_learned_channels(self) -> list[int]:
        return list(self.statuses)

    async def async_info(self, channel: int):
        self.info_calls.append(channel)
        if self.fail_info:
            raise TransmitterConnectionError("link lost")
        if channel in self.preempt_channels:
            raise TransmitterCommandPreemptedError(f"channel {channel} preempted")
        if channel in self.timeout_channels:
            raise TransmitterResponseTimeoutError(f"channel {channel} timed out")
        if channel in self.timeout_once_channels:
            self.timeout_once_channels.discard(channel)
            raise TransmitterResponseTimeoutError(f"channel {channel} missed once")
        return dict(self.statuses)

    async def async_change_request_command(
        self, channel: int, command_type: CommandType
    ):
        self.command_calls.append((channel, command_type))
        if self.fail_info:
            raise TransmitterConnectionError("link lost")
        if channel in self.preempt_commands:
            raise TransmitterCommandPreemptedError(f"channel {channel} preempted")
        if channel in self.timeout_commands:
            raise TransmitterResponseTimeoutError(f"channel {channel} timed out")
        return dict(self.statuses)


def _coordinator() -> EleroDataUpdateCoordinator:
    return EleroDataUpdateCoordinator(object(), FakeEntry())


async def test_full_poll_updates_all_channels() -> None:
    coordinator = _coordinator()
    transmitter = FakeTransmitter({1: ResponseStatus.TOP, 2: ResponseStatus.BOTTOM})
    coordinator.transmitter = transmitter

    data = await coordinator._async_update_data()

    assert transmitter.info_calls == [1, 2]
    assert data["SERIAL_1"].elero_status == "top"
    assert data["SERIAL_1"].closed is False
    assert data["SERIAL_2"].elero_status == "bottom"
    assert data["SERIAL_2"].closed is True
    assert coordinator.update_interval == REGULAR_INTERVAL


async def test_moving_channel_enables_fast_polling() -> None:
    coordinator = _coordinator()
    transmitter = FakeTransmitter(
        {1: ResponseStatus.MOVING_UP, 2: ResponseStatus.BOTTOM}
    )
    coordinator.transmitter = transmitter

    await coordinator._async_update_data()
    assert coordinator.update_interval == FAST_INTERVAL

    transmitter.info_calls.clear()
    transmitter.statuses[1] = ResponseStatus.TOP
    await coordinator._async_update_data()
    assert transmitter.info_calls == [1]
    assert coordinator.update_interval == REGULAR_INTERVAL


async def test_entity_command_uses_active_transmitter() -> None:
    coordinator = _coordinator()
    transmitter = FakeTransmitter({1: ResponseStatus.TOP})
    coordinator.transmitter = transmitter

    await coordinator.async_send_command(1, CommandType.DOWN)
    assert transmitter.command_calls == [(1, CommandType.DOWN)]


async def test_failed_poll_reconnects_once(monkeypatch) -> None:
    coordinator = _coordinator()
    failed = FakeTransmitter({1: ResponseStatus.TOP}, fail_info=True)
    replacement = FakeTransmitter({1: ResponseStatus.BOTTOM})
    coordinator.transmitter = failed
    monkeypatch.setattr(coordinator, "_create_transmitter", lambda: replacement)

    data = await coordinator._async_update_data()

    assert failed.closed
    assert replacement.opened
    assert coordinator.transmitter is replacement
    assert data["SERIAL_1"].closed is True


async def test_second_poll_failure_becomes_update_failed(monkeypatch) -> None:
    coordinator = _coordinator()
    failed = FakeTransmitter({1: ResponseStatus.TOP}, fail_info=True)
    replacement = FakeTransmitter({1: ResponseStatus.TOP}, fail_info=True)
    coordinator.transmitter = failed
    monkeypatch.setattr(coordinator, "_create_transmitter", lambda: replacement)

    with pytest.raises(UpdateFailed, match="Unable to update"):
        await coordinator._async_update_data()


async def test_empty_channel_list_fails_update(monkeypatch) -> None:
    coordinator = _coordinator()
    coordinator.transmitter = FakeTransmitter({})
    monkeypatch.setattr(coordinator, "_create_transmitter", lambda: FakeTransmitter({}))

    with pytest.raises(UpdateFailed, match="no learned channels"):
        await coordinator._async_update_data()


async def test_missing_parity_uses_backend_compatible_default() -> None:
    entry = FakeEntry()
    entry.data.pop("parity")
    coordinator = EleroDataUpdateCoordinator(object(), entry)

    transmitter = coordinator._create_transmitter()
    serial_config = transmitter._connection._serial_config
    assert serial_config.parity == "N"
    await transmitter.async_close()


async def test_channel_timeout_does_not_reconnect_or_block_other_channels() -> None:
    coordinator = _coordinator()
    transmitter = FakeTransmitter(
        {
            1: ResponseStatus.TOP,
            6: ResponseStatus.BOTTOM,
            7: ResponseStatus.INTERMEDIATE,
        },
        timeout_channels={6},
    )
    coordinator.transmitter = transmitter

    data = await coordinator._async_update_data()

    # Channel 6 is retried once within the poll, then the poll continues.
    assert transmitter.info_calls == [1, 6, 6, 7]
    assert coordinator.transmitter is transmitter
    assert not transmitter.closed
    assert "SERIAL_1" in data
    assert "SERIAL_6" not in data
    assert "SERIAL_7" in data
    assert coordinator.is_channel_available(1)
    # A single missed poll keeps the channel available.
    assert coordinator.is_channel_available(6)
    assert coordinator.is_channel_available(7)


async def test_missed_poll_is_retried_within_the_same_poll() -> None:
    coordinator = _coordinator()
    transmitter = FakeTransmitter(
        {6: ResponseStatus.BOTTOM},
        timeout_once_channels={6},
    )
    coordinator.transmitter = transmitter

    data = await coordinator._async_update_data()

    assert transmitter.info_calls == [6, 6]
    assert data["SERIAL_6"].closed is True
    assert coordinator.is_channel_available(6)


async def test_channel_becomes_unavailable_after_repeated_missed_polls() -> None:
    coordinator = _coordinator()
    transmitter = FakeTransmitter(
        {6: ResponseStatus.BOTTOM},
        timeout_channels={6},
    )
    coordinator.transmitter = transmitter

    await coordinator._async_update_data()
    await coordinator._async_update_data()
    assert coordinator.is_channel_available(6)

    await coordinator._async_update_data()
    assert not coordinator.is_channel_available(6)


async def test_successful_poll_resets_missed_poll_count() -> None:
    coordinator = _coordinator()
    transmitter = FakeTransmitter(
        {6: ResponseStatus.BOTTOM},
        timeout_channels={6},
    )
    coordinator.transmitter = transmitter

    await coordinator._async_update_data()
    await coordinator._async_update_data()
    transmitter.timeout_channels.clear()
    await coordinator._async_update_data()
    transmitter.timeout_channels.add(6)
    await coordinator._async_update_data()
    await coordinator._async_update_data()

    assert coordinator.is_channel_available(6)


async def test_timed_out_channel_recovers_on_later_response() -> None:
    coordinator = _coordinator()
    transmitter = FakeTransmitter(
        {6: ResponseStatus.BOTTOM},
        timeout_channels={6},
    )
    coordinator.transmitter = transmitter

    for _ in range(3):
        await coordinator._async_update_data()
    assert not coordinator.is_channel_available(6)

    transmitter.timeout_channels.clear()
    data = await coordinator._async_update_data()

    assert coordinator.is_channel_available(6)
    assert data["SERIAL_6"].closed is True


async def test_command_response_timeout_does_not_reconnect() -> None:
    coordinator = _coordinator()
    transmitter = FakeTransmitter(
        {6: ResponseStatus.BOTTOM},
        timeout_commands={6},
    )
    coordinator.transmitter = transmitter

    await coordinator.async_send_command(6, CommandType.UP)

    assert transmitter.command_calls == [(6, CommandType.UP)]
    assert coordinator.transmitter is transmitter
    assert not transmitter.closed
    assert not coordinator.is_channel_available(6)


async def test_preempted_info_request_continues_without_marking_unavailable() -> None:
    coordinator = _coordinator()
    transmitter = FakeTransmitter(
        {6: ResponseStatus.MOVING_UP, 7: ResponseStatus.BOTTOM},
        preempt_channels={6},
    )
    coordinator.transmitter = transmitter

    data = await coordinator._async_update_data()

    assert transmitter.info_calls == [6, 7]
    assert "SERIAL_6" not in data
    assert "SERIAL_7" in data
    assert coordinator.is_channel_available(6)
    assert coordinator.transmitter is transmitter


async def test_preempted_movement_command_is_superseded_without_failure() -> None:
    coordinator = _coordinator()
    transmitter = FakeTransmitter(
        {6: ResponseStatus.STOPPED},
        preempt_commands={6},
    )
    coordinator.transmitter = transmitter

    await coordinator.async_send_command(6, CommandType.UP)

    assert transmitter.command_calls == [(6, CommandType.UP)]
    assert coordinator.is_channel_available(6)
    assert coordinator.transmitter is transmitter
