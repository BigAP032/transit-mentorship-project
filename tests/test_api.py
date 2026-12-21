"""Tests for the API. Run from the project folder with: pytest

PostgreSQL must be running first: docker compose up -d
"""

import secrets
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import config, security
from app.core.security import add_user, check_password, hash_password
from app.db.database import engine
from app.main import app
from app.models import Route, RouteStop, Segment, Stop, User
from app.services import clock

# TestClient calls the API directly, without starting a real server.
client = TestClient(app)

# Two test users with random names and passwords: made before the first test, deleted after the last.
VIEWER = ("test-viewer-" + secrets.token_hex(4), secrets.token_urlsafe(16))
OPERATOR = ("test-operator-" + secrets.token_hex(4), secrets.token_urlsafe(16))


def setup_module():
    """Runs once before the tests in this file: adds the two test users."""
    with Session(engine) as session:
        add_user(session, VIEWER[0], VIEWER[1], "viewer")
        add_user(session, OPERATOR[0], OPERATOR[1], "operator")


def teardown_module():
    """Runs once after the tests in this file: deletes the two test users again."""
    with Session(engine) as session:
        session.execute(delete(User).where(User.username.in_([VIEWER[0], OPERATOR[0]])))
        session.commit()


def test_hello_returns_hello_world():
    """GET /api/hello answers 200 OK with the message read from PostgreSQL."""
    response = client.get("/api/hello", auth=VIEWER)
    assert response.status_code == 200
    assert response.json()["text"] == "Hello, World!"


def test_list_stops_returns_sample_stops():
    """GET /api/stops answers 200 OK with the 37 sample stops, in id order: the 20 stops of the
    way there first, then the 17 "(opposite)" stops of the way back."""
    response = client.get("/api/stops", auth=VIEWER)
    assert response.status_code == 200
    stops = response.json()
    assert [stop["id"] for stop in stops] == list(range(1, 38))
    assert stops[0]["name"] == "kv. Yuzhen"
    assert stops[19]["name"] == "Central Railway Station"
    assert stops[20]["name"] == "Baykal (opposite)"
    assert stops[36]["name"] == "kv. Yuzhen (opposite)"


def test_list_segments():
    """GET /api/segments answers 200 OK with the 39 sample segments, in id order."""
    response = client.get("/api/segments", auth=VIEWER)
    assert response.status_code == 200
    segments = response.json()
    assert len(segments) == 39
    assert segments[0] == {  # kv. Yuzhen -> Yuzhen Polah
        "id": 1, "from_stop_id": 1, "to_stop_id": 2, "base_time_seconds": 60,
        "traffic_multiplier": 1.0, "current_traversal_seconds": 60, "is_closed": False,
    }


def test_get_one_segment():
    """GET /api/segments/3 is CDG Valentina (3) -> Asen Hristoforov St (4); an unknown id is 404."""
    response = client.get("/api/segments/3", auth=VIEWER)
    assert response.status_code == 200
    assert (response.json()["from_stop_id"], response.json()["to_stop_id"]) == (3, 4)
    response = client.get("/api/segments/999", auth=VIEWER)
    assert response.status_code == 404
    assert response.json() == {"detail": "Segment 999 not found"}


def test_patch_adds_a_traffic_jam():
    """PATCH changes the traffic: 90 s x 2.5 = 225 s. The test sets it back to 1.0 at the end."""
    try:
        response = client.patch("/api/segments/3", json={"traffic_multiplier": 2.5}, auth=OPERATOR)
        assert response.status_code == 200
        assert response.json()["traffic_multiplier"] == 2.5
        assert response.json()["current_traversal_seconds"] == 225
        # Saved in PostgreSQL: a new request reads the new value.
        assert client.get("/api/segments/3", auth=VIEWER).json()["traffic_multiplier"] == 2.5
    finally:
        client.patch("/api/segments/3", json={"traffic_multiplier": 1.0}, auth=OPERATOR)


def test_patch_refuses_wrong_values():
    """Traffic must be 0.1-20.0 (else 422), and the segment must exist (else 404)."""
    assert client.patch("/api/segments/3", json={"traffic_multiplier": 0}, auth=OPERATOR).status_code == 422
    assert client.patch("/api/segments/3", json={"traffic_multiplier": 25}, auth=OPERATOR).status_code == 422
    assert client.patch("/api/segments/999", json={"traffic_multiplier": 2}, auth=OPERATOR).status_code == 404


