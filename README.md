# Plovdiv Transit

A REST API for Plovdiv passengers: ask for a bus stop and get how long until the next bus arrives and how late it is.
Bus data is **simulated** (Plovdiv does not publish open transit data). Lines covered: **1** and **16**.

**Current stage:** the 4 transit tables (stops, segments, routes, route stops) exist in PostgreSQL. The sample data is part of lines 1 and 16 (20 real stops, made-up travel times). Dijkstra finds the fastest path between two stops (`app/services/routing.py`, tests only, no endpoint yet). `GET /api/stops` lists the stops, and `GET /api/hello` still reads "Hello, World!".

## Tech stack
- **Python (app/)**: FastAPI web server, SQLAlchemy 2.0 ORM, Pydantic v2, pytest
- **Database**: PostgreSQL 16 in Docker (`docker-compose.yml`), sync driver psycopg 3
- **HTML/JS (web/)**: the page passengers see, map via Leaflet + OpenStreetMap (coming weeks 7-8)

## Set up (once)
```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```
Then copy `.env.example` to `.env` and type a password after `POSTGRES_PASSWORD=`.

## Run the server
Docker Desktop must be running.
```
docker compose up -d
.venv\Scripts\activate
uvicorn app.main:app --reload
```
Then open http://127.0.0.1:8000/api/hello (or http://127.0.0.1:8000/docs).
Stop PostgreSQL with `docker compose down` (the data is kept).

## Run the tests
PostgreSQL must be running (`docker compose up -d`).
```
.venv\Scripts\activate
pytest
```

See [docs/PLAN.md](docs/PLAN.md) for the week-by-week plan to the end of 2026.
