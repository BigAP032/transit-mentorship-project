"""The app: creates the tables, adds sample data, runs the simulation clock and plugs in the endpoints.

Start it from the project folder with: uvicorn app.main:app --reload
"""

import asyncio
from contextlib import asynccontextmanager, suppress

from fastapi import Depends, FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import require_login
from app.db.database import Base, engine
from app.models import Message
from app.db.seed import add_sample_data
from app.routers import buses, routes, segments, stops
from app.services import clock

# 1. Create the tables that don't exist yet (existing ones are left as they are).
Base.metadata.create_all(engine)

# 2. Sample data, only added if the table is still empty.
with Session(engine) as session:
    if session.scalar(select(Message)) is None:
        session.add(Message(text="Hello, World!"))
    add_sample_data(session)
    session.commit()


# 3. Startup and shutdown. Code before `yield` runs once when the server starts,
#    code after it once when the server stops.
@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: copy the network into memory (no buses yet) and start the clock.
    with Session(engine) as session:
        clock.start_simulation(session)
    clock_task = asyncio.create_task(clock.run_clock())

    yield  # the server runs and answers requests here

    # Shutdown: stop the clock and wait until it has really stopped.
    clock_task.cancel()
    with suppress(asyncio.CancelledError):
        await clock_task


# 4. The app, with the endpoints plugged in. require_login runs before every endpoint,
#    so each one needs a login (a new endpoint is protected without extra code).
app = FastAPI(dependencies=[Depends(require_login)], lifespan=lifespan)
app.include_router(stops.router)
app.include_router(segments.router)
app.include_router(routes.router)
app.include_router(buses.router)


# GET /api/hello reads the message from PostgreSQL.
@app.get("/api/hello")
def hello():
    with Session(engine) as session:
        message = session.scalar(select(Message))
        return {"id": message.id, "text": message.text}
