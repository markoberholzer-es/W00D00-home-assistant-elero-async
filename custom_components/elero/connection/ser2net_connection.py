"""Raw TCP transport for a ser2net endpoint."""

from __future__ import annotations

import asyncio
import logging
import socket
from urllib.parse import urlparse

from .config import Ser2NetConfig
from .connection import Connection

_LOGGER = logging.getLogger(__name__)
_SUPPORTED_SCHEME = "tcp"


class Ser2NetConnection(Connection):
    """Connection to a raw ser2net TCP listener.

    Both ``tcp://host:port`` and the legacy ``host:port`` form are accepted.
    Telnet and RFC2217 URLs are intentionally rejected because this transport
    does not implement either negotiation protocol.
    """

    def __init__(self, ser2net_config: Ser2NetConfig) -> None:
        host, port = self.parse_address(ser2net_config.address)
        super().__init__(ser2net_config.address)
        self._address = ser2net_config.address
        self._host = host
        self._port = port

    async def open_connection(self) -> None:
        """Open the TCP stream."""
        if self.is_open():
            return

        _LOGGER.debug("Opening Ser2Net connection to %s:%s", self._host, self._port)
        try:
            reader, writer = await asyncio.open_connection(self._host, self._port)
            self._reader = reader
            self._writer = writer
            transport_socket = writer.get_extra_info("socket")
            if transport_socket is not None:
                try:
                    transport_socket.setsockopt(
                        socket.IPPROTO_TCP, socket.TCP_NODELAY, 1
                    )
                    transport_socket.setsockopt(
                        socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1
                    )
                except OSError:
                    _LOGGER.debug(
                        "Could not configure TCP socket options for %s:%s",
                        self._host,
                        self._port,
                        exc_info=True,
                    )
        except asyncio.CancelledError:
            raise
        except (OSError, ValueError) as err:
            await self.close()
            raise Ser2NetConnectionError(
                f"Failed to connect to {self.canonical_address(self._address)}"
            ) from err

    @staticmethod
    def parse_address(address: str) -> tuple[str, int]:
        """Parse a raw TCP endpoint and return ``(host, port)``."""
        value = address.strip()
        candidate = value if "://" in value else f"{_SUPPORTED_SCHEME}://{value}"
        parsed = urlparse(candidate)

        try:
            port = parsed.port
        except ValueError as err:
            raise ValueError("Invalid TCP port") from err

        if (
            parsed.scheme.lower() != _SUPPORTED_SCHEME
            or not parsed.hostname
            or port is None
            or not 1 <= port <= 65535
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
            or parsed.path not in ("", "/")
        ):
            raise ValueError("Ser2Net address must use tcp://host:port or host:port")
        return parsed.hostname, port

    @classmethod
    def canonical_address(cls, address: str) -> str:
        """Return the canonical ``tcp://host:port`` representation."""
        host, port = cls.parse_address(address)
        rendered_host = f"[{host}]" if ":" in host else host
        return f"{_SUPPORTED_SCHEME}://{rendered_host}:{port}"

    @classmethod
    def is_valid_url(cls, address: str) -> bool:
        """Return whether ``address`` identifies a supported TCP endpoint."""
        try:
            cls.parse_address(address)
        except (AttributeError, ValueError):
            return False
        return True


class Ser2NetConnectionError(Exception):
    """Raised when a ser2net TCP connection cannot be opened."""
