"""The /api/segments endpoints: the one-way roads between stops, and their traffic."""

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import require_operator
from app.db.database import engine
from app.models import Segment, Stop
from app.schemas.transit import NewSegment, SegmentChange
from app.services import clock
from app.services.routing import segment_seconds

router = APIRouter()


# A segment in the shape the API sends back (see docs/API.md).
def segment_to_dict(segment):
    return {
        "id": segment.id,
        "from_stop_id": segment.from_stop_id,
        "to_stop_id": segment.to_stop_id,
        "base_time_seconds": segment.base_time_seconds,
        "traffic_multiplier": segment.traffic_multiplier,
        "current_traversal_seconds": segment_seconds(segment),
        "is_closed": segment.is_closed,
    }


# GET /api/segments: list all segments, in id order.
@router.get("/api/segments")
def list_segments():
    with Session(engine) as session:
        segments = session.scalars(select(Segment).order_by(Segment.id))
        return [segment_to_dict(segment) for segment in segments]


# GET /api/segments/{segment_id}: one segment, or 404.
@router.get("/api/segments/{segment_id}")
def get_segment(segment_id: int):
    with Session(engine) as session:
        segment = session.get(Segment, segment_id)
        if segment is None:
            raise HTTPException(status_code=404, detail=f"Segment {segment_id} not found")
        return segment_to_dict(segment)


# POST /api/segments: add a one-way road between two stops. Only an operator may do this.
# 201 with a Location header, or 404 if a stop doesn't exist. The buses can use it at once.
@router.post("/api/segments", status_code=201, dependencies=[Depends(require_operator)])
def add_segment(new: NewSegment, response: Response):
    with Session(engine) as session:
        for stop_id in (new.from_stop_id, new.to_stop_id):
            if session.get(Stop, stop_id) is None:
                raise HTTPException(status_code=404, detail=f"Stop {stop_id} not found")
        segment = Segment(
            from_stop_id=new.from_stop_id, to_stop_id=new.to_stop_id,
            base_time_seconds=new.base_time_seconds, traffic_multiplier=new.traffic_multiplier,
            is_closed=False,
        )
        session.add(segment)
        problem = clock.save_change(session)
        if problem is not None:
            raise HTTPException(status_code=409, detail=f"Not saved, because {problem}")
        response.headers["Location"] = f"/api/segments/{segment.id}"
        return segment_to_dict(segment)


# PATCH /api/segments/{segment_id}: change the traffic on a segment (e.g. a traffic jam), close
# it (the street is closed: buses take another road) or open it again.
# Only an operator may do this: no or a wrong login is 401, a viewer's login is 403.
# 409 if closing it would leave a line with no road between two of its stops; nothing changes then.
@router.patch("/api/segments/{segment_id}", dependencies=[Depends(require_operator)])
def update_segment(segment_id: int, change: SegmentChange):
    with Session(engine) as session:
        segment = session.get(Segment, segment_id)
        if segment is None:
            raise HTTPException(status_code=404, detail=f"Segment {segment_id} not found")
        if change.traffic_multiplier is not None:
            segment.traffic_multiplier = change.traffic_multiplier
        if change.is_closed is not None:
            segment.is_closed = change.is_closed
        # The running buses use the change from their next leg on (a bus already on
        # this segment keeps its time and finishes it).
        problem = clock.save_change(session)
        if problem is not None:
            raise HTTPException(status_code=409, detail=f"Not saved, because {problem}")
        return segment_to_dict(segment)


# DELETE /api/segments/{segment_id}: delete a segment for good, e.g. one added by mistake. Only an
# operator may do this. 204 with no body, or 404. 409 if a line would have no road left between
# two of its stops. To close a street for a while, close it instead (PATCH), so it is remembered.
# A bus already driving on it finishes it.
@router.delete("/api/segments/{segment_id}", status_code=204, dependencies=[Depends(require_operator)])
def delete_segment(segment_id: int):
    with Session(engine) as session:
        segment = session.get(Segment, segment_id)
        if segment is None:
            raise HTTPException(status_code=404, detail=f"Segment {segment_id} not found")
        session.delete(segment)
        problem = clock.save_change(session)
        if problem is not None:
            raise HTTPException(status_code=409, detail=f"Not deleted, because {problem}")
