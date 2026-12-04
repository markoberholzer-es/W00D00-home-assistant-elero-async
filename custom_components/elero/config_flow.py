"""Configuration and options flows for the Elero integration."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_ADDRESS, CONF_NAME, CONF_TIMEOUT
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.helpers.selector import NumberSelectorMode, SelectSelectorMode
from homeassistant.helpers.service_info.usb import UsbServiceInfo
from homeassistant.helpers.translation import async_get_translations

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
    DOMAIN,
    ELERO_COVER_DEVICE_CLASSES,
    PARITY,
    STOP_BITS,
    SUPPORTED_FEATURES,
)
from .transmitter.transmitter import EleroTransmitter, TransmitterConnectionError

_LOGGER = logging.getLogger(__name__)
_ADDRESS_VALIDATOR = vol.All(str, str.strip, vol.Length(min=1))
_BYTE_SIZE_OPTIONS = ["5", "6", "7", "8"]
_PARITY_OPTIONS = ["N", "E", "O", "M", "S"]
_STOP_BITS_OPTIONS = ["1", "1.5", "2"]


def _number_selector(
    minimum: float, maximum: float, step: float
) -> selector.NumberSelector:
    """Return a compact numeric input."""
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=minimum,
            max=maximum,
            step=step,
            mode=NumberSelectorMode.BOX,
        )
    )


def _dropdown(options: list[str]) -> selector.SelectSelector:
    """Return a compact single-value dropdown."""
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=options,
            mode=SelectSelectorMode.DROPDOWN,
        )
    )


def _format_number_option(value: Any) -> str:
    """Format existing numeric config values for string selector options."""
    number = float(value)
    return str(int(number)) if number.is_integer() else str(number)


def build_data_schema(addresses: list[str], default_address: str) -> vol.Schema:
    """Build the setup form with discovered addresses and manual entry support."""
    return vol.Schema(
        {
            vol.Required(CONF_NAME, default="Elero Transmitter"): str,
            vol.Required(CONF_ADDRESS, default=default_address): vol.All(
                selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[
                            {"label": address, "value": address}
                            for address in addresses
                        ],
                        custom_value=True,
                        sort=True,
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
                _ADDRESS_VALIDATOR,
            ),
            vol.Required(CONF_TIMEOUT, default=COMMAND_TIMEOUT): _number_selector(
                0.1, 60.0, 0.1
            ),
            vol.Optional(CONF_BAUD_RATE, default=BAUD_RATE): _number_selector(
                1200, 921600, 1
            ),
            vol.Optional(CONF_BYTE_SIZE, default=str(BYTE_SIZE)): _dropdown(
                _BYTE_SIZE_OPTIONS
            ),
            vol.Optional(CONF_PARITY, default=PARITY): _dropdown(_PARITY_OPTIONS),
            vol.Optional(
                CONF_STOP_BITS,
                default=_format_number_option(STOP_BITS),
            ): _dropdown(_STOP_BITS_OPTIONS),
        },
        extra=vol.PREVENT_EXTRA,
    )


def build_options_schema(
    options: Mapping[str, Any], data: Mapping[str, Any]
) -> vol.Schema:
    """Build the compact communication options form."""
    baud_rate = options.get(CONF_BAUD_RATE, data.get(CONF_BAUD_RATE, BAUD_RATE))
    byte_size = options.get(CONF_BYTE_SIZE, data.get(CONF_BYTE_SIZE, BYTE_SIZE))
    parity = options.get(CONF_PARITY, data.get(CONF_PARITY, PARITY))
    stop_bits = options.get(CONF_STOP_BITS, data.get(CONF_STOP_BITS, STOP_BITS))
    timeout = options.get(CONF_TIMEOUT, data.get(CONF_TIMEOUT, COMMAND_TIMEOUT))

    return vol.Schema(
        {
            vol.Optional(
                CONF_BAUD_RATE,
                default=float(baud_rate),
            ): _number_selector(1200, 921600, 1),
            vol.Optional(
                CONF_BYTE_SIZE,
                default=_format_number_option(byte_size),
            ): _dropdown(_BYTE_SIZE_OPTIONS),
            vol.Optional(
                CONF_PARITY,
                default=str(parity),
            ): _dropdown(_PARITY_OPTIONS),
            vol.Optional(
                CONF_STOP_BITS,
                default=_format_number_option(stop_bits),
            ): _dropdown(_STOP_BITS_OPTIONS),
            vol.Optional(
                CONF_TIMEOUT,
                default=float(timeout),
            ): _number_selector(0.1, 60.0, 0.1),
        },
        extra=vol.PREVENT_EXTRA,
    )


def _normalize_address(address: str) -> str:
    """Normalize TCP endpoints while leaving serial device paths untouched."""
    value = address.strip()
    if Ser2NetConnection.is_valid_url(value):
        return Ser2NetConnection.canonical_address(value)
    return value


def _build_transmitter(
    user_input: dict[str, Any], serial_number: str = "unknown"
) -> EleroTransmitter:
    """Build a transmitter using every value submitted by the user."""
    address = str(user_input[CONF_ADDRESS]).strip()
    timeout = float(user_input.get(CONF_TIMEOUT, COMMAND_TIMEOUT))
    if Ser2NetConnection.is_valid_url(address):
        return EleroTransmitter(
            ser2net_config=Ser2NetConfig(
                address=address,
                serial_number=serial_number,
            ),
            timeout=timeout,
        )
    if "://" in address:
        raise ValueError("Only raw tcp:// Ser2Net URLs are supported")
    return EleroTransmitter(
        serial_config=SerialConfig(
            device=address,
            baudrate=int(user_input.get(CONF_BAUD_RATE, BAUD_RATE)),
            bytesize=int(user_input.get(CONF_BYTE_SIZE, BYTE_SIZE)),
            parity=str(user_input.get(CONF_PARITY, PARITY)),
            stopbits=float(user_input.get(CONF_STOP_BITS, STOP_BITS)),
            serial_number=serial_number,
        ),
        timeout=timeout,
    )


async def get_channels(user_input: dict[str, Any]) -> list[int]:
    """Connect, verify the Elero protocol, and return learned channels."""
    transmitter = _build_transmitter(user_input)
    try:
        if not await transmitter.async_open_serial():
            raise TransmitterConnectionError("Connection did not open")
        await transmitter.async_check()
        return transmitter.get_learned_channels()
    finally:
        await transmitter.async_close()


async def _discover_channels(
    user_input: dict[str, Any],
) -> tuple[list[int] | None, dict[str, str] | None]:
    """Return discovered channels or a translated form error."""
    try:
        channels = await get_channels(user_input)
    except asyncio.CancelledError:
        raise
    except (OSError, TimeoutError, TransmitterConnectionError, ValueError) as err:
        _LOGGER.debug("Elero discovery failed: %s", err)
        return None, {"base": "connection_error"}
    if not channels:
        return None, {"base": "no_channels"}
    return channels, None


class EleroConfigFlow(ConfigFlow, domain=DOMAIN):
    """Configure a transmitter and each of its learned channels."""

    VERSION = 1

    def __init__(self) -> None:
        self._discovered_channels: list[int] = []
        self._channels_config: list[dict[str, Any]] = []
        self._channel_idx = 0
        self._base_config: dict[str, Any] = {}

    async def async_step_channels(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Collect configuration for one learned channel at a time."""
        if not self._discovered_channels:
            return self.async_abort(reason="no_channels")
        if self._channel_idx >= len(self._discovered_channels):
            return self.async_abort(reason="unknown")

        channel = self._discovered_channels[self._channel_idx]
        if user_input is not None:
            channel_config = dict(user_input)
            channel_config["channel"] = channel
            self._channels_config.append(channel_config)
            self._channel_idx += 1
            if self._channel_idx >= len(self._discovered_channels):
                entry_data = dict(self._base_config)
                entry_data["channels"] = self._channels_config
                return self.async_create_entry(
                    title=entry_data[CONF_NAME],
                    data=entry_data,
                )

        return await self._show_channel_form(self._channel_idx)

    async def _show_channel_form(self, index: int) -> ConfigFlowResult:
        """Show configuration for one channel."""
        channel = self._discovered_channels[index]
        translations = await async_get_translations(
            hass=self.hass,
            language=self.hass.config.language,
            category="common",
            integrations=[DOMAIN],
        )
        default_name = translations.get(
            f"component.{DOMAIN}.common.default_channel_name", "Channel"
        )
        return self.async_show_form(
            step_id="channels",
            data_schema=vol.Schema(
                {
                    vol.Required("name", default=f"{default_name} {channel}"): str,
                    vol.Required("device_class"): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=list(ELERO_COVER_DEVICE_CLASSES),
                            sort=True,
                            translation_key="device_class",
                        )
                    ),
                    vol.Required(
                        "supported_features",
                        default=["up", "down", "stop"],
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=list(SUPPORTED_FEATURES),
                            multiple=True,
                            translation_key="supported_features",
                        )
                    ),
                }
            ),
            description_placeholders={"channel": str(channel)},
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle manual setup."""
        serial_devices = await EleroTransmitter.async_get_serial_devices(self.hass)
        configured_addresses = {
            _normalize_address(str(entry.data.get(CONF_ADDRESS, "")))
            for entry in self._async_current_entries()
        }
        available_addresses = [
            address
            for address in serial_devices
            if _normalize_address(address) not in configured_addresses
        ]
        default_address = available_addresses[0] if available_addresses else ""
        data_schema = build_data_schema(available_addresses, default_address)

        if user_input is None:
            return self.async_show_form(step_id="user", data_schema=data_schema)

        address = _normalize_address(user_input[CONF_ADDRESS])
        if address in configured_addresses:
            return self.async_show_form(
                step_id="user",
                data_schema=build_data_schema(available_addresses, address),
                errors={CONF_ADDRESS: "address_exists"},
            )

        serial_device = serial_devices.get(user_input[CONF_ADDRESS])
        unique_id = serial_device.serial_number if serial_device else address

        normalized_input = dict(user_input)
        normalized_input[CONF_ADDRESS] = address
        channels, errors = await _discover_channels(normalized_input)
        if errors is not None:
            return self.async_show_form(
                step_id="user",
                data_schema=build_data_schema(available_addresses, address),
                errors=errors,
            )

        await self.async_set_unique_id(unique_id)
        self._abort_if_unique_id_configured()
        self._prepare_channels(normalized_input, channels or [])
        return await self.async_step_channels()

    async def async_step_usb(self, discovery_info: UsbServiceInfo) -> ConfigFlowResult:
        """Prepare a discovered USB transmitter for confirmation."""
        unique_id = discovery_info.serial_number or discovery_info.device
        self.context["title_placeholders"] = {
            "model": "Transmitter Stick",
            "serial": unique_id,
        }
        await self.async_set_unique_id(unique_id, raise_on_progress=False)
        self._abort_if_unique_id_configured(
            updates={CONF_ADDRESS: discovery_info.device}
        )
        self._base_config = {
            CONF_NAME: "Elero Transmitter",
            CONF_ADDRESS: discovery_info.device,
            CONF_TIMEOUT: COMMAND_TIMEOUT,
            CONF_BAUD_RATE: BAUD_RATE,
            CONF_BYTE_SIZE: BYTE_SIZE,
            CONF_PARITY: PARITY,
            CONF_STOP_BITS: STOP_BITS,
        }
        return await self.async_step_usb_confirm()

    async def async_step_usb_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm USB settings and discover learned channels."""
        serial_devices = await EleroTransmitter.async_get_serial_devices(self.hass)
        configured_addresses = {
            _normalize_address(str(entry.data.get(CONF_ADDRESS, "")))
            for entry in self._async_current_entries()
        }
        available_addresses = [
            address
            for address in serial_devices
            if _normalize_address(address) not in configured_addresses
        ]
        default_address = self._base_config[CONF_ADDRESS]
        data_schema = build_data_schema(available_addresses, default_address)

        if user_input is None:
            return self.async_show_form(
                step_id="usb_confirm",
                data_schema=data_schema,
                description_placeholders={"serial": default_address},
            )

        normalized_input = dict(user_input)
        normalized_input[CONF_ADDRESS] = _normalize_address(user_input[CONF_ADDRESS])
        channels, errors = await _discover_channels(normalized_input)
        if errors is not None:
            return self.async_show_form(
                step_id="usb_confirm",
                data_schema=build_data_schema(
                    available_addresses, normalized_input[CONF_ADDRESS]
                ),
                errors=errors,
                description_placeholders={"serial": normalized_input[CONF_ADDRESS]},
            )

        self._prepare_channels(normalized_input, channels or [])
        return await self.async_step_channels()

    def _prepare_channels(
        self, base_config: dict[str, Any], channels: list[int]
    ) -> None:
        self._base_config = base_config
        self._discovered_channels = channels
        self._channels_config = []
        self._channel_idx = 0

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow."""
        return EleroOptionsFlowHandler()


class EleroOptionsFlowHandler(OptionsFlow):
    """Edit connection parameters and trigger an atomic entry reload."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        options = self.config_entry.options
        data = self.config_entry.data
        return self.async_show_form(
            step_id="init",
            data_schema=build_options_schema(options, data),
        )
