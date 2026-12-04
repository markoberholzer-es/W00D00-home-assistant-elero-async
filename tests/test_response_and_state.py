"""Tests for response decoding and discrete cover-state normalization."""

from __future__ import annotations

import pytest

from custom_components.elero.cover_state import CoverStateData
from custom_components.elero.response.response import ResponseUtil
from custom_components.elero.response.response_status import ResponseStatus


def test_response_bitmap_is_limited_to_fifteen_channels() -> None:
    assert ResponseUtil.get_channel_ids(0xFF, 0xFF) == list(range(1, 16))


def test_unknown_status_byte_is_preserved_as_unknown() -> None:
    assert ResponseStatus.get_for(0xFE) is ResponseStatus.UNKNOWN


@pytest.mark.parametrize(
    ("status", "closed"),
    [
        (ResponseStatus.TOP, False),
        (ResponseStatus.BOTTOM, True),
        (ResponseStatus.INTERMEDIATE, False),
        (ResponseStatus.BOTTOM_INTERMEDIATE, False),
        (ResponseStatus.VENTILATION, False),
        (ResponseStatus.TOP_TILT, False),
        (ResponseStatus.STOPPED, False),
    ],
)
def test_stationary_state_mapping(status: ResponseStatus, closed: bool) -> None:
    state = CoverStateData.get_for(status)
    assert state.closed is closed
    assert not state.is_opening
    assert not state.is_closing
    assert state.elero_status == status.name.lower()
    assert not hasattr(state, "cover_position")
    assert not hasattr(state, "tilt_position")


@pytest.mark.parametrize(
    "status", [ResponseStatus.START_MOVE_UP, ResponseStatus.MOVING_UP]
)
def test_upward_movement_is_discrete(status: ResponseStatus) -> None:
    state = CoverStateData.get_for(status)
    assert state.is_opening
    assert not state.is_closing
    assert state.closed is False


@pytest.mark.parametrize(
    "status", [ResponseStatus.START_MOVE_DOWN, ResponseStatus.MOVING_DOWN]
)
def test_downward_movement_is_discrete(status: ResponseStatus) -> None:
    state = CoverStateData.get_for(status)
    assert state.is_closing
    assert not state.is_opening
    assert state.closed is False


def test_error_status_remains_diagnostic_without_fake_position() -> None:
    state = CoverStateData.get_for(ResponseStatus.OVERHEATED)
    assert state.closed is None
    assert state.elero_status == "overheated"