def test_patch_needs_a_login():
    """No login, a wrong password or an unknown user is 401 with WWW-Authenticate: Basic."""
    no_login = client.patch("/api/segments/3", json={"traffic_multiplier": 2.5})
    assert no_login.status_code == 401
    assert no_login.headers["WWW-Authenticate"] == "Basic"
    wrong_password = client.patch(
        "/api/segments/3", json={"traffic_multiplier": 2.5}, auth=(OPERATOR[0], OPERATOR[1] + "x")
    )
    assert wrong_password.status_code == 401
    assert wrong_password.json() == {"detail": "Wrong username or password"}
    unknown_user = client.patch(
        "/api/segments/3", json={"traffic_multiplier": 2.5}, auth=(OPERATOR[0] + "x", OPERATOR[1])
    )
    assert unknown_user.status_code == 401
    assert unknown_user.json() == {"detail": "Wrong username or password"}  # same answer
    assert client.get("/api/segments/3", auth=VIEWER).json()["traffic_multiplier"] == 1.0  # not changed


def test_viewer_may_not_change_data():
    """A viewer's login is right but not enough to change data: 403, and nothing changes."""
    response = client.patch("/api/segments/3", json={"traffic_multiplier": 2.5}, auth=VIEWER)
    assert response.status_code == 403
    assert response.json() == {"detail": "Only an operator may do this"}
    assert client.get("/api/segments/3", auth=VIEWER).json()["traffic_multiplier"] == 1.0


def test_every_endpoint_needs_a_login():
    """Without a login every endpoint is 401; with a viewer's or an operator's login it's 200."""
    paths = ["/api/hello", "/api/stops", "/api/segments", "/api/segments/3", "/api/routes", "/api/routes/2"]
    for path in paths:
        assert client.get(path).status_code == 401
        assert client.get(path, auth=VIEWER).status_code == 200
        assert client.get(path, auth=OPERATOR).status_code == 200


def test_empty_login_is_refused():
    """An empty username and password is 401, not let in."""
    assert client.get("/api/stops", auth=("", "")).status_code == 401


def test_password_is_stored_as_a_salted_hash():
    """The users table has a 16-byte salt and a 64-byte hash, never the password itself."""
    with Session(engine) as session:
        user = session.scalar(select(User).where(User.username == VIEWER[0]))
    assert len(user.salt) == 16
    assert len(user.password_hash) == 64
    assert VIEWER[1].encode("utf-8") not in user.password_hash
    assert check_password(VIEWER[1], user.salt, user.password_hash) is True
    assert check_password(VIEWER[1] + "x", user.salt, user.password_hash) is False


def test_same_password_gives_different_hashes():
    """Two users with the same password get different hashes, because their salts differ."""
    first = hash_password("same-password", secrets.token_bytes(16))
    second = hash_password("same-password", secrets.token_bytes(16))
    assert first != second


def test_add_user_refuses_bad_input():
    """add_user refuses a taken or empty username, a short password and an unknown role."""
    with Session(engine) as session:
        with pytest.raises(ValueError, match="already taken"):
            add_user(session, VIEWER[0], "long-enough-1", "viewer")
        with pytest.raises(ValueError, match="can't be empty"):
            add_user(session, "  ", "long-enough-1", "viewer")
        with pytest.raises(ValueError, match="at least 8"):
            add_user(session, "new-user-x", "short", "viewer")
        with pytest.raises(ValueError, match="role must be"):
            add_user(session, "new-user-x", "long-enough-1", "admin")


def test_database_refuses_an_unknown_role():
    """Even without add_user, the database itself refuses a role other than viewer or operator."""
    with Session(engine) as session:
        session.add(User(username="bad-role-" + secrets.token_hex(4), salt=b"s", password_hash=b"h", role="admin"))
        with pytest.raises(IntegrityError):
            session.commit()


def test_password_is_checked_once_per_request(monkeypatch):
    """require_operator reuses require_login's result, so a PATCH hashes the password once (~0.2 s), not twice."""
    calls = []
    real_hash_password = security.hash_password

    def counting_hash_password(password, salt):
        calls.append(1)
        return real_hash_password(password, salt)

    monkeypatch.setattr(security, "hash_password", counting_hash_password)
    try:
        response = client.patch("/api/segments/3", json={"traffic_multiplier": 1.0}, auth=OPERATOR)
        assert response.status_code == 200
        assert len(calls) == 1
    finally:
        monkeypatch.undo()


