"""The /api/stops endpoints."""

from fastapi import APIRouter
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.database import engine
from app.db.models import Stop

router = APIRouter()


# GET /api/stops: list all stops, in id order.
@router.get("/api/stops")
def list_stops():
    with Session(engine) as session:
        stops = session.scalars(select(Stop).order_by(Stop.id))
        return [{"id": stop.id, "name": stop.name} for stop in stops]
