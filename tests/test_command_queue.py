"""Tests for command queue ordering and shutdown semantics."""

from __future__ import annotations

import asyncio

import pytest

from custom_components.elero.command.command import Command
from custom_components.elero.command.command_queue import (
    CommandPreemptedError,
    CommandQueue,
    CommandQueueClosedError,
)
from custom_components.elero.command.command_type import CommandType


async def test_processes_commands_by_priority() -> None:
    queue = CommandQueue()
    processed: list[CommandType] = []

    async def process(command: Command) -> str:
        processed.append(command.get_command_type())
        return command.get_command_type().name

    info = Command(CommandType.INFO, 1, priority=Command.INFO_PRIORITY)
    movement = Command(CommandType.UP, 1, priority=Command.COMMAND_PRIORITY)
    stop = Command(CommandType.STOP, 1, priority=Command.COMMAND_STOP_PRIORITY)
    for command in (info, movement, stop):
        queue.add_command(command)
    queue.start(process)

    assert await asyncio.gather(
        info.get_future(), movement.get_future(), stop.get_future()
    ) == ["INFO", "UP", "STOP"]
    assert processed == [CommandType.STOP, CommandType.UP, CommandType.INFO]
    await queue.close()


async def test_equal_priorities_are_fifo() -> None:
    queue = CommandQueue()
    processed: list[int] = []

    async def process(command: Command) -> None:
        processed.append(command.get_channel_ids()[0])

    commands = [
        Command(CommandType.INFO, channel, priority=Command.INFO_PRIORITY)
        for channel in (3, 1, 2)
    ]
    for command in commands:
        queue.add_command(command)
    queue.start(process)

    await asyncio.gather(*(command.get_future() for command in commands))
    assert processed == [3, 1, 2]
    await queue.close()


async def test_duplicate_info_commands_are_both_completed() -> None:
    queue = CommandQueue()
    call_count = 0

    async def process(_command: Command) -> int:
        nonlocal call_count
        call_count += 1
        return call_count

    first = Command(CommandType.INFO, 1, priority=Command.INFO_PRIORITY)
    second = Command(CommandType.INFO, 1, priority=Command.INFO_PRIORITY)
    queue.add_command(first)
    queue.add_command(second)
    queue.start(process)

    assert await asyncio.gather(first.get_future(), second.get_future()) == [1, 2]
    await queue.close()


async def test_processing_exception_reaches_caller() -> None:
    queue = CommandQueue()

    async def process(_command: Command) -> None:
        raise RuntimeError("protocol failed")

    command = Command(CommandType.INFO, 1, priority=Command.INFO_PRIORITY)
    queue.add_command(command)
    queue.start(process)

    with pytest.raises(RuntimeError, match="protocol failed"):
        await command.get_future()
    await queue.close()


async def test_close_settles_active_and_pending_commands() -> None:
    queue = CommandQueue()
    started = asyncio.Event()
    release = asyncio.Event()

    async def process(_command: Command) -> None:
        started.set()
        await release.wait()

    active = Command(CommandType.INFO, 1, priority=Command.INFO_PRIORITY)
    pending = Command(CommandType.INFO, 2, priority=Command.INFO_PRIORITY)
    queue.add_command(active)
    queue.add_command(pending)
    queue.start(process)
    await started.wait()

    await queue.close()
    results = await asyncio.gather(
        active.get_future(), pending.get_future(), return_exceptions=True
    )
    assert all(isinstance(result, CommandQueueClosedError) for result in results)


async def test_closed_queue_rejects_new_commands_and_restart() -> None:
    queue = CommandQueue()
    await queue.close()
    command = Command(CommandType.INFO, 1, priority=Command.INFO_PRIORITY)

    with pytest.raises(RuntimeError, match="closed"):
        queue.add_command(command)
    with pytest.raises(RuntimeError, match="closed"):
        queue.start(lambda _: asyncio.sleep(0))


async def test_non_stop_priority_does_not_preempt_active_response_wait() -> None:
    queue = CommandQueue()
    info_started = asyncio.Event()
    release_info = asyncio.Event()
    processed: list[CommandType] = []

    async def process(command: Command) -> str:
        processed.append(command.get_command_type())
        if command.get_command_type() == CommandType.INFO:
            info_started.set()
            await release_info.wait()
        return command.get_command_type().name

    info = Command(CommandType.INFO, 6, priority=Command.INFO_PRIORITY)
    movement = Command(CommandType.UP, 6, priority=Command.COMMAND_PRIORITY)
    queue.add_command(info)
    queue.start(process)
    await info_started.wait()

    queue.add_command(movement)
    await asyncio.sleep(0)
    assert not info.get_future().done()
    assert not movement.get_future().done()

    release_info.set()
    assert await info.get_future() == "INFO"
    assert await movement.get_future() == "UP"
    assert processed == [CommandType.INFO, CommandType.UP]
    await queue.close()


async def test_stop_preempts_movement_and_coalesces_repeated_clicks() -> None:
    queue = CommandQueue()
    movement_started = asyncio.Event()
    stop_count = 0

    async def process(command: Command) -> str:
        nonlocal stop_count
        if command.get_command_type() == CommandType.UP:
            movement_started.set()
            await asyncio.Event().wait()
        if command.get_command_type() == CommandType.STOP:
            stop_count += 1
        return command.get_command_type().name

    movement = Command(CommandType.UP, 6, priority=Command.COMMAND_PRIORITY)
    stops = [
        Command(CommandType.STOP, 6, priority=Command.COMMAND_STOP_PRIORITY)
        for _ in range(3)
    ]
    queue.add_command(movement)
    queue.start(process)
    await movement_started.wait()

    for stop in stops:
        queue.add_command(stop)

    with pytest.raises(CommandPreemptedError, match="STOP command"):
        await movement.get_future()
    assert await asyncio.gather(*(stop.get_future() for stop in stops)) == [
        "STOP",
        "STOP",
        "STOP",
    ]
    assert stop_count == 1
    await queue.close()