def test_list_routes():
    """GET /api/routes answers 200 OK with lines 1 and 16: 12 stops there + 12 back - the 2 end
    stops they share = 22 different stops each."""
    response = client.get("/api/routes", auth=VIEWER)
    assert response.status_code == 200
    assert response.json() == [
        {"route_id": 1, "line_name": "1", "total_stops": 22},
        {"route_id": 2, "line_name": "16", "total_stops": 22},
    ]


def test_get_one_route():
    """GET /api/routes/2 is line 16: 12 stops there, then 12 back on the other side of the street,
    each in driving order; an unknown id is 404."""
    response = client.get("/api/routes/2", auth=VIEWER)
    assert response.status_code == 200
    route = response.json()
    assert (route["route_id"], route["line_name"]) == (2, "16")
    there, back = route["directions"]
    assert (there["direction"], there["towards"], len(there["stops"])) == (1, "Central Railway Station", 12)
    assert there["stops"][:3] == [  # the same as the example in docs/API.md
        {"stop_order": 1, "stop_id": 13, "stop_name": "kv. Yuzhen (Last stop)"},
        {"stop_order": 2, "stop_id": 1, "stop_name": "kv. Yuzhen"},
        {"stop_order": 3, "stop_id": 2, "stop_name": "Yuzhen Polah"},
    ]
    assert (back["direction"], back["towards"], len(back["stops"])) == (-1, "kv. Yuzhen (Last stop)", 12)
    assert back["stops"][:2] == [
        {"stop_order": 1, "stop_id": 20, "stop_name": "Central Railway Station"},
        {"stop_order": 2, "stop_id": 31, "stop_name": "Stomatologichen Fakultet (opposite)"},
    ]
    assert client.get("/api/routes/99", auth=VIEWER).status_code == 404


# ---- The running simulation. "with TestClient(app) as live" runs the lifespan, so the clock ticks.

ASEN_HRISTOFOROV = 4  # a stop on both lines (stop ids from app/db/seed.py)
FROZEN = 0.001  # speed for tests that need exact numbers: one tick every 1000 s, so none happens


def wait_until(check, seconds=3.0):
    """Asks check() again and again until it's True, for at most `seconds`. Returns the last answer."""
    end = time.monotonic() + seconds
    while not check() and time.monotonic() < end:
        time.sleep(0.05)
    return check()


def test_read_speed(monkeypatch):
    """SIMULATION_SPEED: a number above 0 up to 100, 1 if missing; anything else is refused."""
    monkeypatch.delenv("SIMULATION_SPEED", raising=False)
    assert config.read_speed() == 1
    for text, speed in [("1", 1), ("10", 10), ("0.5", 0.5), ("100", 100)]:
        monkeypatch.setenv("SIMULATION_SPEED", text)
        assert config.read_speed() == speed
    for text in ["0", "-1", "101", "abc", "", "nan", "inf"]:
        monkeypatch.setenv("SIMULATION_SPEED", text)
        with pytest.raises(ValueError, match="SIMULATION_SPEED"):
            config.read_speed()


def test_simulation_starts_with_no_buses(monkeypatch):
    """After the server starts, the arrivals board is empty until a bus is posted."""
    monkeypatch.setattr(clock, "SIMULATION_SPEED", FROZEN)
    with TestClient(app) as live:
        response = live.get(f"/api/stops/{ASEN_HRISTOFOROV}", auth=VIEWER)
        assert response.status_code == 200
        assert response.json() == {
            "stop_id": 4, "stop_name": "Asen Hristoforov St", "active_lines": ["1", "16"], "arrivals": [],
        }
        assert live.get("/api/stops/999", auth=VIEWER).status_code == 404


