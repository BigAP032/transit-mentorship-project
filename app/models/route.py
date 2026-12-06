"""The routes table."""

from sqlalchemy.orm import Mapped, mapped_column

from app.db.database import Base


# A bus line, e.g. line "16".
class Route(Base):
    __tablename__ = "routes"
    id: Mapped[int] = mapped_column(primary_key=True)
    line_name: Mapped[str]
