"""The route_stops table."""

from sqlalchemy import CheckConstraint, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from app.db.database import Base


# One stop on a route, in one direction. direction 1 = the way there, -1 = the way back.
# stop_order says where it comes in that direction: 1 = first stop, 2 = second, ...
class RouteStop(Base):
    __tablename__ = "route_stops"
    # The database itself refuses any direction other than these two.
    __table_args__ = (CheckConstraint("direction IN (1, -1)", name="valid_direction"),)

    route_id: Mapped[int] = mapped_column(ForeignKey("routes.id"), primary_key=True)
    direction: Mapped[int] = mapped_column(primary_key=True)
    stop_id: Mapped[int] = mapped_column(ForeignKey("stops.id"), primary_key=True)
    stop_order: Mapped[int]
