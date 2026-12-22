# Plovdiv Transit

A REST API for Plovdiv passengers: ask for a bus stop and get how long until the next bus arrives and how late it is.
Bus data is **simulated** (Plovdiv does not publish open transit data). Lines covered: **1** and **16**.

**Current stage:** the 4 transit tables (stops, segments, routes, route stops) exist in PostgreSQL. The sample data is part of lines 1 and 16 (20 real stops, made-up travel times). Dijkstra finds the fastest path between two stops (`app/services/routing.py`, tests only, no endpoint yet). `GET /api/stops` lists the stops.

## Tech stack
- **Python (app/)**: FastAPI web server, SQLAlchemy 2.0 ORM, Pydantic v2, pytest
- **Database**: PostgreSQL 16 in Docker (`docker-compose.yml`), sync driver psycopg 3

## Set up (once)
```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```
Then copy `.env.example` to `.env` and fill in `POSTGRES_PASSWORD`.

Every endpoint needs a login. Once the database runs (`docker compose up -d`), add users with
`python create_user.py`: role `viewer` may read, role `operator` may also change data.
Only a salted scrypt hash of each password is stored in the `users` table.

## Run the server
Docker Desktop must be running.
```
docker compose up -d
.venv\Scripts\activate
uvicorn app.main:app --reload
```
Then open http://127.0.0.1:8000/docs.

The simulation starts with the server, with no buses. Put a bus on the road with `POST /api/buses`
(an operator login, body `{"route_id": 1}`), then watch `GET /api/stops/4` count down.
To run it faster, e.g. for a demo, set `SIMULATION_SPEED=10` in `.env` and restart the server.
An operator can also change the network while it runs: add and delete stops, segments and routes, and close a
stop or segment (`PATCH` with `{"is_closed": true}`) so the buses drive around it. Every change is checked first
(see `docs/API.md`); the Bruno folder `Plovdiv Transit/NETWORK CHANGES` walks through it in order.
Bruno login: pick the **Local** environment and type your operator and viewer logins into its secret variables
(Environments > Local). The server address is `baseUrl` in the same environment.
Stop PostgreSQL with `docker compose down` (the data is kept).

## Run the tests
PostgreSQL must be running (`docker compose up -d`).
```
.venv\Scripts\activate
pytest
```

See [docs/PLAN.md](docs/PLAN.md) for the week-by-week plan to the end of 2026.
