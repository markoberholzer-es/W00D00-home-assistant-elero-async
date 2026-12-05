"""Minimal test environment for Home Assistant-independent Elero modules."""

from __future__ import annotations

import sys
from enum import IntFlag, StrEnum
from pathlib import Path
from types import ModuleType

_ROOT = Path(__file__).resolve().parents[1]


def _register_package(name: str, path: Path | None = None) -> ModuleType:
    module = ModuleType(name)
    if path is not None:
        module.__path__ = [str(path)]
    sys.modules[name] = module
    return module


# Loading a submodule normally executes custom_components/elero/__init__.py,
# which requires a complete Home Assistant runtime. These unit tests target the
# transport/protocol layer, so register the source tree as a package directly.
_register_package("custom_components", _ROOT / "custom_components")
_register_package("custom_components.elero", _ROOT / "custom_components" / "elero")

homeassistant = _register_package("homeassistant")
components = _register_package("homeassistant.components")
cover = _register_package("homeassistant.components.cover")
homeassistant.components = components
components.cover = cover


class CoverDeviceClass(StrEnum):
    """Subset required by the integration constants."""

    BLIND = "blind"
    SHADE = "shade"
    SHUTTER = "shutter"


class CoverEntityFeature(IntFlag):
    """Stable feature bits sufficient for unit testing combinations."""

    OPEN = 1
    CLOSE = 2
    SET_POSITION = 4
    STOP = 8
    OPEN_TILT = 16
    CLOSE_TILT = 32
    STOP_TILT = 64
    SET_TILT_POSITION = 128


cover.CoverDeviceClass = CoverDeviceClass
cover.CoverEntityFeature = CoverEntityFeature

config_entries = _register_package("homeassistant.config_entries")
ha_const = _register_package("homeassistant.const")
core = _register_package("homeassistant.core")
helpers = _register_package("homeassistant.helpers")
update_coordinator = _register_package("homeassistant.helpers.update_coordinator")
homeassistant.config_entries = config_entries
homeassistant.const = ha_const
homeassistant.core = core
homeassistant.helpers = helpers
helpers.update_coordinator = update_coordinator


class ConfigEntry:
    """Typing placeholder for coordinator imports."""


class HomeAssistant:
    """Typing placeholder for coordinator imports."""


class UpdateFailed(Exception):
    """Match the Home Assistant coordinator exception contract."""


class DataUpdateCoordinator:
    """Small coordinator base used by isolated unit tests."""

    @classmethod
    def __class_getitem__(cls, _item):
        return cls

    def __init__(
        self,
        hass,
        _logger,
        *,
        name,
        update_method,
        update_interval,
        config_entry=None,
    ) -> None:
        self.hass = hass
        self.name = name
        self.update_method = update_method
        self.update_interval = update_interval
        self.config_entry = config_entry
        self.data = None

    def async_set_updated_data(self, data) -> None:
        """Store externally supplied coordinator data."""
        self.data = data


config_entries.ConfigEntry = ConfigEntry
core.HomeAssistant = HomeAssistant
ha_const.CONF_ADDRESS = "address"
ha_const.CONF_TIMEOUT = "timeout"
update_coordinator.DataUpdateCoordinator = DataUpdateCoordinator
update_coordinator.UpdateFailed = UpdateFailed
