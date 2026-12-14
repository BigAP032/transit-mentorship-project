"""The connection to PostgreSQL. Every table in app/models/ uses this one engine and Base."""

import os

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase

from load_env import load_env

# Connect to PostgreSQL. The password comes from .env, so it's not in the code. The password is for the database connection.
load_env()
engine = create_engine(
    f"postgresql+psycopg://hello:{os.environ['POSTGRES_PASSWORD']}@127.0.0.1:5433/hello"
)


# The parent class of every table. It keeps the list of tables that create_all() makes.
class Base(DeclarativeBase):
    pass
