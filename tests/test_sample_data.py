"""Tests for lines 1 and 16, read from PostgreSQL (start it first: docker compose up -d)."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

import app.main  # noqa: F401  (importing it creates the tables and adds the sample data)
from app.db.database import engine
from app.models import Route, RouteStop, Segment, Stop
from app.services.routing import build_graph, shortest_path
from app.services.simulation import eta_and_delay, load_network, new_bus


def test_row_counts():
    """20 stops there + 17 "(opposite)" twins = 37 stops; 19 one-way segments there + 20 back = 39
    (line 1 ends back at kv. Yuzhen, line 16 at kv. Yuzhen (opposite), so one more segment back);
    2 routes with 12 stops in each direction = 48 route stops."""
    with Session(engine) as session:
        counts = [
            session.scalar(select(func.count()).select_from(table))
            for table in (Stop, Segment, Route, RouteStop)
        ]
    assert counts == [37, 39, 2, 48]


def test_travel_times():
    """The fastest time between two stops, added up by hand from the times in seed.py."""
    with Session(engine) as session:
        ids = {stop.name: stop.id for stop in session.scalars(select(Stop))}
        graph = build_graph(session.scalars(select(Segment)))

    def seconds(start, goal):
        return shortest_path(graph, ids[start], ids[goal])[0]

    assert seconds("kv. Yuzhen", "Trimontium") == 870  # line 1 there
    assert seconds("Trimontium", "kv. Yuzhen") == 870  # line 1 back, on the other side: same streets
    assert seconds("kv. Yuzhen (Last stop)", "Central Railway Station") == 900  # line 16
    # Line 1 back to kv. Yuzhen (870), then line 16 from kv. Yuzhen (900 - 60): the other side of the
    # street only meets the way there at the end stops.
    assert seconds("Trimontium", "Central Railway Station") == 1710


def test_eta_on_lines_1_and_16():
    """A new bus on each line: ETA at Asen Hristoforov St, added up by hand (15 s at each stop)."""
    with Session(engine) as session:
        network = load_network(session)
        stop_id = session.scalar(select(Stop.id).where(Stop.name == "Asen Hristoforov St"))
    assert eta_and_delay(new_bus(1, 1), stop_id, network) == (255, 0)  # line 1: 15+60+15+60+15+90
    assert eta_and_delay(new_bus(2, 2), stop_id, network) == (330, 0)  # line 16: one more stop


def test_end_stops_join_the_two_directions():
    """The way back starts where the way there ends, and ends where it starts. Every stop in the
    middle of the way back is an "(opposite)" twin, never a stop of the way there."""
    with Session(engine) as session:
        network = load_network(session)
    for route_id in network.line_names:
        there = network.route_stops[(route_id, 1)]
        back = network.route_stops[(route_id, -1)]
        assert (back[0], back[-1]) == (there[-1], there[0])
        for stop_id in back[1:-1]:
            assert network.stop_names[stop_id].endswith(" (opposite)")
            assert stop_id not in there
