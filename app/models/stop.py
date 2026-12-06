"""The stops table."""

from sqlalchemy.orm import Mapped, mapped_column

from app.db.database import Base


# A bus stop, a node in the graph.
class Stop(Base):
    __tablename__ = "stops"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