def test_post_buses_and_see_them_on_the_board(monkeypatch):
    """Two posted buses show up on the board with the ETAs from run_simulation.py, soonest first.

    Line 16 is posted first (bus 1, 330 s) and line 1 second (bus 2, 255 s), so the board
    only shows bus 2 first if it really sorts by ETA.
    """
    monkeypatch.setattr(clock, "SIMULATION_SPEED", FROZEN)
    with TestClient(app) as live:
        first = live.post("/api/buses", json={"route_id": 2}, auth=OPERATOR)
        assert first.status_code == 201
        assert first.headers["Location"] == "/api/buses/1"
        second = live.post("/api/buses", json={"route_id": 1}, auth=OPERATOR)
        assert second.headers["Location"] == "/api/buses/2"
        assert second.json() == {
            "bus_id": 2, "route_id": 1, "line_name": "1", "status": "AT_STOP", "direction": 1,
            "towards": "Trimontium", "current_stop_id": 1, "from_stop_name": "kv. Yuzhen",
            "to_stop_name": "Yuzhen Polah", "seconds_left": 15,
        }

        board = live.get(f"/api/stops/{ASEN_HRISTOFOROV}", auth=VIEWER).json()
        assert board["arrivals"] == [  # soonest first
            {"bus_id": 2, "line_name": "1", "direction": 1, "towards": "Trimontium", "eta_minutes": 4,
             "eta_seconds": 255, "delay_seconds": 0, "is_detouring": False},
            {"bus_id": 1, "line_name": "16", "direction": 1, "towards": "Central Railway Station",
             "eta_minutes": 5, "eta_seconds": 330, "delay_seconds": 0, "is_detouring": False},
        ]
        # GET /api/buses/{id} answers the same bus the POST made.
        assert live.get("/api/buses/2", auth=VIEWER).json() == second.json()
        assert live.get("/api/buses/99", auth=VIEWER).status_code == 404


def test_board_shows_only_the_next_bus_of_each_line(monkeypatch):
    """Two buses on line 1 and one on line 16: the board has one row per line, like a real stop."""
    monkeypatch.setattr(clock, "SIMULATION_SPEED", FROZEN)
    with TestClient(app) as live:
        for route_id in (1, 1, 2):
            assert live.post("/api/buses", json={"route_id": route_id}, auth=OPERATOR).status_code == 201
        arrivals = live.get(f"/api/stops/{ASEN_HRISTOFOROV}", auth=VIEWER).json()["arrivals"]
        assert [(arrival["line_name"], arrival["eta_seconds"]) for arrival in arrivals] == [("1", 255), ("16", 330)]


def test_board_at_the_end_and_on_the_way_back(monkeypatch):
    """A new line 1 bus reaches Trimontium (12) at 1035 s and leaves it towards kv. Yuzhen; it reaches
    Baykal (opposite) (21) at 1035 + 60 rest + 90 = 1185 s. It stands at kv. Yuzhen (1) now: ETA 0."""
    monkeypatch.setattr(clock, "SIMULATION_SPEED", FROZEN)
    with TestClient(app) as live:
        live.post("/api/buses", json={"route_id": 1}, auth=OPERATOR)

        def next_bus(stop_id):
            arrival = live.get(f"/api/stops/{stop_id}", auth=VIEWER).json()["arrivals"][0]
            return arrival["eta_seconds"], arrival["direction"], arrival["towards"]

        assert next_bus(1) == (0, 1, "Trimontium")
        assert next_bus(12) == (1035, -1, "kv. Yuzhen")
        assert next_bus(21) == (1185, -1, "kv. Yuzhen")
        assert live.get("/api/stops/13", auth=VIEWER).json()["arrivals"] == []  # line 16 only


def test_post_bus_needs_an_operator(monkeypatch):
    """No login is 401, a viewer 403, an unknown route 404, a wrong body 422; no bus is added."""
    monkeypatch.setattr(clock, "SIMULATION_SPEED", FROZEN)
    with TestClient(app) as live:
        assert live.post("/api/buses", json={"route_id": 1}).status_code == 401
        assert live.post("/api/buses", json={"route_id": 1}, auth=VIEWER).status_code == 403
        not_found = live.post("/api/buses", json={"route_id": 99}, auth=OPERATOR)
        assert not_found.status_code == 404
        assert not_found.json() == {"detail": "Route 99 not found"}
        assert live.post("/api/buses", json={"route_id": "x"}, auth=OPERATOR).status_code == 422
        assert live.get("/api/buses/1", auth=VIEWER).status_code == 404  # still no bus


def has_moved(live, posted):
    """True if bus 1 is no longer as it was when it was posted (the clock has moved it)."""
    return live.get("/api/buses/1", auth=VIEWER).json() != posted


def test_clock_moves_the_buses(monkeypatch):
    """At speed 100 the clock moves a posted bus within a few real seconds.

    Only "it changed" is checked: each request takes ~0.25 s (the password hash), which is
    ~25 ticks at speed 100, so the exact place depends on timing.
    """
    monkeypatch.setattr(clock, "SIMULATION_SPEED", 100)
    with TestClient(app) as live:
        posted = live.post("/api/buses", json={"route_id": 1}, auth=OPERATOR).json()
        assert posted["seconds_left"] == 15
        assert wait_until(lambda: has_moved(live, posted))


