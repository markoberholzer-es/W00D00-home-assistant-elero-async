"""Connection configuration models."""

from dataclasses import dataclass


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
    parity: str = "N"
    stopbits: float = 1.0


@dataclass(frozen=True, slots=True)
class Ser2NetConfig(Config):
    """Raw ser2net TCP endpoint."""

    address: str
