"""The /api/stops endpoints: the stops, and the live arrivals board of one stop."""

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.security import require_operator
from app.db.database import engine
from app.models import RouteStop, Segment, Stop
from app.schemas.transit import NewStop, StopChange
from app.services import clock
from app.services.simulation import arrives_by_detour, eta_and_delay

router = APIRouter()


# A stop in the shape the API sends back (see docs/API.md).
def stop_to_dict(stop):
    return {"id": stop.id, "name": stop.name, "is_closed": stop.is_closed}


# GET /api/stops: list all stops, in id order (closed ones too, with is_closed: true).
@router.get("/api/stops")
def list_stops():
    with Session(engine) as session:
        stops = session.scalars(select(Stop).order_by(Stop.id))
        return [stop_to_dict(stop) for stop in stops]


# POST /api/stops: add a stop. Only an operator may do this. 201 with a Location header.
# A new stop is on no route and has no roads yet, so it can't cut a line off; save_change() still
# runs, so the running simulation knows the stop (a route or segment can use it straight away).
@router.post("/api/stops", status_code=201, dependencies=[Depends(require_operator)])
def add_stop(new: NewStop, response: Response):
    with Session(engine) as session:
        stop = Stop(name=new.name, is_closed=False)
        session.add(stop)
        problem = clock.save_change(session)
        if problem is not None:
            raise HTTPException(status_code=409, detail=f"Not saved, because {problem}")
        response.headers["Location"] = f"/api/stops/{stop.id}"
        return stop_to_dict(stop)


# Sort key for line names: "2" before "16", like numbers (a name that isn't a number goes last).
def line_order(line_name):
    return (0, int(line_name)) if line_name.isdigit() else (1, line_name)


# The direction a bus of this route leaves the stop in, and the last stop of that direction.
# Every stop of a route is a "leaving" stop in exactly one direction: a stop in the middle is on
# one side of the street only, and an end stop is where the bus turns and leaves the other way.
def leaving_direction(network, route_id, stop_id):
    for direction in (1, -1):
        stops = network.route_stops[(route_id, direction)]
        if stop_id in stops[:-1]:
            return direction, network.stop_names[stops[-1]]


# GET /api/stops/{stop_id}: the stop with its live arrivals board, or 404.
# The board shows only the next bus of each line, soonest first, like the boards at real stops.
# It works on a snapshot of the buses, so the clock doesn't wait while the ETAs are worked out.
@router.get("/api/stops/{stop_id}")
def get_stop(stop_id: int):
    network, buses = clock.snapshot()
    if stop_id not in network.stop_names:
        raise HTTPException(status_code=404, detail=f"Stop {stop_id} not found")

    arrivals = []
    for bus in buses:
        result = eta_and_delay(bus, stop_id, network)
        if result is None:
            continue  # this stop is not on the bus's line
        eta_seconds, delay_seconds = result
        direction, towards = leaving_direction(network, bus.route_id, stop_id)
        arrivals.append({
            "bus_id": bus.bus_id,
            "line_name": network.line_names[bus.route_id],
            "direction": direction,
            "towards": towards,
            "eta_minutes": eta_seconds // 60,  # rounded down: 115 s = 1 min
            "eta_seconds": eta_seconds,
            "delay_seconds": delay_seconds,
            "is_detouring": arrives_by_detour(bus, stop_id, network),
        })
    arrivals.sort(key=lambda arrival: arrival["eta_seconds"])

    # Only the next bus of each line: the first one of each line in the sorted list.
    next_buses = {}
    for arrival in arrivals:
        next_buses.setdefault(arrival["line_name"], arrival)

    # The lines whose route stops here (in either direction).
    lines = {network.line_names[route_id] for (route_id, _), stops in network.route_stops.items() if stop_id in stops}
    return {
        "stop_id": stop_id,
        "stop_name": network.stop_names[stop_id],
        "is_closed": stop_id in network.closed_stops,  # a closed stop has no lines and no arrivals
        "active_lines": sorted(lines, key=line_order),
        "arrivals": list(next_buses.values()),
    }


# PATCH /api/stops/{stop_id}: close a stop or open it again. Only an operator may do this.
# Closed: it stays in the database and on its routes, but buses neither stop at it nor drive
# through it; they take the fastest other road to their next stop. Opened: they stop there again
# and take the fastest road to it.
# 409 (nothing changes) if a line would be cut off, it is an end stop, or a bus stands at it or
# drives to it (try again when the bus has left). 404 if the stop doesn't exist.
@router.patch("/api/stops/{stop_id}", dependencies=[Depends(require_operator)])
def update_stop(stop_id: int, change: StopChange):
    with Session(engine) as session:
        stop = session.get(Stop, stop_id)
        if stop is None:
            raise HTTPException(status_code=404, detail=f"Stop {stop_id} not found")
        stop.is_closed = change.is_closed
        problem = clock.save_change(session)
        if problem is not None:
            raise HTTPException(status_code=409, detail=f"Not saved, because {problem}")
        return stop_to_dict(stop)


# DELETE /api/stops/{stop_id}: delete a stop for good, e.g. one added by mistake. Only an operator
# may do this. 204 with no body, or 404. 409 if a segment or a route still uses it: to take a stop
# out of service for a while, close it instead (PATCH), so it is remembered.
@router.delete("/api/stops/{stop_id}", status_code=204, dependencies=[Depends(require_operator)])
def delete_stop(stop_id: int):
    with Session(engine) as session:
        stop = session.get(Stop, stop_id)
        if stop is None:
            raise HTTPException(status_code=404, detail=f"Stop {stop_id} not found")
        uses_it = or_(Segment.from_stop_id == stop_id, Segment.to_stop_id == stop_id)
        if session.scalar(select(Segment.id).where(uses_it).limit(1)) is not None:
            raise HTTPException(status_code=409, detail=f"Not deleted, because a segment still uses stop {stop_id}")
        if session.scalar(select(RouteStop.route_id).where(RouteStop.stop_id == stop_id).limit(1)) is not None:
            raise HTTPException(status_code=409, detail=f"Not deleted, because a route still stops at stop {stop_id}")
        session.delete(stop)
        problem = clock.save_change(session)
        if problem is not None:
            raise HTTPException(status_code=409, detail=f"Not deleted, because {problem}")
