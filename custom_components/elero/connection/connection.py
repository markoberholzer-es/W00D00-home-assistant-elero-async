"""Shared asynchronous transport and Elero frame parsing."""

from __future__ import annotations

import asyncio
import logging
import time
from abc import ABC, abstractmethod

from ..command.command_packet import CommandPacket
from ..response.response import Response, ResponseUtil
from ..response.response_status import ResponseStatus

_LOGGER = logging.getLogger(__name__)
_SYNC_BYTE = 0xAA
_VALID_PAYLOAD_LENGTHS = {4, 5}
_READ_CHUNK_SIZE = 64
_PREEMPTION_QUIET_PERIOD = 0.75


class EleroConnectionError(Exception):
    """Raised when an Elero transport operation fails."""


class EleroResponseTimeoutError(Exception):
    """Raised when the transport stays open but a radio response is missing."""


class Connection(ABC):
    """Base class for serialized request/response transports."""

    def __init__(self, port_name: str) -> None:
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._port_name = port_name
        self._lock = asyncio.Lock()
        self._read_buffer = bytearray()
        self._has_abandoned_response = False
        self._ambiguous_response_until = 0.0

    @property
    def reader(self) -> asyncio.StreamReader | None:
        """Return the active reader."""
        return self._reader

    @property
    def writer(self) -> asyncio.StreamWriter | None:
        """Return the active writer."""
        return self._writer

    def is_open(self) -> bool:
        """Return whether the writer exists and is not closing."""
        return self._writer is not None and not self._writer.is_closing()

    @abstractmethod
    async def open_connection(self) -> None:
        """Open the concrete transport."""

    async def close(self) -> None:
        """Close the transport and discard buffered input."""
        writer = self._writer
        self._writer = None
        self._reader = None
        self._read_buffer.clear()
        self._has_abandoned_response = False
        self._ambiguous_response_until = 0.0
        if writer is None:
            return

        _LOGGER.debug("Closing connection to %s", self._port_name)
        try:
            writer.close()
            await writer.wait_closed()
        except asyncio.CancelledError:
            raise
        except (ConnectionError, OSError, RuntimeError):
            _LOGGER.debug(
                "Connection to %s closed with a transport error",
                self._port_name,
                exc_info=True,
            )

    async def send_packet(
        self, packet: CommandPacket, timeout: float | None
    ) -> Response:
        """Send one packet and return its matching response.

        Transport failures close the connection. A missing radio response raises
        :class:`EleroResponseTimeoutError` while keeping the transport open so
        callers can isolate the affected channel.
        """
        effective_timeout = timeout or packet.get_response_timeout()
        if effective_timeout <= 0:
            raise ValueError("timeout must be greater than zero")

        async with self._lock:
            if not self.is_open():
                raise EleroConnectionError(
                    f"Connection to {self._port_name} is not open"
                )

            if self._has_abandoned_response and not packet.is_stop_command():
                await self._quarantine_abandoned_frames()

            try:
                await self._send(packet, effective_timeout)
            except asyncio.CancelledError:
                self._mark_response_abandoned(time.monotonic() + effective_timeout)
                raise
            except EleroConnectionError:
                await self.close()
                raise
            except (ConnectionError, OSError, TimeoutError) as err:
                await self.close()
                raise EleroConnectionError(
                    f"Writing to {self._port_name} failed"
                ) from err

            response_deadline = time.monotonic() + effective_timeout
            try:
                response = await asyncio.wait_for(
                    self._read_matching_response(packet),
                    timeout=effective_timeout,
                )
            except asyncio.CancelledError:
                self._mark_response_abandoned(response_deadline)
                raise
            except TimeoutError as err:
                self._mark_response_abandoned(
                    time.monotonic() + _PREEMPTION_QUIET_PERIOD
                )
                raise EleroResponseTimeoutError(
                    f"No Elero response for packet {packet} after "
                    f"{effective_timeout:g}s"
                ) from err
            except EleroConnectionError:
                await self.close()
                raise
            except (ConnectionError, OSError) as err:
                await self.close()
                raise EleroConnectionError(
                    f"Reading from {self._port_name} failed"
                ) from err

            if self._has_abandoned_response:
                await self._quarantine_abandoned_frames()

            _LOGGER.debug("Stick answered %s for packet %s", response, packet)
            return response

    def _mark_response_abandoned(self, ambiguous_until: float) -> None:
        """Remember that a late response can no longer be attributed safely."""
        self._has_abandoned_response = True
        self._ambiguous_response_until = max(
            self._ambiguous_response_until, ambiguous_until
        )

    async def _quarantine_abandoned_frames(self) -> None:
        """Drain stale frames and restore unambiguous response ownership."""
        try:
            await self._drain_abandoned_frames()
        except asyncio.CancelledError:
            raise
        except EleroConnectionError:
            await self.close()
            raise
        except (ConnectionError, OSError) as err:
            await self.close()
            raise EleroConnectionError(
                f"Draining responses from {self._port_name} failed"
            ) from err
        else:
            self._has_abandoned_response = False

    async def _drain_abandoned_frames(self) -> None:
        """Discard late frames until the stream is quiet after abandonment."""
        while True:
            try:
                frame = await asyncio.wait_for(
                    self._read_frame(), timeout=_PREEMPTION_QUIET_PERIOD
                )
            except TimeoutError:
                return
            _LOGGER.debug("Discarding post-abandonment frame: %s", frame.hex())

    async def _send(self, packet: CommandPacket, timeout: float) -> None:
        """Write and drain a packet within ``timeout`` seconds."""
        writer = self._writer
        if writer is None or writer.is_closing():
            raise EleroConnectionError(f"Connection to {self._port_name} is not open")

        payload = packet.get_bytes()
        _LOGGER.debug("Sending packet %s: %s", packet, payload.hex())
        writer.write(payload)
        await asyncio.wait_for(writer.drain(), timeout=timeout)

    async def _read_matching_response(self, packet: CommandPacket) -> Response:
        """Read framed responses until one matches ``packet``."""
        while True:
            frame = await self._read_frame()
            if self._is_unaddressed_no_information(packet, frame):
                if time.monotonic() >= self._ambiguous_response_until:
                    raise EleroResponseTimeoutError(
                        f"Elero receiver returned no information for packet {packet}"
                    )
                _LOGGER.debug(
                    "Ignoring ambiguous channel-less Elero response: %s",
                    frame.hex(),
                )
                continue

            response = self._analyze_frame(packet, frame)
            if response is not None:
                return response
            _LOGGER.debug("Ignoring unrelated Elero frame: %s", frame.hex())

    @staticmethod
    def _is_unaddressed_no_information(packet: CommandPacket, frame: bytes) -> bool:
        """Identify a terminal negative ACK for a singleton INFO request."""
        if (
            not packet.is_easy_info()
            or len(frame) != 7
            or frame[2] != ResponseStatus.EASY_ACK.value
            or frame[3] != 0
            or frame[4] != 0
            or frame[5] != ResponseStatus.NO_INFORMATION.value
        ):
            return False

        packet_bytes = packet.get_bytes()
        requested_channels = ResponseUtil.get_channel_ids(
            packet_bytes[3], packet_bytes[4]
        )
        return len(requested_channels) == 1

    async def _read_frame(self) -> bytes:
        """Read one checksum-valid frame while recovering from stream noise."""
        reader = self._reader
        if reader is None:
            raise EleroConnectionError(f"Connection to {self._port_name} is not open")

        while True:
            frame = self._extract_frame()
            if frame is not None:
                return frame

            chunk = await reader.read(_READ_CHUNK_SIZE)
            if not chunk:
                raise EleroConnectionError(
                    f"Connection to {self._port_name} closed unexpectedly"
                )
            self._read_buffer.extend(chunk)

    def _extract_frame(self) -> bytes | None:
        """Extract one complete frame from the persistent receive buffer."""
        while self._read_buffer:
            sync_index = self._read_buffer.find(_SYNC_BYTE)
            if sync_index < 0:
                self._read_buffer.clear()
                return None
            if sync_index:
                del self._read_buffer[:sync_index]

            if len(self._read_buffer) < 2:
                return None

            payload_length = self._read_buffer[1]
            if payload_length not in _VALID_PAYLOAD_LENGTHS:
                del self._read_buffer[0]
                continue

            frame_length = payload_length + 2
            if len(self._read_buffer) < frame_length:
                return None

            frame = bytes(self._read_buffer[:frame_length])
            if sum(frame) % 256 != 0:
                _LOGGER.debug("Discarding frame with invalid checksum: %s", frame.hex())
                del self._read_buffer[0]
                continue
            del self._read_buffer[:frame_length]
            return frame

        return None

    @staticmethod
    def _analyze_frame(packet: CommandPacket, frame: bytes) -> Response | None:
        """Convert a checksum-valid frame into a matching response."""
        response_type = frame[2]
        if response_type == ResponseStatus.EASY_CONFIRM.value and len(frame) == 6:
            if not packet.is_easy_check():
                return None
            return ResponseUtil.create_response(frame[3], frame[4])

        if response_type == ResponseStatus.EASY_ACK.value and len(frame) == 7:
            response = ResponseUtil.create_response_with_status(
                frame[3], frame[4], frame[5]
            )
            if response.is_response_for(packet):
                return response

        return None
