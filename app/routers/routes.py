"""The /api/routes endpoints: the bus lines and their stops in driving order."""

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.security import require_operator
from app.db.database import engine
from app.models import Route, RouteStop, Segment, Stop
from app.schemas.transit import NewRoute
from app.services import clock

router = APIRouter()


# GET /api/routes: list all routes, with how many different stops each one has (both directions,
# an end stop counted once).
@router.get("/api/routes")
def list_routes():
    with Session(engine) as session:
        result = []
        for route in session.scalars(select(Route).order_by(Route.id)).all():
            count = select(func.count(func.distinct(RouteStop.stop_id))).where(RouteStop.route_id == route.id)
            result.append({
                "route_id": route.id,
                "line_name": route.line_name,
                "total_stops": session.scalar(count),
            })
        return result


# One stop as {"stop_id": ..., "stop_name": ...}, for the detours below.
def stop_ref(stop_id, network):
    return {"stop_id": stop_id, "stop_name": network.stop_names[stop_id]}


# One detour of a line as JSON: the fields for programs, and the same as one sentence for people,
# e.g. "Detour from kv. Yuzhen to CDG Valentina through stop Poshtata".
def detour_to_dict(detour, network):
    through = [network.stop_names[stop_id] for stop_id in detour.through_stop_ids]
    message = f"Detour from {network.stop_names[detour.from_stop_id]} to {network.stop_names[detour.to_stop_id]}"
    if len(through) == 1:
        message += f" through stop {through[0]}"
    elif through:
        message += " through stops " + ", ".join(through)
    return {
        "from_stop": stop_ref(detour.from_stop_id, network),
        "to_stop": stop_ref(detour.to_stop_id, network),
        "closed_stops": [stop_ref(stop_id, network) for stop_id in detour.closed_stop_ids],
        "through_stops": [stop_ref(stop_id, network) for stop_id in detour.through_stop_ids],
        "message": message,
    }


# GET /api/routes/{route_id}: one route with the stops of each direction in driving order, or 404.
# direction 1 = the way there, -1 = the way back; towards = the last stop of that direction.
# detours = where the line can't drive its own road right now (empty if nothing on it is closed).
@router.get("/api/routes/{route_id}")
def get_route(route_id: int):
    network, _ = clock.snapshot()
    with Session(engine) as session:
        route = session.get(Route, route_id)
        if route is None:
            raise HTTPException(status_code=404, detail=f"Route {route_id} not found")
        # The join puts each stop of the route next to the stop's name.
        rows = session.execute(
            select(RouteStop.direction, RouteStop.stop_order, Stop.id, Stop.name, Stop.is_closed)
            .join(Stop, Stop.id == RouteStop.stop_id)
            .where(RouteStop.route_id == route_id)
            .order_by(RouteStop.direction.desc(), RouteStop.stop_order)  # 1 (there) before -1 (back)
        )
        # Put the stops of each direction in their own list.
        stops_by_direction = {}
        for direction, stop_order, stop_id, stop_name, is_closed in rows:
            # A closed stop is still listed (it is remembered), with is_closed: true.
            stops_by_direction.setdefault(direction, []).append(
                {"stop_order": stop_order, "stop_id": stop_id, "stop_name": stop_name, "is_closed": is_closed}
            )
        return {
            "route_id": route.id,
            "line_name": route.line_name,
            "directions": [
                {
                    "direction": direction,
                    "towards": stops[-1]["stop_name"],
                    "stops": stops,
                    "detours": [detour_to_dict(detour, network) for detour in network.detours.get((route_id, direction), [])],
                }
                for direction, stops in stops_by_direction.items()
            ],
        }


# POST /api/routes: add a bus line. Only an operator may do this. 201 with a Location header and
# the route in the same shape as GET /api/routes/{route_id}. 404 if a stop doesn't exist.
# 409 (nothing is saved) if there is no segment from one of its stops to the next (a line drives
# its own road; a detour is only for when something on it is closed), or an end stop is closed.
@router.post("/api/routes", status_code=201, dependencies=[Depends(require_operator)])
def add_route(new: NewRoute, response: Response):
    with Session(engine) as session:
        for stop_id in dict.fromkeys(new.stops_there + new.stops_back):  # each stop once, in order
            if session.get(Stop, stop_id) is None:
                raise HTTPException(status_code=404, detail=f"Stop {stop_id} not found")
        for stop_ids in (new.stops_there, new.stops_back):
            for from_id, to_id in zip(stop_ids, stop_ids[1:]):
                road = select(Segment.id).where(Segment.from_stop_id == from_id, Segment.to_stop_id == to_id)
                if session.scalars(road).first() is None:
                    names = f"{session.get(Stop, from_id).name} ({from_id}) to {session.get(Stop, to_id).name} ({to_id})"
                    raise HTTPException(status_code=409, detail=f"Not saved, because there is no segment from {names}")
        route = Route(line_name=new.line_name)
        session.add(route)
        session.flush()  # gives the route its id, used by the route stops below
        for direction, stop_ids in ((1, new.stops_there), (-1, new.stops_back)):
            for order, stop_id in enumerate(stop_ids, start=1):
                session.add(RouteStop(route_id=route.id, direction=direction, stop_id=stop_id, stop_order=order))
        problem = clock.save_change(session)
        if problem is not None:
            raise HTTPException(status_code=409, detail=f"Not saved, because {problem}")
        response.headers["Location"] = f"/api/routes/{route.id}"
        return get_route(route.id)


# DELETE /api/routes/{route_id}: delete a bus line and its list of stops (the stops themselves
# stay). Only an operator may do this. 204 with no body, or 404.
# 409 while a bus still drives the line: take its buses off the road first (DELETE /api/buses/{id}).
@router.delete("/api/routes/{route_id}", status_code=204, dependencies=[Depends(require_operator)])
def delete_route(route_id: int):
    with Session(engine) as session:
        route = session.get(Route, route_id)
        if route is None:
            raise HTTPException(status_code=404, detail=f"Route {route_id} not found")
        session.execute(delete(RouteStop).where(RouteStop.route_id == route_id))
        session.delete(route)
        # save_change() refuses while a bus drives the line; once it has passed, the running
        # simulation no longer knows the route, so a new bus can't be put on it either.
        problem = clock.save_change(session)
        if problem is not None:
            raise HTTPException(status_code=409, detail=f"Not deleted, because {problem}")
