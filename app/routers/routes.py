"""The /api/routes endpoints: the bus lines and their stops in driving order."""

from fastapi import APIRouter, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.database import engine
from app.models import Route, RouteStop, Stop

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


# GET /api/routes/{route_id}: one route with the stops of each direction in driving order, or 404.
# direction 1 = the way there, -1 = the way back; towards = the last stop of that direction.
@router.get("/api/routes/{route_id}")
def get_route(route_id: int):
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
                {"direction": direction, "towards": stops[-1]["stop_name"], "stops": stops}
                for direction, stops in stops_by_direction.items()
            ],
        }
