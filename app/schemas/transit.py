"""The JSON bodies the API reads. Pydantic checks them and answers 422 if one is wrong."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator


# Body of PATCH /api/segments/{segment_id}: only the fields that change. The new traffic on the
# segment (0.1 to 20.0), closing it (true) or opening it again (false), or both.
# extra="forbid" refuses an unknown field, so a typo like "is_close" is a 422, not a silent no-op.
class SegmentChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    traffic_multiplier: float | None = Field(default=None, ge=0.1, le=20.0)
    is_closed: bool | None = None

    # An empty body would change nothing, so it is refused.
    @model_validator(mode="after")
    def at_least_one_field(self):
        if self.traffic_multiplier is None and self.is_closed is None:
            raise ValueError("send traffic_multiplier, is_closed or both")
        return self


# Body of PATCH /api/stops/{stop_id}: close the stop (true) or open it again (false).
class StopChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_closed: bool


# Body of POST /api/buses: the route the new bus drives.
class NewBus(BaseModel):
    route_id: int


# Body of POST /api/stops: the new stop's name. Spaces at the start and end are removed first,
# then it must be 1-100 characters, so "" and "   " are refused.
class NewStop(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


# Body of POST /api/segments: a new one-way road. extra="forbid" refuses an unknown field.
class NewSegment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    from_stop_id: int
    to_stop_id: int
    base_time_seconds: int = Field(gt=0)
    traffic_multiplier: float = Field(default=1.0, ge=0.1, le=20.0)

    # A road from a stop to the same stop (a self-loop) makes no sense.
    @model_validator(mode="after")
    def not_a_self_loop(self):
        if self.from_stop_id == self.to_stop_id:
            raise ValueError("from_stop_id and to_stop_id must be different stops")
        return self
