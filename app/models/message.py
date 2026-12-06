"""The messages table."""

from sqlalchemy.orm import Mapped, mapped_column

from app.db.database import Base


# The hello world table: one row with "Hello, World!".
class Message(Base):
    __tablename__ = "messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    text: Mapped[str]
