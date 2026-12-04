"""Translate Elero protocol statuses into Home Assistant cover attributes."""

from __future__ import annotations

from dataclasses import dataclass

from .const import (
    POSITION_CLOSED,
    POSITION_INTERMEDIATE,
    POSITION_OPEN,
    POSITION_TILT_VENTILATION,
)
from .response.response_status import ResponseStatus


@dataclass(frozen=True, slots=True)
class CoverStateData:
    """Normalized state for one Elero channel."""

    closed: bool | None
    is_closing: bool
    is_opening: bool
    cover_position: int | None
    tilt_position: int | None
    elero_status: str

    @classmethod
    def get_for(cls, status: ResponseStatus) -> CoverStateData:
        """Map a protocol status without inventing unknown positions."""
        base = {
            "closed": None,
            "is_closing": False,
            "is_opening": False,
            "cover_position": None,
            "tilt_position": None,
            "elero_status": status.name.lower(),
        }

        match status:
            case ResponseStatus.TOP:
                base.update(closed=False, cover_position=POSITION_OPEN)
            case ResponseStatus.BOTTOM:
                base.update(closed=True, cover_position=POSITION_CLOSED)
            case ResponseStatus.INTERMEDIATE | ResponseStatus.BOTTOM_INTERMEDIATE:
                base.update(
                    closed=False,
                    cover_position=POSITION_INTERMEDIATE,
                    tilt_position=POSITION_INTERMEDIATE,
                )
            case ResponseStatus.VENTILATION | ResponseStatus.TOP_TILT:
                base.update(
                    closed=False,
                    cover_position=POSITION_TILT_VENTILATION,
                    tilt_position=POSITION_TILT_VENTILATION,
                )
            case ResponseStatus.STOPPED:
                base.update(closed=False)
            case ResponseStatus.START_MOVE_UP | ResponseStatus.MOVING_UP:
                base.update(closed=False, is_opening=True)
            case ResponseStatus.START_MOVE_DOWN | ResponseStatus.MOVING_DOWN:
                base.update(closed=False, is_closing=True)

        return cls(**base)
