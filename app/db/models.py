"""The tables, written as Python classes (the ORM part). Fields match docs/API.md."""

from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from app.db.database import Base


# The hello world table: one row with "Hello, World!".
class Message(Base):
    __tablename__ = "messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    text: Mapped[str]


# A bus stop, a node in the graph.
class Stop(Base):
    __tablename__ = "stops"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]


# A one-way road between two stops, an edge in the graph.
# Travel time = base_time_seconds * traffic_multiplier.
class Segment(Base):
    __tablename__ = "segments"
    id: Mapped[int] = mapped_column(primary_key=True)
    from_stop_id: Mapped[int] = mapped_column(ForeignKey("stops.id"))
    to_stop_id: Mapped[int] = mapped_column(ForeignKey("stops.id"))
    base_time_seconds: Mapped[int]
    traffic_multiplier: Mapped[float] = mapped_column(default=1.0)


# A bus line, e.g. line "16".
class Route(Base):
    __tablename__ = "routes"
    id: Mapped[int] = mapped_column(primary_key=True)
    line_name: Mapped[str]


# One stop on a route. stop_order says where it comes: 1 = first stop, 2 = second, ...
class RouteStop(Base):
    __tablename__ = "route_stops"
    route_id: Mapped[int] = mapped_column(ForeignKey("routes.id"), primary_key=True)
    stop_id: Mapped[int] = mapped_column(ForeignKey("stops.id"), primary_key=True)
    stop_order: Mapped[int]
