"""Adds a login account to the users table (username, role, hashed password).

Start PostgreSQL first (docker compose up -d), then run from the project folder:
    python create_user.py

The password is typed twice and hidden while you type. Only a salted scrypt hash of it
is saved, never the password itself.
"""

from getpass import getpass

from sqlalchemy.orm import Session

from app.core.security import ROLES, add_user
from app.db.database import Base, engine

# 1. Make the users table if it doesn't exist yet (existing tables are left as they are).
Base.metadata.create_all(engine)

# 2. Ask for the account details.
username = input("Username: ").strip()
role = input(f"Role ({' or '.join(ROLES)}): ").strip()
password = getpass("Password (hidden): ")

if getpass("Password again (hidden): ") != password:
    print("The two passwords don't match. Nothing was saved.")
else:
    # 3. Save it. add_user refuses an empty or taken username, a short password or a wrong role.
    with Session(engine) as session:
        try:
            add_user(session, username, password, role)
            print(f"Saved: {username} ({role})")
        except ValueError as problem:
            print(f"{problem}. Nothing was saved.")