def test_clock_survives_a_failing_tick(monkeypatch):
    """If one tick throws an error, the clock logs it and keeps going."""
    monkeypatch.setattr(clock, "SIMULATION_SPEED", 100)
    real_step = clock.step
    failures = []

    def step_that_fails_once(buses, network):
        if not failures:
            failures.append(1)
            raise RuntimeError("a broken tick, on purpose")
        return real_step(buses, network)

    monkeypatch.setattr(clock, "step", step_that_fails_once)
    with TestClient(app) as live:
        posted = live.post("/api/buses", json={"route_id": 1}, auth=OPERATOR).json()
        assert wait_until(lambda: has_moved(live, posted))
    assert failures == [1]  # it really failed once


def test_traffic_jam_reaches_the_running_buses(monkeypatch):
    """A PATCH changes the ETA of a running bus at once: segment 3 (90 s) x2.5 adds 135 s (ETA 390, delay 135)."""
    monkeypatch.setattr(clock, "SIMULATION_SPEED", FROZEN)
    with TestClient(app) as live:
        live.post("/api/buses", json={"route_id": 1}, auth=OPERATOR)
        try:
            live.patch("/api/segments/3", json={"traffic_multiplier": 2.5}, auth=OPERATOR)
            arrival = live.get(f"/api/stops/{ASEN_HRISTOFOROV}", auth=VIEWER).json()["arrivals"][0]
            assert (arrival["eta_seconds"], arrival["delay_seconds"]) == (390, 135)
        finally:
            live.patch("/api/segments/3", json={"traffic_multiplier": 1.0}, auth=OPERATOR)
        arrival = live.get(f"/api/stops/{ASEN_HRISTOFOROV}", auth=VIEWER).json()["arrivals"][0]
        assert (arrival["eta_seconds"], arrival["delay_seconds"]) == (255, 0)  # back to normal


def test_list_buses_and_filter_by_route(monkeypatch):
    """GET /api/buses lists every bus in id order; ?route_id= shows one line; a line with no buses is []."""
    monkeypatch.setattr(clock, "SIMULATION_SPEED", FROZEN)
    with TestClient(app) as live:
        assert live.get("/api/buses", auth=VIEWER).json() == []  # no buses at the start
        for route_id in (1, 2, 1):
            live.post("/api/buses", json={"route_id": route_id}, auth=OPERATOR)
        all_buses = live.get("/api/buses", auth=VIEWER).json()
        assert [(bus["bus_id"], bus["line_name"]) for bus in all_buses] == [(1, "1"), (2, "16"), (3, "1")]
        assert all_buses[1] == live.get("/api/buses/2", auth=VIEWER).json()  # same shape as one bus
        line_1 = live.get("/api/buses?route_id=1", auth=VIEWER).json()
        assert [bus["bus_id"] for bus in line_1] == [1, 3]
        assert live.get("/api/buses?route_id=99", auth=VIEWER).json() == []
        assert live.get("/api/buses?route_id=x", auth=VIEWER).status_code == 422


def test_delete_a_bus(monkeypatch):
    """DELETE /api/buses/{id} takes the bus off the road: 204 with no body, then it's gone (404);
    the other bus stays. A viewer gets 403, an unknown bus 404."""
    monkeypatch.setattr(clock, "SIMULATION_SPEED", FROZEN)
    with TestClient(app) as live:
        live.post("/api/buses", json={"route_id": 1}, auth=OPERATOR)
        live.post("/api/buses", json={"route_id": 2}, auth=OPERATOR)
        assert live.delete("/api/buses/1").status_code == 401
        assert live.delete("/api/buses/1", auth=VIEWER).status_code == 403
        response = live.delete("/api/buses/1", auth=OPERATOR)
        assert response.status_code == 204
        assert response.content == b""
        assert live.get("/api/buses/1", auth=VIEWER).status_code == 404
        assert [bus["bus_id"] for bus in live.get("/api/buses", auth=VIEWER).json()] == [2]
        again = live.delete("/api/buses/1", auth=OPERATOR)
        assert again.status_code == 404
        assert again.json() == {"detail": "Bus 1 not found"}
        # The board no longer shows the deleted bus.
        arrivals = live.get(f"/api/stops/{ASEN_HRISTOFOROV}", auth=VIEWER).json()["arrivals"]
        assert [arrival["bus_id"] for arrival in arrivals] == [2]


# ---- Building the network. Each test deletes what it added (in a finally block, so also when it
# fails), so the sample data is the same for every test.

