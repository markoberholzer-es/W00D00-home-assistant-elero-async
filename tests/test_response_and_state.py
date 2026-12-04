"""Tests for response decoding and cover-state normalization."""

from __future__ import annotations

import pytest

from custom_components.elero.const import (
    POSITION_CLOSED,
    POSITION_INTERMEDIATE,
    POSITION_OPEN,
    POSITION_TILT_VENTILATION,
)
from custom_components.elero.cover_state import CoverStateData
from custom_components.elero.response.response import ResponseUtil
from custom_components.elero.response.response_status import ResponseStatus


def test_response_bitmap_is_limited_to_fifteen_channels() -> None:
    assert ResponseUtil.get_channel_ids(0xFF, 0xFF) == list(range(1, 16))


def test_unknown_status_byte_is_preserved_as_unknown() -> None:
    assert ResponseStatus.get_for(0xFE) is ResponseStatus.UNKNOWN


@pytest.mark.parametrize(
    ("status", "closed", "position", "tilt"),
    [
        (ResponseStatus.TOP, False, POSITION_OPEN, None),
        (ResponseStatus.BOTTOM, True, POSITION_CLOSED, None),
        (
            ResponseStatus.INTERMEDIATE,
            False,
            POSITION_INTERMEDIATE,
            POSITION_INTERMEDIATE,
        ),
        (
            ResponseStatus.BOTTOM_INTERMEDIATE,
            False,
            POSITION_INTERMEDIATE,
            POSITION_INTERMEDIATE,
        ),
        (
            ResponseStatus.VENTILATION,
            False,
            POSITION_TILT_VENTILATION,
            POSITION_TILT_VENTILATION,
        ),
        (
            ResponseStatus.TOP_TILT,
            False,
            POSITION_TILT_VENTILATION,
            POSITION_TILT_VENTILATION,
        ),
    ],
)
def test_stationary_state_mapping(
    status: ResponseStatus,
    closed: bool,
    position: int,
    tilt: int | None,
) -> None:
    state = CoverStateData.get_for(status)
    assert state.closed is closed
    assert state.cover_position == position
    assert state.tilt_position == tilt
    assert not state.is_opening
    assert not state.is_closing
    assert state.elero_status == status.name.lower()


@pytest.mark.parametrize(
    "status", [ResponseStatus.START_MOVE_UP, ResponseStatus.MOVING_UP]
)
def test_upward_movement_has_no_invented_position(status: ResponseStatus) -> None:
    state = CoverStateData.get_for(status)
    assert state.is_opening
    assert not state.is_closing
    assert state.closed is False
    assert state.cover_position is None


@pytest.mark.parametrize(
    "status", [ResponseStatus.START_MOVE_DOWN, ResponseStatus.MOVING_DOWN]
)
def test_downward_movement_has_no_invented_position(status: ResponseStatus) -> None:
    state = CoverStateData.get_for(status)
    assert state.is_closing
    assert not state.is_opening
    assert state.closed is False
    assert state.cover_position is None


def test_stopped_cover_is_partially_open_with_unknown_position() -> None:
    state = CoverStateData.get_for(ResponseStatus.STOPPED)
    assert state.closed is False
    assert state.cover_position is None
    assert not state.is_opening
    assert not state.is_closing


def test_error_status_remains_diagnostic_without_fake_position() -> None:
    state = CoverStateData.get_for(ResponseStatus.OVERHEATED)
    assert state.closed is None
    assert state.cover_position is None
    assert state.elero_status == "overheated"
