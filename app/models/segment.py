"""The segments table."""

from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from app.db.database import Base


# A one-way road between two stops, an edge in the graph.
# Travel time = base_time_seconds * traffic_multiplier.
class Segment(Base):
    __tablename__ = "segments"
    id: Mapped[int] = mapped_column(primary_key=True)
    from_stop_id: Mapped[int] = mapped_column(ForeignKey("stops.id"))
    to_stop_id: Mapped[int] = mapped_column(ForeignKey("stops.id"))
    base_time_seconds: Mapped[int]
    traffic_multiplier: Mapped[float] = mapped_column(default=1.0)
    # A closed segment (street) stays in the database, but no bus drives on it until it is opened again.
    is_closed: Mapped[bool] = mapped_column(default=False)
