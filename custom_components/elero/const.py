"""Constants for the Elero integration."""

from datetime import timedelta
from typing import Final

import serialx
from homeassistant.components.cover import CoverDeviceClass, CoverEntityFeature

DOMAIN: Final = "elero"
BRAND: Final = "elero GmbH"
PRODUCT: Final = "Transmitter Stick"

BAUD_RATE: Final = 38400
BYTE_SIZE: Final = 8
PARITY: Final = serialx.Parity.NONE.value
STOP_BITS: Final = serialx.StopBits.ONE.value
COMMAND_TIMEOUT: Final = 5.0

REGULAR_INTERVAL: Final = timedelta(seconds=30)
FAST_INTERVAL: Final = timedelta(seconds=2)

ATTR_REQUEST_POSITION: Final = "request_position"
ATTR_ELERO_STATUS: Final = "elero_status"

POSITION_CLOSED: Final = 0
POSITION_TILT_VENTILATION: Final = 25
POSITION_INTERMEDIATE: Final = 75
POSITION_OPEN: Final = 100

CONF_BAUD_RATE: Final = "baud_rate"
CONF_BYTE_SIZE: Final = "byte_size"
CONF_PARITY: Final = "parity"
CONF_STOP_BITS: Final = "stop_bits"

ELERO_COVER_DEVICE_CLASSES: Final = {
    "blind": CoverDeviceClass.BLIND,
    "shade": CoverDeviceClass.SHADE,
    "shutter": CoverDeviceClass.SHUTTER,
}

SUPPORTED_FEATURES: Final = {
    "up": CoverEntityFeature.OPEN,
    "down": CoverEntityFeature.CLOSE,
    "stop": CoverEntityFeature.STOP,
    "open_tilt": CoverEntityFeature.OPEN_TILT,
    "close_tilt": CoverEntityFeature.CLOSE_TILT,
}
