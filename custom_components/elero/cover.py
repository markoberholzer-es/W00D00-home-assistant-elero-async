"""Home Assistant cover entities for Elero channels."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.cover import (
    CoverDeviceClass,
    CoverEntity,
    CoverEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .command.command_type import CommandType
from .command.command_util import CommandUtil
from .const import (
    ATTR_ELERO_STATUS,
    ATTR_REQUEST_POSITION,
    BRAND,
    DOMAIN,
    ELERO_COVER_DEVICE_CLASSES,
    PRODUCT,
    SUPPORTED_FEATURES,
)
from .coordinator import EleroDataUpdateCoordinator

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create one cover entity for every configured channel."""
    coordinator: EleroDataUpdateCoordinator | None = hass.data[DOMAIN].get(
        entry.entry_id
    )
    if coordinator is None:
        _LOGGER.error("No coordinator found for entry %s", entry.entry_id)
        return

    covers: list[EleroCover] = []
    for channel_config in entry.data.get("channels", []):
        device_class = ELERO_COVER_DEVICE_CLASSES.get(
            channel_config.get("device_class"), CoverDeviceClass.SHUTTER
        )
        covers.append(
            EleroCover(
                coordinator,
                serial_number=coordinator.unique_id,
                channel=int(channel_config["channel"]),
                channel_name=channel_config.get("name"),
                device_class=device_class,
                supported_features=channel_config.get(
                    "supported_features", ["up", "down", "stop"]
                ),
            )
        )

    async_add_entities(covers)


class EleroCover(CoordinatorEntity[EleroDataUpdateCoordinator], CoverEntity):
    """One learned Elero transmitter channel."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: EleroDataUpdateCoordinator,
        serial_number: str,
        channel: int,
        channel_name: str | None,
        device_class: CoverDeviceClass,
        supported_features: list[str],
    ) -> None:
        super().__init__(coordinator)
        self._serial_number = serial_number
        self._channel = channel
        self._request_position: int | None = None

        self._attr_unique_id = f"{serial_number.lower()}_{channel}"
        self._attr_name = channel_name or f"Channel {channel}"
        self._attr_device_class = device_class
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, serial_number)},
            manufacturer=BRAND,
            model=PRODUCT,
            name=PRODUCT,
            serial_number=serial_number,
        )

        features = CoverEntityFeature(0)
        for feature_name in supported_features:
            feature = SUPPORTED_FEATURES.get(feature_name)
            if feature is None:
                _LOGGER.warning(
                    "Ignoring unsupported Elero feature %s for channel %s",
                    feature_name,
                    channel,
                )
                continue
            features |= feature
        self._attr_supported_features = features

        self._attr_is_closed: bool | None = None
        self._attr_is_opening = False
        self._attr_is_closing = False
        self._attr_current_cover_position: int | None = None
        self._attr_current_cover_tilt_position: int | None = None

    @property
    def available(self) -> bool:
        """Return whether the coordinator and this radio channel are available."""
        return super().available and self.coordinator.is_channel_available(
            self._channel
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose the requested preset and raw Elero status."""
        cover_data = self._get_cover_data()
        return {
            ATTR_REQUEST_POSITION: self._request_position,
            ATTR_ELERO_STATUS: (
                cover_data.elero_status if cover_data is not None else None
            ),
        }

    async def async_open_cover(self, **kwargs: Any) -> None:
        """Open the cover fully."""
        await self._async_send_command(CommandType.UP)

    async def async_close_cover(self, **kwargs: Any) -> None:
        """Close the cover fully."""
        await self._async_send_command(CommandType.DOWN)

    async def async_stop_cover(self, **kwargs: Any) -> None:
        """Stop cover movement."""
        await self._async_send_command(CommandType.STOP)

    async def async_open_cover_tilt(self, **kwargs: Any) -> None:
        """Move to the Elero intermediate preset."""
        await self._async_send_command(CommandType.INTERMEDIATE)

    async def async_close_cover_tilt(self, **kwargs: Any) -> None:
        """Move to the Elero ventilation preset."""
        await self._async_send_command(CommandType.VENTILATION)

    async def _async_send_command(self, command_type: CommandType) -> None:
        """Send a command and refresh coordinator state."""
        await self.coordinator.async_send_command(self._channel, command_type)
        self._request_position = CommandUtil.get_requested_position(command_type)

        if command_type == CommandType.STOP:
            self.coordinator.unregister_fast_channel(self._channel)
        else:
            self.coordinator.register_fast_channel(self._channel)
        await self.coordinator.async_request_refresh()

    def _data_key(self) -> str:
        return f"{self._serial_number}_{self._channel}"

    def _get_cover_data(self):
        data = self.coordinator.data
        if not isinstance(data, dict):
            return None
        return data.get(self._data_key())

    @callback
    def _handle_coordinator_update(self) -> None:
        """Update entity attributes while preserving unknown positions."""
        cover_data = self._get_cover_data()
        if cover_data is not None:
            if cover_data.closed is not None:
                self._attr_is_closed = cover_data.closed
            self._attr_is_opening = cover_data.is_opening
            self._attr_is_closing = cover_data.is_closing
            if cover_data.cover_position is not None:
                self._attr_current_cover_position = cover_data.cover_position
            if cover_data.tilt_position is not None:
                self._attr_current_cover_tilt_position = cover_data.tilt_position

            if (
                self._request_position is not None
                and self._request_position == cover_data.cover_position
            ):
                self.coordinator.unregister_fast_channel(self._channel)

        super()._handle_coordinator_update()
