"""The /api/buses endpoints: put a bus on the road, list the buses, look at one, take one off."""

from fastapi import APIRouter, Depends, HTTPException, Response

from app.core.security import require_operator
from app.schemas.transit import NewBus
from app.services import clock

router = APIRouter()


# A bus in the shape the API sends back (see docs/API.md #17).
# AT_STOP: it stands at from_stop and drives to to_stop next. MOVING: it drives from_stop -> to_stop.
# seconds_left is the rest of the wait (AT_STOP) or of the drive (MOVING).
# towards is the last stop of the direction it drives in now.
def bus_to_dict(bus, network):
    stops = network.route_stops[(bus.route_id, bus.direction)]
    if bus.status == "AT_STOP":
        current_stop_id = stops[bus.stop_index]
        from_stop_id = current_stop_id
        to_stop_id = stops[bus.stop_index + 1]
    else:
        current_stop_id = None
        from_stop_id = bus.from_stop_id  # the stop it really left, even if a stop opened in between since
        to_stop_id = stops[bus.stop_index]
    return {
        "bus_id": bus.bus_id,
        "route_id": bus.route_id,
        "line_name": network.line_names[bus.route_id],
        "status": bus.status,
        "direction": bus.direction,
        "towards": network.stop_names[stops[-1]],
        "current_stop_id": current_stop_id,
        "from_stop_name": network.stop_names[from_stop_id],
        "to_stop_name": network.stop_names[to_stop_id],
        "seconds_left": bus.seconds_left,
        "is_detouring": bus.is_detouring,  # True while it drives a detour or stands at a stop in one
    }


# POST /api/buses: a new bus at the first stop of the route; the clock moves it from then on.
# Only an operator may do this. 201 with a Location header, or 404 if the route doesn't exist.
@router.post("/api/buses", status_code=201, dependencies=[Depends(require_operator)])
def add_bus(new: NewBus, response: Response):
    bus = clock.add_bus(new.route_id)
    if bus is None:
        raise HTTPException(status_code=404, detail=f"Route {new.route_id} not found")
    response.headers["Location"] = f"/api/buses/{bus.bus_id}"
    network, _ = clock.snapshot()
    return bus_to_dict(bus, network)


# GET /api/buses: the buses on the road right now, in bus id order.
# ?route_id=1 shows only the buses of that route ([] if it has none).
@router.get("/api/buses")
def list_buses(route_id: int | None = None):
    network, buses = clock.snapshot()
    return [
        bus_to_dict(bus, network)
        for bus in sorted(buses, key=lambda bus: bus.bus_id)
        if route_id is None or bus.route_id == route_id
    ]


# DELETE /api/buses/{bus_id}: take a bus off the road. 204 with no body, or 404.
@router.delete("/api/buses/{bus_id}", status_code=204, dependencies=[Depends(require_operator)])
def delete_bus(bus_id: int):
    if not clock.remove_bus(bus_id):
        raise HTTPException(status_code=404, detail=f"Bus {bus_id} not found")


# GET /api/buses/{bus_id}: one bus as it is right now, or 404.
@router.get("/api/buses/{bus_id}")
def get_bus(bus_id: int):
    network, buses = clock.snapshot()
    for bus in buses:
        if bus.bus_id == bus_id:
            return bus_to_dict(bus, network)
    raise HTTPException(status_code=404, detail=f"Bus {bus_id} not found")
