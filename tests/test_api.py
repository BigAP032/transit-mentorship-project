"""Tests for the API. Run from the project folder with: pytest

PostgreSQL must be running first: docker compose up -d
"""

import secrets

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import security
from app.core.security import add_user, check_password, hash_password
from app.db.database import engine
from app.main import app
from app.models import User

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
    """GET /api/stops answers 200 OK with the 20 sample stops, in id order."""
    response = client.get("/api/stops", auth=VIEWER)
    assert response.status_code == 200
    stops = response.json()
    assert [stop["id"] for stop in stops] == list(range(1, 21))
    assert stops[0]["name"] == "kv. Yuzhen"
    assert stops[19]["name"] == "Central Railway Station"


def test_list_segments():
    """GET /api/segments answers 200 OK with the 38 sample segments, in id order."""
    response = client.get("/api/segments", auth=VIEWER)
    assert response.status_code == 200
    segments = response.json()
    assert len(segments) == 38
    assert segments[0] == {  # kv. Yuzhen -> Yuzhen Polah
        "id": 1, "from_stop_id": 1, "to_stop_id": 2, "base_time_seconds": 60,
        "traffic_multiplier": 1.0, "current_traversal_seconds": 60,
    }


def test_get_one_segment():
    """GET /api/segments/3 is Yuzhen Polah (2) -> CDG Valentina (3); an unknown id is 404."""
    response = client.get("/api/segments/3", auth=VIEWER)
    assert response.status_code == 200
    assert (response.json()["from_stop_id"], response.json()["to_stop_id"]) == (2, 3)
    response = client.get("/api/segments/999", auth=VIEWER)
    assert response.status_code == 404
    assert response.json() == {"detail": "Segment 999 not found"}


def test_patch_adds_a_traffic_jam():
    """PATCH changes the traffic: 60 s x 2.5 = 150 s. The test sets it back to 1.0 at the end."""
    try:
        response = client.patch("/api/segments/3", json={"traffic_multiplier": 2.5}, auth=OPERATOR)
        assert response.status_code == 200
        assert response.json()["traffic_multiplier"] == 2.5
        assert response.json()["current_traversal_seconds"] == 150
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
    """GET /api/routes answers 200 OK with lines 1 and 16, 12 stops each."""
    response = client.get("/api/routes", auth=VIEWER)
    assert response.status_code == 200
    assert response.json() == [
        {"route_id": 1, "line_name": "1", "total_stops": 12},
        {"route_id": 2, "line_name": "16", "total_stops": 12},
    ]


def test_get_one_route():
    """GET /api/routes/2 is line 16 with its 12 stops in order; an unknown id is 404."""
    response = client.get("/api/routes/2", auth=VIEWER)
    assert response.status_code == 200
    route = response.json()
    assert (route["route_id"], route["line_name"], len(route["stops"])) == (2, "16", 12)
    assert route["stops"][:3] == [  # the same as the example in docs/API.md
        {"stop_order": 1, "stop_id": 13, "stop_name": "kv. Yuzhen (Last stop)"},
        {"stop_order": 2, "stop_id": 1, "stop_name": "kv. Yuzhen"},
        {"stop_order": 3, "stop_id": 2, "stop_name": "Yuzhen Polah"},
    ]
    assert client.get("/api/routes/99", auth=VIEWER).status_code == 404
