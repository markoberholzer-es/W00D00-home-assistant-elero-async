"""Translate Elero protocol statuses into discrete cover state."""

from __future__ import annotations

from dataclasses import dataclass

from .response.response_status import ResponseStatus


@dataclass(frozen=True, slots=True)
class CoverStateData:
    """Discrete state for one Elero channel."""

    closed: bool | None
    is_closing: bool
    is_opening: bool
    elero_status: str

    @classmethod
    def get_for(cls, status: ResponseStatus) -> CoverStateData:
        """Map a protocol status without inventing numeric positions."""
        base = {
            "closed": None,
            "is_closing": False,
            "is_opening": False,
            "elero_status": status.name.lower(),
        }

        match status:
            case ResponseStatus.BOTTOM:
                base.update(closed=True)
            case (
                ResponseStatus.TOP
                | ResponseStatus.INTERMEDIATE
                | ResponseStatus.BOTTOM_INTERMEDIATE
                | ResponseStatus.VENTILATION
                | ResponseStatus.TOP_TILT
                | ResponseStatus.STOPPED
            ):
                base.update(closed=False)
            case ResponseStatus.START_MOVE_UP | ResponseStatus.MOVING_UP:
                base.update(closed=False, is_opening=True)
            case ResponseStatus.START_MOVE_DOWN | ResponseStatus.MOVING_DOWN:
                base.update(closed=False, is_closing=True)

        return cls(**base)
