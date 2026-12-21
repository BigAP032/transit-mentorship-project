"""The stops table."""

from sqlalchemy.orm import Mapped, mapped_column

from app.db.database import Base


# A bus stop, a node in the graph.
class Stop(Base):
    __tablename__ = "stops"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    # A closed stop stays in the database and on its routes, but buses neither stop at it nor
    # drive through it. Setting it back to False opens it again.
    is_closed: Mapped[bool] = mapped_column(default=False)
