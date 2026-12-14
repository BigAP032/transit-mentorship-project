"""The users table: who may log in, and what they may do."""

from sqlalchemy import CheckConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.database import Base


# A login account. The password itself is never stored, only a salted scrypt hash of it
# (see app/core/security.py). Add users with: python create_user.py
class User(Base):
    __tablename__ = "users"
    # The database itself refuses any role other than these two.
    __table_args__ = (CheckConstraint("role IN ('viewer', 'operator')", name="valid_role"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(unique=True)  # no two users with the same name
    salt: Mapped[bytes]  # 16 random bytes, different for every user
    password_hash: Mapped[bytes]  # scrypt(password, salt)
    role: Mapped[str]  # "viewer" = may read, "operator" = may also change data
