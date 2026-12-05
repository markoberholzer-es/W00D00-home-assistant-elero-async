"""Control-first asynchronous priority queue for Elero commands."""

from __future__ import annotations

import asyncio
import heapq
from collections.abc import Awaitable, Callable
from typing import Any

from .command import Command
from .command_type import CommandType

ProcessCommand = Callable[[Command], Awaitable[Any]]


class CommandQueue:
    """Process priorities while allowing user control to interrupt polling."""

    def __init__(self) -> None:
        self._queue: list[Command] = []
        self._queue_event = asyncio.Event()
        self._processing_task: asyncio.Task[None] | None = None
        self._active_command: Command | None = None
        self._active_process_task: asyncio.Task[Any] | None = None
        self._active_preemptor: Command | None = None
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
        """Queue a command, prioritizing user control over background polling."""
        if self._closed:
            raise RuntimeError("Command queue is closed")

        if command.get_command_type() == CommandType.STOP:
            self._supersede_pending_movements(command)
            existing_stop = self._find_matching_stop(command)
            if existing_stop is not None:
                self._link_result(existing_stop, command)
                return

        heapq.heappush(self._queue, command)
        self._queue_event.set()

        active = self._active_command
        active_task = self._active_process_task
        if (
            active is not None
            and active_task is not None
            and not active_task.done()
            and self._should_preempt_active(command, active)
        ):
            self._active_preemptor = command
            active_task.cancel()

    @staticmethod
    def _should_preempt_active(command: Command, active: Command) -> bool:
        """Return whether a command may safely interrupt the active request."""
        if command.get_command_type() == CommandType.STOP:
            return command.get_priority() > active.get_priority()

        return (
            command.get_priority() >= Command.COMMAND_PRIORITY
            and active.get_command_type() == CommandType.INFO
            and set(command.get_channel_ids()).isdisjoint(active.get_channel_ids())
        )

    def _supersede_pending_movements(self, stop: Command) -> None:
        """Discard unsent movements that a later STOP makes obsolete."""
        channel_ids = stop.get_channel_ids()
        superseded = [
            pending
            for pending in self._queue
            if pending.get_priority() == Command.COMMAND_PRIORITY
            and pending.get_channel_ids() == channel_ids
        ]
        if not superseded:
            return

        self._queue = [pending for pending in self._queue if pending not in superseded]
        heapq.heapify(self._queue)
        for pending in superseded:
            future = pending.get_future()
            if not future.done():
                future.set_exception(
                    CommandPreemptedError(
                        f"Command {pending.get_command_type().name} was "
                        "superseded by a STOP command"
                    )
                )

    def _find_matching_stop(self, command: Command) -> Command | None:
        """Find an active or pending STOP for the same channel set."""
        active = self._active_command
        if (
            active is not None
            and active.get_command_type() == CommandType.STOP
            and active.get_channel_ids() == command.get_channel_ids()
        ):
            return active

        return next(
            (
                pending
                for pending in self._queue
                if pending.get_command_type() == CommandType.STOP
                and pending.get_channel_ids() == command.get_channel_ids()
            ),
            None,
        )

    @staticmethod
    def _link_result(source: Command, target: Command) -> None:
        """Complete a duplicate STOP with the original STOP result."""
        target_future = target.get_future()

        def copy_result(source_future: asyncio.Future[Any]) -> None:
            if target_future.done():
                return
            if source_future.cancelled():
                target_future.cancel()
            elif error := source_future.exception():
                target_future.set_exception(error)
            else:
                target_future.set_result(source_future.result())

        source.get_future().add_done_callback(copy_result)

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
                process_task = asyncio.create_task(process_func(command))
                self._active_process_task = process_task

                try:
                    result = await process_task
                except asyncio.CancelledError:
                    current_task = asyncio.current_task()
                    queue_is_closing = self._closed or (
                        current_task is not None and current_task.cancelling()
                    )
                    if queue_is_closing:
                        if not future.done():
                            future.set_exception(
                                CommandQueueClosedError("Command queue closed")
                            )
                        raise
                    if not future.done():
                        preemptor = self._active_preemptor
                        preemptor_name = (
                            preemptor.get_command_type().name
                            if preemptor is not None
                            else "higher-priority"
                        )
                        future.set_exception(
                            CommandPreemptedError(
                                f"Command {command.get_command_type().name} was "
                                f"preempted by a {preemptor_name} command"
                            )
                        )
                except Exception as err:  # Forward protocol errors to the caller.
                    if not future.done():
                        future.set_exception(err)
                else:
                    if not future.done():
                        future.set_result(result)
                finally:
                    self._active_process_task = None
                    self._active_command = None
                    self._active_preemptor = None
        finally:
            active = self._active_command
            if active is not None and not active.get_future().done():
                active.get_future().set_exception(
                    CommandQueueClosedError("Command queue closed")
                )
            self._active_process_task = None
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


class CommandPreemptedError(Exception):
    """Raised when a queued or active command is superseded."""


class CommandQueueClosedError(Exception):
    """Raised for commands interrupted by queue shutdown."""
