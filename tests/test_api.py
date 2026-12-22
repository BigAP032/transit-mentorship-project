"""Tests for the API. Run from the project folder with: pytest

PostgreSQL must be running first: docker compose up -d
"""

import secrets
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, update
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
    each in driving order, and no detours; an unknown id is 404."""
    with TestClient(app) as live:  # the detours come from the running simulation
        response = live.get("/api/routes/2", auth=VIEWER)
    assert response.status_code == 200
    route = response.json()
    assert (route["route_id"], route["line_name"]) == (2, "16")
    assert [direction["detours"] for direction in route["directions"]] == [[], []]
    there, back = route["directions"]
    assert (there["direction"], there["towards"], len(there["stops"])) == (1, "Central Railway Station", 12)
    assert there["stops"][:3] == [  # the same as the example in docs/API.md
        {"stop_order": 1, "stop_id": 13, "stop_name": "kv. Yuzhen (Last stop)", "is_closed": False},
        {"stop_order": 2, "stop_id": 1, "stop_name": "kv. Yuzhen", "is_closed": False},
        {"stop_order": 3, "stop_id": 2, "stop_name": "Yuzhen Polah", "is_closed": False},
    ]
    assert (back["direction"], back["towards"], len(back["stops"])) == (-1, "kv. Yuzhen (Last stop)", 12)
    assert back["stops"][:2] == [
        {"stop_order": 1, "stop_id": 20, "stop_name": "Central Railway Station", "is_closed": False},
        {"stop_order": 2, "stop_id": 31, "stop_name": "Stomatologichen Fakultet (opposite)", "is_closed": False},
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
            "stop_id": 4, "stop_name": "Asen Hristoforov St", "is_closed": False, "active_lines": ["1", "16"],
            "arrivals": [],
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
            "to_stop_name": "Yuzhen Polah", "seconds_left": 15, "is_detouring": False,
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

TEST_LINE = "99"  # the line name the tests use for the routes they add


def delete_rows(segment_ids=(), stop_ids=()):
    """Opens every stop and segment again (nothing is closed in the sample data), deletes rows a test
    added, straight in the database, and gives the clock the network again. Every route named
    TEST_LINE goes too, so a route added by mistake can't stay behind.
    Route stops and segments go first, because they point to routes and stops."""
    with Session(engine) as session:
        session.execute(update(Stop).values(is_closed=False))
        session.execute(update(Segment).values(is_closed=False))
        test_routes = select(Route.id).where(Route.line_name == TEST_LINE)
        session.execute(delete(RouteStop).where(RouteStop.route_id.in_(test_routes)))
        session.execute(delete(Route).where(Route.line_name == TEST_LINE))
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


# ---- Closing and opening stops and segments, on the sample data.
YUZHEN_POLAH, CDG_VALENTINA, TRIMONTIUM = 2, 3, 12  # stop ids from app/db/seed.py
CDG_TO_ASEN = 3  # segment 3: CDG Valentina (3) -> Asen Hristoforov St (4), 90 s


def add_way_round(live, from_stop_id, to_stop_id, seconds):
    """Adds a stop "Side Street" and the roads from_stop -> Side Street -> to_stop (seconds each).
    Returns (stop ids, segment ids) for delete_rows()."""
    stop_id = live.post("/api/stops", json={"name": "Side Street"}, auth=OPERATOR).json()["id"]
    segment_ids = [
        live.post("/api/segments", json={"from_stop_id": a, "to_stop_id": b, "base_time_seconds": seconds},
                  auth=OPERATOR).json()["id"]
        for a, b in [(from_stop_id, stop_id), (stop_id, to_stop_id)]
    ]
    return [stop_id], segment_ids


def board_eta(live, stop_id):
    """(eta_seconds, delay_seconds) of the first bus on the board of a stop."""
    arrival = live.get(f"/api/stops/{stop_id}", auth=VIEWER).json()["arrivals"][0]
    return arrival["eta_seconds"], arrival["delay_seconds"]


def test_closing_a_stop_with_no_detour_is_refused(monkeypatch):
    """Without another road from kv. Yuzhen (1) to CDG Valentina (3), closing Yuzhen Polah (2) is 409
    and nothing changes."""
    monkeypatch.setattr(clock, "SIMULATION_SPEED", FROZEN)
    with TestClient(app) as live:
        try:
            response = live.patch(f"/api/stops/{YUZHEN_POLAH}", json={"is_closed": True}, auth=OPERATOR)
            assert response.status_code == 409
            assert response.json() == {"detail": "Not saved, because line 1 would have no road from "
                                                 "kv. Yuzhen (1) to CDG Valentina (3)"}
            assert live.get("/api/stops", auth=VIEWER).json()[1]["is_closed"] is False
            assert live.get(f"/api/stops/{YUZHEN_POLAH}", auth=VIEWER).json()["is_closed"] is False
        finally:
            delete_rows()


def test_close_a_stop_take_the_detour_and_open_it_again(monkeypatch):
    """A line 1 bus reaches Asen Hristoforov St (4) in 255 s. With a road 1 -> Side Street -> 3 (40 s each)
    and Yuzhen Polah (2) closed, it skips stop 2 and stops at Side Street: 15 + 40 + 15 + 40 + 15 + 90
    = 215 s. Stop 2 stays on the route with is_closed: true and has an empty board; the route lists
    the detour. Opened again, the bus stops there again: 255 s."""
    monkeypatch.setattr(clock, "SIMULATION_SPEED", FROZEN)
    stops, segments = [], []
    with TestClient(app) as live:
        try:
            live.post("/api/buses", json={"route_id": 1}, auth=OPERATOR)
            assert board_eta(live, ASEN_HRISTOFOROV) == (255, 0)
            stops, segments = add_way_round(live, 1, CDG_VALENTINA, 40)
            assert board_eta(live, ASEN_HRISTOFOROV) == (255, 0)  # a new road alone changes nothing

            response = live.patch(f"/api/stops/{YUZHEN_POLAH}", json={"is_closed": True}, auth=OPERATOR)
            assert response.status_code == 200
            assert response.json() == {"id": 2, "name": "Yuzhen Polah", "is_closed": True}
            assert board_eta(live, ASEN_HRISTOFOROV) == (215, 0)
            side_street = live.get(f"/api/stops/{stops[0]}", auth=VIEWER).json()
            assert (side_street["active_lines"], side_street["arrivals"][0]["eta_seconds"]) == (["1", "16"], 55)
            closed_board = live.get(f"/api/stops/{YUZHEN_POLAH}", auth=VIEWER).json()
            assert (closed_board["is_closed"], closed_board["active_lines"], closed_board["arrivals"]) == (True, [], [])
            there = live.get("/api/routes/1", auth=VIEWER).json()["directions"][0]
            assert there["stops"][1] == {"stop_order": 2, "stop_id": 2, "stop_name": "Yuzhen Polah", "is_closed": True}
            assert there["detours"] == [{
                "from_stop": {"stop_id": 1, "stop_name": "kv. Yuzhen"},
                "to_stop": {"stop_id": 3, "stop_name": "CDG Valentina"},
                "closed_stops": [{"stop_id": 2, "stop_name": "Yuzhen Polah"}],
                "through_stops": [{"stop_id": stops[0], "stop_name": "Side Street"}],
                "message": "Detour from kv. Yuzhen to CDG Valentina through stop Side Street",
            }]

            # The bus really drives the detour: after its 15 s wait it is on the way to Side Street, 40 s.
            for _ in range(15):
                clock.tick()
            bus = live.get("/api/buses/1", auth=VIEWER).json()
            assert (bus["status"], bus["from_stop_name"], bus["to_stop_name"], bus["seconds_left"]) == (
                "MOVING", "kv. Yuzhen", "Side Street", 40)

            reopened = live.patch(f"/api/stops/{YUZHEN_POLAH}", json={"is_closed": False}, auth=OPERATOR)
            assert reopened.json()["is_closed"] is False
            assert live.get("/api/routes/1", auth=VIEWER).json()["directions"][0]["detours"] == []
            # Side Street is no longer on the line: the bus drives on to stop 3 without stopping there
            # (40 + 40 = 80 s), then stops at 3 and 4 as normal.
            assert board_eta(live, ASEN_HRISTOFOROV) == (80 + 15 + 90, 0)
            bus = live.get("/api/buses/1", auth=VIEWER).json()
            assert (bus["from_stop_name"], bus["to_stop_name"]) == ("kv. Yuzhen", "CDG Valentina")
            # A new bus stops at Yuzhen Polah again: the same 255 s as before.
            live.post("/api/buses", json={"route_id": 1}, auth=OPERATOR)
            assert live.get(f"/api/stops/{YUZHEN_POLAH}", auth=VIEWER).json()["arrivals"][0]["eta_seconds"] == 75
        finally:
            delete_rows(segment_ids=segments, stop_ids=stops)


def test_cant_close_a_stop_a_bus_drives_to(monkeypatch):
    """A bus driving to Yuzhen Polah (2) is in the way: 409, nothing changes. Once the bus has left
    stop 2 it can be closed."""
    monkeypatch.setattr(clock, "SIMULATION_SPEED", FROZEN)
    stops, segments = [], []
    with TestClient(app) as live:
        try:
            stops, segments = add_way_round(live, 1, CDG_VALENTINA, 40)
            live.post("/api/buses", json={"route_id": 1}, auth=OPERATOR)
            for _ in range(15):  # the 15 s wait at stop 1 is over: it drives to stop 2
                clock.tick()
            response = live.patch(f"/api/stops/{YUZHEN_POLAH}", json={"is_closed": True}, auth=OPERATOR)
            assert response.status_code == 409
            assert response.json() == {"detail": "Not saved, because bus 1 stands at or drives to Yuzhen Polah (2)"}
            assert live.get(f"/api/stops/{YUZHEN_POLAH}", auth=VIEWER).json()["is_closed"] is False
            for _ in range(60 + 15 + 1):  # it reaches stop 2, waits 15 s, and leaves
                clock.tick()
            assert live.patch(f"/api/stops/{YUZHEN_POLAH}", json={"is_closed": True}, auth=OPERATOR).status_code == 200
        finally:
            delete_rows(segment_ids=segments, stop_ids=stops)


def test_cant_close_an_end_stop():
    """Trimontium (12) is where line 1 turns: 409. An unknown stop is 404, a wrong body 422, a viewer 403."""
    try:
        response = client.patch(f"/api/stops/{TRIMONTIUM}", json={"is_closed": True}, auth=OPERATOR)
        assert response.status_code == 409
        assert response.json() == {
            "detail": "Not saved, because line 1 would lose an end stop (the bus turns there, so it can't be closed)"}
        assert client.patch("/api/stops/999", json={"is_closed": True}, auth=OPERATOR).status_code == 404
        for body in [{}, {"is_closed": "maybe"}, {"is_closed": True, "name": "x"}]:
            assert client.patch(f"/api/stops/{YUZHEN_POLAH}", json=body, auth=OPERATOR).status_code == 422
        assert client.patch(f"/api/stops/{YUZHEN_POLAH}", json={"is_closed": True}, auth=VIEWER).status_code == 403
        assert client.patch(f"/api/stops/{YUZHEN_POLAH}", json={"is_closed": True}).status_code == 401
        assert not any(stop["is_closed"] for stop in client.get("/api/stops", auth=VIEWER).json())
    finally:
        delete_rows()  # opens anything a failing test closed


def test_close_a_segment_and_open_it_again(monkeypatch):
    """Closing segment 3 (CDG Valentina -> Asen Hristoforov St) with no other road is 409. With a
    road 3 -> Side Street -> 4 (50 s each) it is 200: both stops stay open, and the bus stops at
    Side Street too, so it reaches stop 4 in 255 - 90 + 50 + 15 + 50 = 280 s. Opened again: 255 s."""
    monkeypatch.setattr(clock, "SIMULATION_SPEED", FROZEN)
    stops, segments = [], []
    with TestClient(app) as live:
        try:
            live.post("/api/buses", json={"route_id": 1}, auth=OPERATOR)
            refused = live.patch(f"/api/segments/{CDG_TO_ASEN}", json={"is_closed": True}, auth=OPERATOR)
            assert refused.status_code == 409
            assert refused.json() == {"detail": "Not saved, because line 1 would have no road from "
                                                "CDG Valentina (3) to Asen Hristoforov St (4)"}
            assert live.get(f"/api/segments/{CDG_TO_ASEN}", auth=VIEWER).json()["is_closed"] is False

            stops, segments = add_way_round(live, CDG_VALENTINA, ASEN_HRISTOFOROV, 50)
            closed = live.patch(f"/api/segments/{CDG_TO_ASEN}", json={"is_closed": True}, auth=OPERATOR)
            assert closed.status_code == 200
            assert closed.json()["is_closed"] is True
            assert board_eta(live, ASEN_HRISTOFOROV) == (280, 0)
            assert not live.get(f"/api/stops/{CDG_VALENTINA}", auth=VIEWER).json()["is_closed"]  # the stop stays open
            detour = live.get("/api/routes/1", auth=VIEWER).json()["directions"][0]["detours"][0]
            assert (detour["closed_stops"], detour["message"]) == (
                [], "Detour from CDG Valentina to Asen Hristoforov St through stop Side Street")

            # Open it again and add traffic in the same request: 90 s x 2 = 180 s. The way round
            # (100 s) would be faster, but the bus keeps to its own road: 345 s, 90 s late.
            both = live.patch(f"/api/segments/{CDG_TO_ASEN}", json={"is_closed": False, "traffic_multiplier": 2.0},
                              auth=OPERATOR)
            assert (both.json()["is_closed"], both.json()["current_traversal_seconds"]) == (False, 180)
            assert board_eta(live, ASEN_HRISTOFOROV) == (345, 90)
            live.patch(f"/api/segments/{CDG_TO_ASEN}", json={"traffic_multiplier": 1.0}, auth=OPERATOR)
            assert board_eta(live, ASEN_HRISTOFOROV) == (255, 0)  # no traffic again
        finally:
            client.patch(f"/api/segments/{CDG_TO_ASEN}", json={"traffic_multiplier": 1.0}, auth=OPERATOR)
            delete_rows(segment_ids=segments, stop_ids=stops)


def test_patch_segment_refuses_an_empty_or_unknown_body():
    """An empty body changes nothing and an unknown field is a typo: both 422."""
    for body in [{}, {"is_close": True}, {"is_closed": "maybe"}]:
        assert client.patch(f"/api/segments/{CDG_TO_ASEN}", json=body, auth=OPERATOR).status_code == 422



# ---- Deleting stops and segments for good.

def test_delete_a_segment_and_a_stop(monkeypatch):
    """A stop with a segment is 409; delete the segment (204, then 404), then the stop (204, then 404).
    The 409 for the stop leaves it as it was."""
    monkeypatch.setattr(clock, "SIMULATION_SPEED", FROZEN)
    stops, segments = [], []
    with TestClient(app) as live:
        try:
            stops, segments = add_way_round(live, 1, CDG_VALENTINA, 40)
            in_use = live.delete(f"/api/stops/{stops[0]}", auth=OPERATOR)
            assert in_use.status_code == 409
            assert in_use.json() == {"detail": f"Not deleted, because a segment still uses stop {stops[0]}"}
            for segment_id in segments:
                response = live.delete(f"/api/segments/{segment_id}", auth=OPERATOR)
                assert (response.status_code, response.content) == (204, b"")
                assert live.get(f"/api/segments/{segment_id}", auth=VIEWER).status_code == 404
            response = live.delete(f"/api/stops/{stops[0]}", auth=OPERATOR)
            assert (response.status_code, response.content) == (204, b"")
            assert live.get(f"/api/stops/{stops[0]}", auth=VIEWER).status_code == 404
            assert len(live.get("/api/stops", auth=VIEWER).json()) == 37
            assert live.delete(f"/api/stops/{stops[0]}", auth=OPERATOR).status_code == 404
        finally:
            delete_rows(segment_ids=segments, stop_ids=stops)


def test_cant_delete_what_a_line_needs(monkeypatch):
    """A stop in use is 409; the only road between two stops of a line is 409; a viewer 403;
    unknown ids 404. Nothing is deleted. It uses its own line 99, so a broken check can't delete
    sample data for good."""
    monkeypatch.setattr(clock, "SIMULATION_SPEED", FROZEN)
    stops, segments = [], []
    with TestClient(app) as live:
        try:
            in_use = live.delete("/api/stops/13", auth=OPERATOR)  # kv. Yuzhen (Last stop): on line 16
            assert in_use.status_code == 409
            assert in_use.json() == {"detail": "Not deleted, because a segment still uses stop 13"}
            stops, segments = add_small_network(live)
            p, q, r = stops
            live.post("/api/routes", json={"line_name": TEST_LINE, "stops_there": [p, q, r], "stops_back": [r, p]},
                      auth=OPERATOR)
            q_to_r = segments[1]
            road = live.delete(f"/api/segments/{q_to_r}", auth=OPERATOR)
            assert road.status_code == 409
            assert road.json() == {"detail": f"Not deleted, because line 99 would have no road from Q ({q}) to R ({r})"}
            assert live.get(f"/api/segments/{q_to_r}", auth=VIEWER).status_code == 200  # still there
            assert live.delete(f"/api/segments/{q_to_r}", auth=VIEWER).status_code == 403
            assert live.delete("/api/segments/999", auth=OPERATOR).status_code == 404
            assert live.delete("/api/stops/999", auth=OPERATOR).status_code == 404
        finally:
            delete_rows(segment_ids=segments, stop_ids=stops)



# ---- Adding and deleting routes. Each test makes its own little network of 3 new stops:
# P -> Q -> R on the way there, R -> P on the way back, and a shortcut P -> R.

def add_small_network(live):
    """Adds stops P, Q, R and the roads P -> Q, Q -> R, R -> P (60 s each) and P -> R (100 s).
    Returns (stop ids, segment ids) for delete_rows()."""
    stop_ids = [live.post("/api/stops", json={"name": name}, auth=OPERATOR).json()["id"] for name in "PQR"]
    p, q, r = stop_ids
    segment_ids = [
        live.post("/api/segments", json={"from_stop_id": a, "to_stop_id": b, "base_time_seconds": seconds},
                  auth=OPERATOR).json()["id"]
        for a, b, seconds in [(p, q, 60), (q, r, 60), (r, p, 60), (p, r, 100)]
    ]
    return stop_ids, segment_ids


def test_add_a_route_put_a_bus_on_it_and_delete_it(monkeypatch):
    """POST /api/routes: 201, a Location header, the same shape as GET /api/routes/{id}. A bus can
    drive it at once. Deleting it while the bus drives it is 409; without the bus it is 204, and then
    no bus can be put on it (404)."""
    monkeypatch.setattr(clock, "SIMULATION_SPEED", FROZEN)
    stops, segments = [], []
    with TestClient(app) as live:
        try:
            stops, segments = add_small_network(live)
            p, q, r = stops
            response = live.post("/api/routes", json={"line_name": " 99 ", "stops_there": [p, q, r],
                                                      "stops_back": [r, p]}, auth=OPERATOR)
            assert response.status_code == 201
            route = response.json()
            assert response.headers["Location"] == f"/api/routes/{route['route_id']}"
            assert route == live.get(response.headers["Location"], auth=VIEWER).json()
            assert route["line_name"] == "99"
            assert [(d["direction"], d["towards"], [s["stop_id"] for s in d["stops"]]) for d in route["directions"]] == [
                (1, "R", [p, q, r]), (-1, "P", [r, p])]
            assert {"route_id": route["route_id"], "line_name": "99", "total_stops": 3} in live.get(
                "/api/routes", auth=VIEWER).json()

            bus = live.post("/api/buses", json={"route_id": route["route_id"]}, auth=OPERATOR).json()
            board = live.get(f"/api/stops/{q}", auth=VIEWER).json()
            assert board["active_lines"] == ["99"]
            assert board["arrivals"][0]["eta_seconds"] == 15 + 60  # wait at P, drive P -> Q

            busy = live.delete(f"/api/routes/{route['route_id']}", auth=OPERATOR)
            assert busy.status_code == 409
            assert busy.json() == {"detail": f"Not deleted, because bus {bus['bus_id']} still drives line 99"}
            assert live.get(f"/api/routes/{route['route_id']}", auth=VIEWER).status_code == 200  # still there

            live.delete(f"/api/buses/{bus['bus_id']}", auth=OPERATOR)
            deleted = live.delete(f"/api/routes/{route['route_id']}", auth=OPERATOR)
            assert (deleted.status_code, deleted.content) == (204, b"")
            assert live.get(f"/api/routes/{route['route_id']}", auth=VIEWER).status_code == 404
            assert live.post("/api/buses", json={"route_id": route["route_id"]}, auth=OPERATOR).status_code == 404
            assert live.delete(f"/api/routes/{route['route_id']}", auth=OPERATOR).status_code == 404
            assert live.get(f"/api/stops/{q}", auth=VIEWER).status_code == 200  # its stops stay
        finally:
            delete_rows(segment_ids=segments, stop_ids=stops)


def test_add_a_route_refuses_bad_input(monkeypatch):
    """422: blank or long name, fewer than 2 stops, a stop twice, ends that don't meet, an unknown field.
    404: an unknown stop. 409: no segment from a stop to the next, or a closed end stop. 403: a viewer.
    Nothing is saved."""
    monkeypatch.setattr(clock, "SIMULATION_SPEED", FROZEN)
    stops, segments = [], []
    with TestClient(app) as live:
        try:
            stops, segments = add_small_network(live)
            p, q, r = stops
            good = {"line_name": "99", "stops_there": [p, q, r], "stops_back": [r, p]}
            for wrong in [
                {"line_name": "  "}, {"line_name": "x" * 51},
                {"stops_there": [p]}, {"stops_there": [p, q, q, r]},
                {"stops_back": [r, q]},  # does not end where stops_there starts
                {"stops_back": [q, p]},  # does not start where stops_there ends
                {"colour": "red"},
            ]:
                assert live.post("/api/routes", json={**good, **wrong}, auth=OPERATOR).status_code == 422, wrong
            not_found = live.post("/api/routes", json={**good, "stops_there": [p, 9999, r]}, auth=OPERATOR)
            assert (not_found.status_code, not_found.json()) == (404, {"detail": "Stop 9999 not found"})
            stops.append(live.post("/api/stops", json={"name": "S"}, auth=OPERATOR).json()["id"])  # no roads
            no_road = live.post("/api/routes", json={**good, "stops_there": [p, stops[3]], "stops_back": [stops[3], p]},
                                auth=OPERATOR)
            assert no_road.status_code == 409
            assert no_road.json() == {"detail": f"Not saved, because there is no segment from P ({p}) to S ({stops[3]})"}
            no_segment = live.post("/api/routes", json={**good, "stops_there": [p, r, q], "stops_back": [q, p]},
                                   auth=OPERATOR)
            assert no_segment.json() == {  # R -> P -> Q would be a way, but a line drives its own segments
                "detail": f"Not saved, because there is no segment from R ({r}) to Q ({q})"}
            live.patch(f"/api/stops/{r}", json={"is_closed": True}, auth=OPERATOR)  # on no route yet: allowed
            closed_end = live.post("/api/routes", json=good, auth=OPERATOR)
            assert closed_end.status_code == 409
            assert "would lose an end stop" in closed_end.json()["detail"]
            assert live.post("/api/routes", json=good, auth=VIEWER).status_code == 403
            assert len(live.get("/api/routes", auth=VIEWER).json()) == 2  # still lines 1 and 16
        finally:
            delete_rows(segment_ids=segments, stop_ids=stops)


def test_a_closed_stop_is_remembered_and_checked_when_it_opens(monkeypatch):
    """Line 99 with Q closed drives P -> R on the shortcut. With Q closed, its roads P -> Q and Q -> R
    can be deleted, but Q itself can't (the route still lists it: 409). Opening Q again is 409 too,
    because there is no road to it any more; with a new road P -> Q and Q -> R it opens, and the bus
    stops at Q again."""
    monkeypatch.setattr(clock, "SIMULATION_SPEED", FROZEN)
    stops, segments = [], []
    with TestClient(app) as live:
        try:
            stops, segments = add_small_network(live)
            p, q, r = stops
            route_id = live.post("/api/routes", json={"line_name": "99", "stops_there": [p, q, r], "stops_back": [r, p]},
                                 auth=OPERATOR).json()["route_id"]
            assert live.patch(f"/api/stops/{q}", json={"is_closed": True}, auth=OPERATOR).status_code == 200
            live.post("/api/buses", json={"route_id": route_id}, auth=OPERATOR)
            assert live.get(f"/api/stops/{r}", auth=VIEWER).json()["arrivals"][0]["eta_seconds"] == 15 + 100

            for segment_id in segments[:2]:  # P -> Q and Q -> R
                assert live.delete(f"/api/segments/{segment_id}", auth=OPERATOR).status_code == 204
            on_route = live.delete(f"/api/stops/{q}", auth=OPERATOR)
            assert (on_route.status_code, on_route.json()) == (
                409, {"detail": f"Not deleted, because a route still stops at stop {q}"})
            stops_there = live.get(f"/api/routes/{route_id}", auth=VIEWER).json()["directions"][0]["stops"]
            assert [(stop["stop_id"], stop["is_closed"]) for stop in stops_there] == [(p, False), (q, True), (r, False)]

            no_road = live.patch(f"/api/stops/{q}", json={"is_closed": False}, auth=OPERATOR)
            assert no_road.status_code == 409
            assert no_road.json() == {"detail": f"Not saved, because line 99 would have no road from P ({p}) to Q ({q})"}

            for a, b in [(p, q), (q, r)]:
                segments.append(live.post("/api/segments", json={"from_stop_id": a, "to_stop_id": b,
                                                                 "base_time_seconds": 60}, auth=OPERATOR).json()["id"])
            assert live.patch(f"/api/stops/{q}", json={"is_closed": False}, auth=OPERATOR).status_code == 200
            # The bus has not left P yet (no tick), so it now stops at Q first: Q in 75 s, R in 75 + 15 + 60.
            assert live.get(f"/api/stops/{q}", auth=VIEWER).json()["arrivals"][0]["eta_seconds"] == 75
            assert live.get(f"/api/stops/{r}", auth=VIEWER).json()["arrivals"][0]["eta_seconds"] == 150
        finally:
            delete_rows(segment_ids=segments, stop_ids=stops)


def test_is_detouring_on_the_board_and_the_bus(monkeypatch):
    """Yuzhen Polah (2) closed, detour 1 -> Side Street -> 3. The boards at Side Street and CDG Valentina (3)
    say line 1 comes on a detour, the board at Asen Hristoforov St (4) says it doesn't. The bus says
    true while it drives the detour, still true when stop 2 opens mid-leg, and false once it is at 3."""
    monkeypatch.setattr(clock, "SIMULATION_SPEED", FROZEN)
    stops, segments = [], []
    with TestClient(app) as live:
        try:
            live.post("/api/buses", json={"route_id": 1}, auth=OPERATOR)

            def detouring_at(stop_id):
                return live.get(f"/api/stops/{stop_id}", auth=VIEWER).json()["arrivals"][0]["is_detouring"]

            def bus():
                return live.get("/api/buses/1", auth=VIEWER).json()

            assert (detouring_at(CDG_VALENTINA), detouring_at(ASEN_HRISTOFOROV)) == (False, False)
            stops, segments = add_way_round(live, 1, CDG_VALENTINA, 40)
            live.patch(f"/api/stops/{YUZHEN_POLAH}", json={"is_closed": True}, auth=OPERATOR)
            assert (detouring_at(stops[0]), detouring_at(CDG_VALENTINA), detouring_at(ASEN_HRISTOFOROV)) == (
                True, True, False)
            assert detouring_at(1) is False  # it stands there
            assert bus()["is_detouring"] is False  # still waiting at stop 1

            for _ in range(15):  # it leaves stop 1 on the detour
                clock.tick()
            assert (bus()["status"], bus()["is_detouring"]) == ("MOVING", True)
            assert [b["is_detouring"] for b in live.get("/api/buses", auth=VIEWER).json()] == [True]

            live.patch(f"/api/stops/{YUZHEN_POLAH}", json={"is_closed": False}, auth=OPERATOR)
            assert bus()["is_detouring"] is True  # it drives on to stop 3: still on the detour
            assert detouring_at(CDG_VALENTINA) is True

            for _ in range(80):  # it reaches stop 3
                clock.tick()
            assert (bus()["status"], bus()["current_stop_id"], bus()["is_detouring"]) == ("AT_STOP", 3, False)
        finally:
            delete_rows(segment_ids=segments, stop_ids=stops)
