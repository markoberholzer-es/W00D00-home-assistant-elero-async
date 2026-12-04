"""Connection configuration models."""

from dataclasses import dataclass

import serialx


@dataclass(frozen=True, slots=True)
class Config:
    """Common connection configuration."""

    serial_number: str


@dataclass(frozen=True, slots=True)
class SerialConfig(Config):
    """Local serial connection parameters."""

    device: str
    baudrate: int = 38400
    bytesize: int = 8
    parity: serialx.Parity | str = serialx.Parity.NONE
    stopbits: serialx.StopBits | float = serialx.StopBits.ONE


@dataclass(frozen=True, slots=True)
class Ser2NetConfig(Config):
    """Raw ser2net TCP endpoint."""

    address: str
