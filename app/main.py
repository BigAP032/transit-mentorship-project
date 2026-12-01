"""The app: creates the tables, adds sample data and plugs in the endpoints.

Start it from the project folder with: uvicorn app.main:app --reload
"""

from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.database import Base, engine
from app.db.models import Message, Stop
from app.routers import stops

# 1. Create the tables that don't exist yet (existing ones are left as they are).
Base.metadata.create_all(engine)

# 2. Sample data, only added if the table is still empty.
with Session(engine) as session:
    if session.scalar(select(Message)) is None:
        session.add(Message(text="Hello, World!"))
    if session.scalar(select(Stop)) is None:
        session.add_all([
            Stop(name="Central Railway Station"),
            Stop(name="Tsar Simeon Garden"),
            Stop(name="Central Square"),
        ])
    session.commit()

# 3. The app, with the stops endpoints plugged in.
app = FastAPI()
app.include_router(stops.router)


# GET /api/hello reads the message from PostgreSQL.
@app.get("/api/hello")
def hello():
    with Session(engine) as session:
        message = session.scalar(select(Message))
        return {"id": message.id, "text": message.text}
