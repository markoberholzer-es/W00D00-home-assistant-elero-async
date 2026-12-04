"""Support for Elero electrical drives."""

from __future__ import annotations

import asyncio
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS, EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import Event, HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.update_coordinator import UpdateFailed

from .const import DOMAIN
from .coordinator import EleroDataUpdateCoordinator
from .transmitter.transmitter import TransmitterConnectionError

_LOGGER = logging.getLogger(__name__)
_PLATFORMS = (Platform.COVER,)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up an Elero config entry."""
    _LOGGER.debug(
        "Setting up Elero entry %s at %s",
        entry.entry_id,
        entry.data.get(CONF_ADDRESS),
    )
    coordinator = EleroDataUpdateCoordinator(hass, entry)

    try:
        await coordinator.connect()
        await coordinator.async_config_entry_first_refresh()
    except asyncio.CancelledError:
        await asyncio.shield(coordinator.disconnect())
        raise
    except ConfigEntryNotReady:
        await coordinator.disconnect()
        raise
    except (TransmitterConnectionError, UpdateFailed) as err:
        await coordinator.disconnect()
        raise ConfigEntryNotReady(
            f"Unable to connect to Elero transmitter: {err}"
        ) from err

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    try:
        await hass.config_entries.async_forward_entry_setups(entry, _PLATFORMS)
    except asyncio.CancelledError:
        hass.data[DOMAIN].pop(entry.entry_id, None)
        await asyncio.shield(coordinator.disconnect())
        raise
    except Exception:
        hass.data[DOMAIN].pop(entry.entry_id, None)
        await coordinator.disconnect()
        raise

    entry.async_on_unload(entry.add_update_listener(async_update_options))

    async def _close_on_stop(_event: Event) -> None:
        await coordinator.disconnect()

    entry.async_on_unload(
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _close_on_stop)
    )
    return True


async def async_update_options(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload the entry so entities and transport change atomically."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload platforms and release all transmitter resources."""
    if not await hass.config_entries.async_unload_platforms(entry, _PLATFORMS):
        return False

    domain_data = hass.data.get(DOMAIN, {})
    coordinator = domain_data.pop(entry.entry_id, None)
    if coordinator is not None:
        await coordinator.disconnect()
    if not domain_data:
        hass.data.pop(DOMAIN, None)
    return True