def delete_rows(route_ids=(), segment_ids=(), stop_ids=()):
    """Deletes rows a test added, straight in the database, and gives the clock the network again.
    Route stops and segments go first, because they point to routes and stops."""
    with Session(engine) as session:
        session.execute(delete(RouteStop).where(RouteStop.route_id.in_(route_ids)))
        session.execute(delete(Route).where(Route.id.in_(route_ids)))
        session.execute(delete(Segment).where(Segment.id.in_(segment_ids)))
        session.execute(delete(Stop).where(Stop.id.in_(stop_ids)))
        session.commit()
        clock.reload_network(session)


def test_add_a_stop(monkeypatch):
    """POST /api/stops: 201, a Location header, the name without the outer spaces; the stop is in
    the list and has a (still empty) board at once."""
    monkeypatch.setattr(clock, "SIMULATION_SPEED", FROZEN)
    added = []
    with TestClient(app) as live:
        try:
            response = live.post("/api/stops", json={"name": "  Plovdiv Airport  "}, auth=OPERATOR)
            assert response.status_code == 201
            stop = response.json()
            added.append(stop["id"])
            assert stop == {"id": stop["id"], "name": "Plovdiv Airport", "is_closed": False}
            assert stop["id"] > 37  # after the sample stops
            assert response.headers["Location"] == f"/api/stops/{stop['id']}"
            assert stop in live.get("/api/stops", auth=VIEWER).json()
            board = live.get(f"/api/stops/{stop['id']}", auth=VIEWER).json()
            assert (board["stop_name"], board["active_lines"], board["arrivals"]) == ("Plovdiv Airport", [], [])
        finally:
            delete_rows(stop_ids=added)


def test_add_a_stop_refuses_bad_input():
    """A name that is empty, only spaces, longer than 100 or not text is 422; no login 401, a viewer 403.
    Nothing is added."""
    for name in ["", "   ", "x" * 101, 5]:
        assert client.post("/api/stops", json={"name": name}, auth=OPERATOR).status_code == 422
    assert client.post("/api/stops", json={}, auth=OPERATOR).status_code == 422
    assert client.post("/api/stops", json={"name": "A"}).status_code == 401
    assert client.post("/api/stops", json={"name": "A"}, auth=VIEWER).status_code == 403
    assert len(client.get("/api/stops", auth=VIEWER).json()) == 37  # still the sample stops


def test_add_a_segment(monkeypatch):
    """POST /api/segments: 201, a Location header that works; traffic_multiplier is 1.0 if left out."""
    monkeypatch.setattr(clock, "SIMULATION_SPEED", FROZEN)
    stops, segments = [], []
    with TestClient(app) as live:
        try:
            stops.append(live.post("/api/stops", json={"name": "Test stop"}, auth=OPERATOR).json()["id"])
            body = {"from_stop_id": ASEN_HRISTOFOROV, "to_stop_id": stops[0], "base_time_seconds": 45}
            response = live.post("/api/segments", json=body, auth=OPERATOR)
            assert response.status_code == 201
            segment = response.json()
            segments.append(segment["id"])
            assert segment == {
                "id": segment["id"], "from_stop_id": 4, "to_stop_id": stops[0], "base_time_seconds": 45,
                "traffic_multiplier": 1.0, "current_traversal_seconds": 45, "is_closed": False,
            }
            assert response.headers["Location"] == f"/api/segments/{segment['id']}"
            assert live.get(response.headers["Location"], auth=VIEWER).json() == segment
        finally:
            delete_rows(segment_ids=segments, stop_ids=stops)


def test_add_a_segment_refuses_bad_input():
    """An unknown stop is 404; a self-loop, a time of 0, traffic outside 0.1-20 or an unknown field
    is 422; a viewer 403. Nothing is added."""
    good = {"from_stop_id": 1, "to_stop_id": 2, "base_time_seconds": 60}
    not_found = client.post("/api/segments", json={**good, "to_stop_id": 9999}, auth=OPERATOR)
    assert not_found.status_code == 404
    assert not_found.json() == {"detail": "Stop 9999 not found"}
    for wrong in [
        {"to_stop_id": 1},  # self-loop
        {"base_time_seconds": 0},
        {"traffic_multiplier": 0},
        {"traffic_multiplier": 25},
        {"colour": "red"},  # unknown field
    ]:
        assert client.post("/api/segments", json={**good, **wrong}, auth=OPERATOR).status_code == 422
    assert client.post("/api/segments", json=good, auth=VIEWER).status_code == 403
    assert len(client.get("/api/segments", auth=VIEWER).json()) == 39  # still the sample segments
