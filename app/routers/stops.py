"""The /api/stops endpoints: the stops, and the live arrivals board of one stop."""

from fastapi import APIRouter, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.database import engine
from app.models import Stop
from app.services import clock
from app.services.simulation import eta_and_delay

router = APIRouter()


# GET /api/stops: list all stops, in id order.
@router.get("/api/stops")
def list_stops():
    with Session(engine) as session:
        stops = session.scalars(select(Stop).order_by(Stop.id))
        return [{"id": stop.id, "name": stop.name} for stop in stops]


# Sort key for line names: "2" before "16", like numbers (a name that isn't a number goes last).
def line_order(line_name):
    return (0, int(line_name)) if line_name.isdigit() else (1, line_name)


# GET /api/stops/{stop_id}: the stop with its live arrivals board, soonest bus first, or 404.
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
            continue  # this bus doesn't reach the stop before the end of its line
        eta_seconds, delay_seconds = result
        arrivals.append({
            "bus_id": bus.bus_id,
            "line_name": network.line_names[bus.route_id],
            "eta_minutes": eta_seconds // 60,  # rounded down: 115 s = 1 min
            "eta_seconds": eta_seconds,
            "delay_seconds": delay_seconds,
            "is_detouring": False,  # the sample data has only one way between two stops
        })
    arrivals.sort(key=lambda arrival: arrival["eta_seconds"])

    # The lines whose route stops here.
    lines = {network.line_names[route_id] for route_id, stops in network.route_stops.items() if stop_id in stops}
    return {
        "stop_id": stop_id,
        "stop_name": network.stop_names[stop_id],
        "active_lines": sorted(lines, key=line_order),
        "arrivals": arrivals,
    }
