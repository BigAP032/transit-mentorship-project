"""The JSON bodies the API reads. Pydantic checks them and answers 422 if one is wrong."""

from pydantic import BaseModel, Field


# Body of PATCH /api/segments/{segment_id}: the new traffic on the segment (0.1 to 20.0).
class TrafficUpdate(BaseModel):
    traffic_multiplier: float = Field(ge=0.1, le=20.0)


# Body of POST /api/buses: the route the new bus drives.
class NewBus(BaseModel):
    route_id: int
