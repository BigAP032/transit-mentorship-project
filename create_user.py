"""Adds a login account to the users table (username, role, hashed password).

Start PostgreSQL first (docker compose up -d), then run from the project folder:
    python create_user.py

The password is typed twice and hidden while you type. Only a salted scrypt hash of it
is saved, never the password itself.
"""

from getpass import getpass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import add_user
from app.db.database import Base, engine
from app.models import User

# What to type for each role.
ROLE_CHOICES = {"1": "viewer", "2": "operator"}


# Asks for a username until it isn't empty and isn't taken yet.
def ask_username():
    while True:
        username = input("Username: ").strip()
        if not username:
            print("The username can't be empty. Try again.")
            continue
        with Session(engine) as session:
            taken = session.scalar(select(User).where(User.username == username)) is not None
        if taken:
            print(f"The username {username!r} is already taken. Try again.")
            continue
        return username


# Asks for 1 or 2 until one of them is typed, and returns the role.
def ask_role():
    while True:
        choice = input("Role (1 = viewer, 2 = operator): ").strip()
        if choice in ROLE_CHOICES:
            return ROLE_CHOICES[choice]
        print("Type 1 or 2.")


# 1. Make the users table if it doesn't exist yet (existing tables are left as they are).
Base.metadata.create_all(engine)

# 2. Ask for the account details. If the two passwords don't match, start again from the username.
while True:
    username = ask_username()
    role = ask_role()
    password = getpass("Password (hidden): ")
    if getpass("Password again (hidden): ") == password:
        break
    print("The two passwords don't match. Start again.\n")

# 3. Save it. add_user refuses a short password (and checks the rest once more).
with Session(engine) as session:
    try:
        add_user(session, username, password, role)
        print(f"Saved: {username} ({role})")
    except ValueError as problem:
        print(f"{problem}. Nothing was saved.")
