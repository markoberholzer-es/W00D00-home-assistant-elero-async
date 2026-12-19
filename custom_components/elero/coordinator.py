"""Home Assistant data coordinator for Elero transmitters."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from typing import TypeVar

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS, CONF_TIMEOUT
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .command.command_type import CommandType
from .connection.config import Ser2NetConfig, SerialConfig
from .connection.ser2net_connection import Ser2NetConnection
from .const import (
    BAUD_RATE,
    BYTE_SIZE,
    COMMAND_TIMEOUT,
    CONF_BAUD_RATE,
    CONF_BYTE_SIZE,
    CONF_PARITY,
    CONF_STOP_BITS,
    FAST_INTERVAL,
    PARITY,
    REGULAR_INTERVAL,
    STOP_BITS,
)
from .cover_state import CoverStateData
from .response.response_status import ResponseStatus
from .transmitter.transmitter import (
    EleroTransmitter,
    TransmitterCommandPreemptedError,
    TransmitterConnectionError,
    TransmitterResponseTimeoutError,
)

_LOGGER = logging.getLogger(__name__)
_ResultT = TypeVar("_ResultT")
_MOVING_STATUSES = {
    ResponseStatus.START_MOVE_UP,
    ResponseStatus.START_MOVE_DOWN,
    ResponseStatus.MOVING_UP,
    ResponseStatus.MOVING_DOWN,
}
# Radio status queries occasionally miss; retry once within the same poll.
_INFO_ATTEMPTS = 2
# Only report a channel unavailable after this many missed polls in a row.
_MISSED_POLLS_BEFORE_UNAVAILABLE = 3


class EleroDataUpdateCoordinator(DataUpdateCoordinator[dict[str, CoverStateData]]):
    """Own the transmitter lifecycle and expose channel state to entities."""

    def __init__(self, hass: HomeAssistant, config_entry: ConfigEntry) -> None:
        self.config_entry = config_entry
        self.unique_id = config_entry.unique_id or config_entry.entry_id
        self.transmitter: EleroTransmitter | None = None
        self._lifecycle_lock = asyncio.Lock()
        self._fast_channels: set[int] = set()
        self._unavailable_channels: set[int] = set()
        self._missed_polls: dict[int, int] = {}
        self._data_cache: dict[str, CoverStateData] = {}
        self._last_full_update: float | None = None

        super().__init__(
            hass,
            _LOGGER,
            name="Elero",
            update_method=self._async_update_data,
            update_interval=REGULAR_INTERVAL,
            config_entry=config_entry,
        )

    def _option(self, key: str, default):
        """Return an option, falling back to config-entry data and a default."""
        return self.config_entry.options.get(
            key, self.config_entry.data.get(key, default)
        )

    def _create_transmitter(self) -> EleroTransmitter:
        """Build a transmitter from the current config-entry values."""
        address = str(self._option(CONF_ADDRESS, "")).strip()
        timeout = float(self._option(CONF_TIMEOUT, COMMAND_TIMEOUT))

        if Ser2NetConnection.is_valid_url(address):
            return EleroTransmitter(
                ser2net_config=Ser2NetConfig(
                    address=address,
                    serial_number=self.unique_id,
                ),
                timeout=timeout,
            )

        if "://" in address:
            raise TransmitterConnectionError(
                "Only raw tcp:// Ser2Net URLs are supported"
            )

        return EleroTransmitter(
            serial_config=SerialConfig(
                device=address,
                baudrate=int(self._option(CONF_BAUD_RATE, BAUD_RATE)),
                bytesize=int(self._option(CONF_BYTE_SIZE, BYTE_SIZE)),
                parity=str(self._option(CONF_PARITY, PARITY)),
                stopbits=float(self._option(CONF_STOP_BITS, STOP_BITS)),
                serial_number=self.unique_id,
            ),
            timeout=timeout,
        )

    async def connect(self) -> None:
        """Connect and discover channels."""
        async with self._lifecycle_lock:
            await self._replace_transmitter()

    async def _replace_transmitter(self) -> None:
        """Replace the active transmitter, closing all partial resources."""
        previous = self.transmitter
        self.transmitter = None
        if previous is not None:
            await previous.async_close()

        transmitter = self._create_transmitter()
        try:
            if not await transmitter.async_open_serial():
                raise TransmitterConnectionError("Elero connection did not open")
            if await transmitter.async_check() == 0:
                raise TransmitterConnectionError(
                    "The Elero transmitter has no learned channels"
                )
        except asyncio.CancelledError:
            await transmitter.async_close()
            raise
        except Exception as err:
            await transmitter.async_close()
            if isinstance(err, TransmitterConnectionError):
                raise
            raise TransmitterConnectionError(
                "Failed to initialize the Elero transmitter"
            ) from err

        self.transmitter = transmitter

    async def disconnect(self) -> None:
        """Stop active operations and close the transmitter."""
        async with self._lifecycle_lock:
            transmitter = self.transmitter
            self.transmitter = None
            if transmitter is not None:
                await transmitter.async_close()

    def _require_transmitter(self) -> EleroTransmitter:
        transmitter = self.transmitter
        if transmitter is None:
            raise TransmitterConnectionError("Elero transmitter is not connected")
        return transmitter

    def is_channel_available(self, channel: int) -> bool:
        """Return whether the channel responded to its latest request."""
        return channel not in self._unavailable_channels

    def _mark_channel_unavailable(self, channel: int, reason: object) -> None:
        """Mark one radio channel unavailable without failing the transport."""
        if channel not in self._unavailable_channels:
            _LOGGER.warning(
                "Elero channel %s did not respond; keeping the serial connection "
                "open and continuing with other channels: %s",
                channel,
                reason,
            )
        self._unavailable_channels.add(channel)
        self._fast_channels.discard(channel)

    def _record_missed_poll(self, channel: int, reason: object) -> None:
        """Count a missed status poll; mark unavailable only when misses repeat."""
        missed = self._missed_polls.get(channel, 0) + 1
        self._missed_polls[channel] = missed
        if missed >= _MISSED_POLLS_BEFORE_UNAVAILABLE:
            self._mark_channel_unavailable(channel, reason)
            return
        _LOGGER.debug(
            "Elero channel %s missed status poll %s of %s; keeping last state: %s",
            channel,
            missed,
            _MISSED_POLLS_BEFORE_UNAVAILABLE,
            reason,
        )

    def _mark_channel_available(self, channel: int) -> None:
        """Mark a previously unavailable channel as recovered."""
        self._missed_polls.pop(channel, None)
        if channel in self._unavailable_channels:
            _LOGGER.info("Elero channel %s communication recovered", channel)
            self._unavailable_channels.discard(channel)

    async def _run_with_reconnect(
        self,
        operation: Callable[[EleroTransmitter], Awaitable[_ResultT]],
    ) -> _ResultT:
        """Run an operation and retry once with a fresh connection."""
        async with self._lifecycle_lock:
            transmitter = self._require_transmitter()
        try:
            return await operation(transmitter)
        except TransmitterConnectionError:
            async with self._lifecycle_lock:
                if self.transmitter is transmitter:
                    _LOGGER.warning("Elero communication failed; reconnecting once")
                    await self._replace_transmitter()
            return await operation(self._require_transmitter())

    async def async_send_command(self, channel: int, command_type: CommandType) -> None:
        """Send a user command and publish its acknowledged state immediately."""
        try:
            result = await self._run_with_reconnect(
                lambda transmitter: transmitter.async_change_request_command(
                    channel, command_type
                )
            )
        except TransmitterCommandPreemptedError:
            return
        except TransmitterResponseTimeoutError as err:
            self._mark_channel_unavailable(channel, err)
            self.async_set_updated_data(dict(self._data_cache))
            return

        self._mark_channel_available(channel)
        if command_type == CommandType.STOP:
            self.unregister_fast_channel(channel)
        else:
            self.register_fast_channel(channel)

        status = result.get(channel)
        if status is not None:
            self._data_cache[f"{self.unique_id}_{channel}"] = CoverStateData.get_for(
                status
            )
        self.async_set_updated_data(dict(self._data_cache))

    async def _async_update_data(self) -> dict[str, CoverStateData]:
        """Fetch current channel data, reconnecting once on transport failure."""
        try:
            return await self._run_with_reconnect(self._fetch_data)
        except asyncio.CancelledError:
            raise
        except (TransmitterConnectionError, OSError, TimeoutError) as err:
            raise UpdateFailed(f"Unable to update Elero state: {err}") from err

    async def _fetch_data(
        self, transmitter: EleroTransmitter
    ) -> dict[str, CoverStateData]:
        """Fetch channels sequentially.

        The transmitter stick handles only one request at a time.
        """
        serial_number = transmitter.get_serial_number()
        learned_channels = transmitter.get_learned_channels()
        self._unavailable_channels.intersection_update(learned_channels)
        for stale in set(self._missed_polls) - set(learned_channels):
            del self._missed_polls[stale]
        now = time.monotonic()
        fetch_all = (
            self._last_full_update is None
            or now - self._last_full_update >= REGULAR_INTERVAL.total_seconds()
            or not self._fast_channels
        )
        channels = (
            learned_channels
            if fetch_all
            else [
                channel
                for channel in learned_channels
                if channel in self._fast_channels
            ]
        )
        if not channels:
            raise TransmitterConnectionError("No learned Elero channels available")

        for channel in channels:
            try:
                result = await self._async_info_with_retry(transmitter, channel)
            except TransmitterCommandPreemptedError:
                continue
            except TransmitterResponseTimeoutError as err:
                self._record_missed_poll(channel, err)
                continue

            status = result.get(channel)
            if status is None:
                self._record_missed_poll(
                    channel, f"no valid status returned for channel {channel}"
                )
                continue

            self._mark_channel_available(channel)
            self._data_cache[f"{serial_number}_{channel}"] = CoverStateData.get_for(
                status
            )
            if status in _MOVING_STATUSES:
                self._fast_channels.add(channel)
            else:
                self._fast_channels.discard(channel)

        self._update_interval_for_fast_channels()

        if fetch_all:
            self._last_full_update = now
        return dict(self._data_cache)

    @staticmethod
    async def _async_info_with_retry(transmitter: EleroTransmitter, channel: int):
        """Query one channel, retrying a missed radio response."""
        for attempt in range(1, _INFO_ATTEMPTS):
            try:
                return await transmitter.async_info(channel)
            except TransmitterResponseTimeoutError as err:
                _LOGGER.debug(
                    "Elero channel %s missed status attempt %s; retrying: %s",
                    channel,
                    attempt,
                    err,
                )
        return await transmitter.async_info(channel)

    def register_fast_channel(self, channel: int) -> None:
        """Poll a channel rapidly while it is expected to move."""
        self._fast_channels.add(channel)
        self._update_interval_for_fast_channels()

    def unregister_fast_channel(self, channel: int) -> None:
        """Stop rapid polling for a channel."""
        self._fast_channels.discard(channel)
        self._update_interval_for_fast_channels()

    def _update_interval_for_fast_channels(self) -> None:
        interval = FAST_INTERVAL if self._fast_channels else REGULAR_INTERVAL
        if self.update_interval != interval:
            self.update_interval = interval
            _LOGGER.debug("Elero update interval changed to %s", interval)
