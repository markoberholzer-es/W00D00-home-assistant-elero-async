"""Cancellation-safe asynchronous priority queue for Elero commands."""

from __future__ import annotations

import asyncio
import heapq
from collections.abc import Awaitable, Callable
from typing import Any

from .command import Command

ProcessCommand = Callable[[Command], Awaitable[Any]]


class CommandQueue:
    """Process commands sequentially in priority order."""

    def __init__(self) -> None:
        self._queue: list[Command] = []
        self._queue_event = asyncio.Event()
        self._processing_task: asyncio.Task[None] | None = None
        self._active_command: Command | None = None
        self._closed = False

    def start(self, process_func: ProcessCommand) -> None:
        """Start the queue processor exactly once."""
        if self._closed:
            raise RuntimeError("Cannot restart a closed command queue")
        if self._processing_task is None or self._processing_task.done():
            self._processing_task = asyncio.create_task(
                self._process_commands(process_func),
                name="elero-command-queue",
            )

    def add_command(self, command: Command) -> None:
        """Add a command without dropping another caller's future."""
        if self._closed:
            raise RuntimeError("Command queue is closed")
        heapq.heappush(self._queue, command)
        self._queue_event.set()

    async def _process_commands(self, process_func: ProcessCommand) -> None:
        """Run commands and settle every command future exactly once."""
        try:
            while True:
                await self._queue_event.wait()
                if not self._queue:
                    self._queue_event.clear()
                    continue

                command = heapq.heappop(self._queue)
                if not self._queue:
                    self._queue_event.clear()
                self._active_command = command
                future = command.get_future()

                try:
                    result = await process_func(command)
                except asyncio.CancelledError:
                    if not future.done():
                        future.set_exception(
                            CommandQueueClosedError("Command queue closed")
                        )
                    raise
                except Exception as err:  # Forward protocol errors to the caller.
                    if not future.done():
                        future.set_exception(err)
                else:
                    if not future.done():
                        future.set_result(result)
                finally:
                    self._active_command = None
        finally:
            active = self._active_command
            if active is not None and not active.get_future().done():
                active.get_future().set_exception(
                    CommandQueueClosedError("Command queue closed")
                )
            self._active_command = None

    async def close(self) -> None:
        """Cancel processing and all queued command futures."""
        if self._closed:
            return
        self._closed = True

        task = self._processing_task
        self._processing_task = None
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

        for command in self._queue:
            future = command.get_future()
            if not future.done():
                future.set_exception(CommandQueueClosedError("Command queue closed"))
        self._queue.clear()
        self._queue_event.clear()


class CommandQueueClosedError(Exception):
    """Raised for commands interrupted by queue shutdown."""
