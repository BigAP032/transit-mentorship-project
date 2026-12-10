"""Tests for the API. Run from the project folder with: pytest

PostgreSQL must be running first: docker compose up -d
"""

import os

from fastapi.testclient import TestClient

from app.main import app

# TestClient calls the API directly, without starting a real server.
client = TestClient(app)

# The operator login from .env (fill in OPERATOR_USERNAME and OPERATOR_PASSWORD there first).
AUTH = (os.environ["OPERATOR_USERNAME"], os.environ["OPERATOR_PASSWORD"])


def test_hello_returns_hello_world():
    """GET /api/hello answers 200 OK with the message read from PostgreSQL."""
    response = client.get("/api/hello")
    assert response.status_code == 200
    assert response.json()["text"] == "Hello, World!"


def test_list_stops_returns_sample_stops():
    """GET /api/stops answers 200 OK with the 20 sample stops, in id order."""
    response = client.get("/api/stops")
    assert response.status_code == 200
    stops = response.json()
    assert [stop["id"] for stop in stops] == list(range(1, 21))
    assert stops[0]["name"] == "kv. Yuzhen"
    assert stops[19]["name"] == "Central Railway Station"


def test_list_segments():
    """GET /api/segments answers 200 OK with the 38 sample segments, in id order."""
    response = client.get("/api/segments")
    assert response.status_code == 200
    segments = response.json()
    assert len(segments) == 38
    assert segments[0] == {  # kv. Yuzhen -> Yuzhen Polah
        "id": 1, "from_stop_id": 1, "to_stop_id": 2, "base_time_seconds": 60,
        "traffic_multiplier": 1.0, "current_traversal_seconds": 60,
    }


def test_get_one_segment():
    """GET /api/segments/3 is Yuzhen Polah (2) -> CDG Valentina (3); an unknown id is 404."""
    response = client.get("/api/segments/3")
    assert response.status_code == 200
    assert (response.json()["from_stop_id"], response.json()["to_stop_id"]) == (2, 3)
    response = client.get("/api/segments/999")
    assert response.status_code == 404
    assert response.json() == {"detail": "Segment 999 not found"}


def test_patch_adds_a_traffic_jam():
    """PATCH changes the traffic: 60 s x 2.5 = 150 s. The test sets it back to 1.0 at the end."""
    try:
        response = client.patch("/api/segments/3", json={"traffic_multiplier": 2.5}, auth=AUTH)
        assert response.status_code == 200
        assert response.json()["traffic_multiplier"] == 2.5
        assert response.json()["current_traversal_seconds"] == 150
        # Saved in PostgreSQL: a new request reads the new value.
        assert client.get("/api/segments/3").json()["traffic_multiplier"] == 2.5
    finally:
        client.patch("/api/segments/3", json={"traffic_multiplier": 1.0}, auth=AUTH)


def test_patch_refuses_wrong_values():
    """Traffic must be 0.1-20.0 (else 422), and the segment must exist (else 404)."""
    assert client.patch("/api/segments/3", json={"traffic_multiplier": 0}, auth=AUTH).status_code == 422
    assert client.patch("/api/segments/3", json={"traffic_multiplier": 25}, auth=AUTH).status_code == 422
    assert client.patch("/api/segments/999", json={"traffic_multiplier": 2}, auth=AUTH).status_code == 404


def test_patch_needs_the_operator_login():
    """No login or a wrong one is 401 with WWW-Authenticate: Basic, and nothing changes."""
    no_login = client.patch("/api/segments/3", json={"traffic_multiplier": 2.5})
    assert no_login.status_code == 401
    assert no_login.headers["WWW-Authenticate"] == "Basic"
    wrong_password = client.patch(
        "/api/segments/3", json={"traffic_multiplier": 2.5}, auth=(AUTH[0], AUTH[1] + "x")
    )
    assert wrong_password.status_code == 401
    assert wrong_password.json() == {"detail": "Wrong username or password"}
    wrong_username = client.patch(
        "/api/segments/3", json={"traffic_multiplier": 2.5}, auth=(AUTH[0] + "x", AUTH[1])
    )
    assert wrong_username.status_code == 401
    assert client.get("/api/segments/3").json()["traffic_multiplier"] == 1.0  # not changed


def test_reading_needs_no_login():
    """Passengers only read, so every GET works without a login."""
    for path in ["/api/stops", "/api/segments", "/api/segments/3", "/api/routes", "/api/routes/2"]:
        assert client.get(path).status_code == 200


def test_empty_login_in_env_lets_nobody_in(monkeypatch):
    """If .env has no operator password, even an empty login is refused (401, not let in)."""
    monkeypatch.setenv("OPERATOR_USERNAME", "")
    monkeypatch.setenv("OPERATOR_PASSWORD", "")
    response = client.patch("/api/segments/3", json={"traffic_multiplier": 2.5}, auth=("", ""))
    assert response.status_code == 401


def test_list_routes():
    """GET /api/routes answers 200 OK with lines 1 and 16, 12 stops each."""
    response = client.get("/api/routes")
    assert response.status_code == 200
    assert response.json() == [
        {"route_id": 1, "line_name": "1", "total_stops": 12},
        {"route_id": 2, "line_name": "16", "total_stops": 12},
    ]


def test_get_one_route():
    """GET /api/routes/2 is line 16 with its 12 stops in order; an unknown id is 404."""
    response = client.get("/api/routes/2")
    assert response.status_code == 200
    route = response.json()
    assert (route["route_id"], route["line_name"], len(route["stops"])) == (2, "16", 12)
    assert route["stops"][:3] == [  # the same as the example in docs/API.md
        {"stop_order": 1, "stop_id": 13, "stop_name": "kv. Yuzhen (Last stop)"},
        {"stop_order": 2, "stop_id": 1, "stop_name": "kv. Yuzhen"},
        {"stop_order": 3, "stop_id": 2, "stop_name": "Yuzhen Polah"},
    ]
    assert client.get("/api/routes/99").status_code == 404
