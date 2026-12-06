"""Tests for lines 1 and 16, read from PostgreSQL (start it first: docker compose up -d)."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

import app.main  # noqa: F401  (importing it creates the tables and adds the sample data)
from app.db.database import engine
from app.models import Route, RouteStop, Segment, Stop
from app.services.routing import build_graph, shortest_path
from app.services.simulation import eta_and_delay, load_network, new_bus


def test_row_counts():
    """20 stops, 19 two-way streets = 38 segments, 2 routes with 12 stops each."""
    with Session(engine) as session:
        counts = [
            session.scalar(select(func.count()).select_from(table))
            for table in (Stop, Segment, Route, RouteStop)
        ]
    assert counts == [20, 38, 2, 24]


def test_travel_times():
    """The fastest time between two stops, added up by hand from the times in seed.py."""
    with Session(engine) as session:
        ids = {stop.name: stop.id for stop in session.scalars(select(Stop))}
        graph = build_graph(session.scalars(select(Segment)))

    def seconds(start, goal):
        return shortest_path(graph, ids[start], ids[goal])[0]

    assert seconds("kv. Yuzhen", "Trimontium") == 870  # line 1
    assert seconds("kv. Yuzhen (Last stop)", "Central Railway Station") == 900  # line 16
    assert seconds("Trimontium", "Central Railway Station") == 1290  # line 1 back, then line 16


def test_eta_on_lines_1_and_16():
    """A new bus on each line: ETA at Asen Hristoforov St, added up by hand (15 s at each stop)."""
    with Session(engine) as session:
        network = load_network(session)
        stop_id = session.scalar(select(Stop.id).where(Stop.name == "Asen Hristoforov St"))
    assert eta_and_delay(new_bus(1, 1), stop_id, network) == (255, 0)  # line 1: 15+60+15+60+15+90
    assert eta_and_delay(new_bus(2, 2), stop_id, network) == (330, 0)  # line 16: one more stop
