"""Tests for the API. Run from the project folder with: pytest

PostgreSQL must be running first: docker compose up -d
"""

from fastapi.testclient import TestClient

from app.main import app

# TestClient calls the API directly, without starting a real server.
client = TestClient(app)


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
