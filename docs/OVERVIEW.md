# Overview: how the project fits together

Describes the code as of 2026-12-14 (commit `91ce71e` plus the simulation clock, not committed yet).
For what each endpoint answers, see `API.md`. For why the folders are split the way they are, see
`FOLDER_STRUCTURE_EXPLAINED.md`. For the week-by-week plan, see `PLAN.md`.

## What the project does

A REST API that simulates buses on part of Plovdiv's lines 1 and 16. Stops, roads (segments) and
lines are stored in PostgreSQL. While the server runs, a clock moves the buses one simulated second
at a time, and `GET /api/stops/{id}` shows when each bus will arrive at that stop and how late it is.
An operator can add buses and put traffic jams on roads; every request needs a login.

## The big picture

```
 +------------------+   HTTP + login   +-------------------------------+   SQL    +--------------+
 |  Bruno / browser | ---------------> |  FastAPI server (uvicorn)     | -------> |  PostgreSQL  |
 |  (the client)    | <--------------- |  app/                         | <------- |  in Docker   |
 +------------------+   JSON answers   |                               |          | stops,       |
                                       |  the clock moves the buses    |          | segments,    |
                                       |  in memory, once per second   |          | routes, users|
                                       +-------------------------------+          +--------------+
```

- **The client** sends requests: Bruno (the `Plovdiv Transit/` folder), a browser at `/docs`, or the tests.
- **The server** is the Python code in `app/`, run by uvicorn (the program that listens for HTTP).
- **The database** keeps everything that must survive a restart. The buses do not: they live only
  in the server's memory.

## Inside the server: the layers

```
            request                                         every second
               |                                                 |
               v                                                 v
  core/security.py  (login check on every request)        services/clock.py  (the clock, the lock,
               |                                           |                   the buses in memory)
               v                                           v
  routers/*.py      (one function per URL)  ------>   services/simulation.py  (how buses move, ETA, delay)
               |                                           |
               |                                           v
               |                                      services/routing.py  (the graph, Dijkstra)
               v
  models/*.py       (one class per table)
               |
               v
  db/database.py    (the connection to PostgreSQL)
```

A layer only calls the layers below it. The routers never contain the simulation rules, and the
simulation never reads an HTTP request. That is why `simulation.py` and `routing.py` can be tested
without a server or a database.

## Every file

"Uses" = the project files it imports. "Used by" = the project files that import it.

### The server: `app/`

| File | What it is | Its job | Uses | Used by |
|---|---|---|---|---|
| `app/main.py` | the entry point | creates the tables, adds the sample data, starts/stops the clock (lifespan), plugs in the routers, puts the login check on every endpoint | `db/database`, `db/seed`, `models`, `core/security`, `routers/*`, `services/clock` | uvicorn, tests |
| `app/db/database.py` | the connection | makes the one `engine` (the connection to PostgreSQL) and `Base` (the parent class of every table) | `load_env.py` | every model, `main`, `security`, routers, scripts, tests |
| `app/db/seed.py` | sample data | `add_sample_data()`: 2 lines, each with its stops there and back (37 stops: 20 + 17 "(opposite)" twins), 39 one-way segments, only if the database is empty | `models` | `main` |
| `app/models/__init__.py` | the list of tables | imports every table class, so `create_all()` sees them all | every model file | everything that says `from app.models import ...` |
| `app/models/stop.py` | table `stops` | a bus stop (a node of the graph); `is_closed` | `db/database` | `models/__init__` |
| `app/models/segment.py` | table `segments` | a one-way road between two stops (an edge), with its traffic; `is_closed` | `db/database` | `models/__init__` |
| `app/models/route.py` | table `routes` | a bus line, e.g. "16" | `db/database` | `models/__init__` |
| `app/models/route_stop.py` | table `route_stops` | which stops a line has in each direction (1 there, -1 back), in which order | `db/database` | `models/__init__` |
| `app/models/user.py` | table `users` | a login: username, salt, password hash, role | `db/database` | `models/__init__` |
| `app/core/config.py` | settings | reads `SIMULATION_SPEED` from `.env` | `load_env.py` | `services/clock`, tests |
| `app/core/security.py` | login and roles | hashes passwords, adds users, `require_login` (401), `require_operator` (403) | `db/database`, `models` | `main`, `routers/segments`, `routers/buses`, `create_user.py`, tests |
| `app/schemas/transit.py` | request bodies | `SegmentChange`, `StopChange`, `NewStop`, `NewSegment`, `NewRoute`, `NewBus`: Pydantic checks the JSON and answers 422 if it is wrong | (none) | `routers/*` |
| `app/services/routing.py` | the graph | `segment_seconds`, `build_graph`, `shortest_path` (Dijkstra) | (none) | `services/simulation`, `routers/segments`, tests |
| `app/services/simulation.py` | the rules | `Network`, `Detour`, `Bus`, `load_network`, `build_network` (leaves closed things out, adds detours), `find_cut_off_line` (the check before a change), `move_to_network`, `road_seconds`, `arrives_by_detour`, `new_bus`, `step`, `move_bus`, `arrival_times`, `eta_and_delay` | `models`, `services/routing` | `services/clock`, `routers/stops`, `run_simulation.py`, tests |
| `app/services/clock.py` | the running simulation | the lock, `change_lock`, the shared state, `start_simulation`, `reload_network`, `use_network`, `save_change` (check, swap, save), `add_bus`, `remove_bus`, `snapshot`, `tick`, `run_clock` | `core/config`, `services/simulation` | `main`, `routers/*`, tests |
| `app/routers/stops.py` | `/api/stops` | list the stops; one stop with its live arrivals board (the next bus of each line, with `towards`); `POST`, `PATCH` (close/open) and `DELETE` a stop (operator) | `db/database`, `models`, `core/security`, `schemas`, `services/clock`, `services/simulation` | `main` |
| `app/routers/segments.py` | `/api/segments` | list/get segments; `POST`, `PATCH` (traffic, close/open) and `DELETE` a segment (operator) | `db/database`, `models`, `core/security`, `schemas`, `services/clock`, `services/routing` | `main` |
| `app/routers/routes.py` | `/api/routes` | list the lines; one line with the stops of each direction in order; `POST` and `DELETE` a line (operator) | `db/database`, `models`, `core/security`, `schemas`, `services/clock` | `main` |
| `app/routers/buses.py` | `/api/buses` | `POST` a bus (operator), list the buses, `GET` one bus, `DELETE` a bus (operator) | `core/security`, `schemas`, `services/clock` | `main` |
| `app/__init__.py` and the other `__init__.py` files | package markers | let Python import `app.something`; each holds one comment | (none) | Python itself |

### Scripts in the project folder

| File | What it is | Its job | Uses |
|---|---|---|---|
| `load_env.py` | helper | `read_env()` / `load_env()`: copy `.env` into the environment, never printing values | (none) |
| `create_user.py` | script | asks for a username, role and hidden password, saves the user (`python create_user.py`) | `core/security`, `db/database`, `models` |
| `run_simulation.py` | demo script | prints one bus per line moving second by second, without the server | `db/database`, `services/simulation` |
| `check_secrets.py` | safety script | fails if `.env`, a value from `.env` or the `brain/` folder is about to go into Git | `load_env.py` |

### Tests: `tests/`

| File | What it tests | Needs PostgreSQL? |
|---|---|---|
| `tests/test_routing.py` | Dijkstra on a tiny graph worked out by hand | no |
| `tests/test_simulation.py` | moving buses, ETA and delay on a tiny network made by hand; closing stops and segments, the cut-off check | no |
| `tests/test_sample_data.py` | lines 1 and 16 as stored in the database: counts, travel times, ETAs | yes |
| `tests/test_api.py` | every endpoint through `TestClient`: logins, roles, the clock, the arrivals board, building and closing the network (each test deletes what it added) | yes |

### Other files (no Python)

| File | Job |
|---|---|
| `docker-compose.yml` | starts PostgreSQL 16 in Docker on port 5433, data kept in the `pgdata` volume |
| `requirements.txt` | the Python packages to install |
| `.env.example` | the setting names for `.env` (`POSTGRES_PASSWORD`, `SIMULATION_SPEED`), no values |
| `.gitignore` | what Git must never save: `.env`, `.venv/`, caches, `brain/`, `CLAUDE.md` |
| `Plovdiv Transit/*.yml` | the Bruno requests, one file per request; the login is set once on the collection (`{{username}}`/`{{password}}`) and every request inherits it; the values are secret variables of the `environments/Local.yml` environment, kept by Bruno on this PC, not in the file; `baseUrl` there is the server address |

## Four journeys through the code

### 1. The server starts (`uvicorn app.main:app`)

1. uvicorn imports `app/main.py`. Its imports run first:
   - `app.db.database` runs once: `load_env()` reads `.env`, `create_engine(...)` makes the engine
     (no connection yet), and `Base` is defined.
   - `app.models` imports every table class, so `Base.metadata` now knows all 6 tables.
   - `app.services.clock` imports `app.core.config`, which reads `SIMULATION_SPEED`. A bad value stops
     the server here with a clear message.
2. `main.py` runs from top to bottom:
   - `Base.metadata.create_all(engine)` creates the tables that don't exist yet (first real connection).
   - `add_sample_data(session)` adds the stops, segments and lines if the database is empty; then `commit()`.
   - `FastAPI(dependencies=[Depends(require_login)], lifespan=lifespan)` builds the app, and the four
     routers are plugged in.
3. uvicorn runs the lifespan up to its `yield`:
   - `clock.start_simulation(session)` → `load_network()` copies the network into memory
     (`build_graph()` twice: with traffic and without). No buses yet.
   - `asyncio.create_task(clock.run_clock())` starts the clock in the background.
4. The server now answers requests. When it stops, the code after `yield` cancels the clock.

### 2. A request: `GET /api/stops/4` (the arrivals board)

1. uvicorn receives the HTTP request and hands it to the FastAPI app.
2. FastAPI finds the matching function, `get_stop` in `routers/stops.py`, and turns `"4"` into the
   int `4` (because of `stop_id: int`).
3. Before `get_stop` runs, the app-wide dependency `require_login` (`core/security.py`) runs:
   `HTTPBasic` reads the `Authorization` header (no header → 401), the user is looked up in the
   `users` table, and `check_password()` hashes the typed password with the user's salt and compares.
   Wrong → 401.
4. `get_stop` runs on a worker thread. `clock.snapshot()` takes the lock for a moment and returns the
   network and a copy of the bus list. Unknown stop → 404.
5. For every bus, `eta_and_delay()` (`services/simulation.py`) calls `arrival_times()` twice (with and
   without traffic), which calls `road_seconds()` (the segment from one stop of the line to the next)
   for each leg ahead, once round the whole line (there and back).
6. `leaving_direction()` gives each row its `direction` and `towards`. The arrivals are sorted, soonest
   first, and only the first (next) bus of each line is kept; FastAPI turns the returned dict into JSON
   with status 200.

### 3. One clock tick

1. `run_clock()` (`services/clock.py`) waits `1 / SIMULATION_SPEED` seconds with `await asyncio.sleep(...)`.
   While it waits, the server keeps answering requests.
2. `tick()` takes the lock and replaces the bus list with `step(buses, network)`.
3. `step()` (`services/simulation.py`) calls `move_bus()` for every bus. `move_bus()` copies the bus and
   counts `seconds_left` down by 1. At 0: a moving bus arrives (`AT_STOP`, waits 15 s, or rests 60 s
   at the end of its line and switches to the other direction's stops); a waiting bus drives off
   (`MOVING`, the leg's time comes from `road_seconds()`).
4. If anything in the tick throws an error, `run_clock()` logs it and keeps going.

### 4. A traffic jam: `PATCH /api/segments/3` with `{"traffic_multiplier": 2.5}`

1. `require_login` runs (401 if the login is wrong), then `require_operator` (403 if the user is a
   viewer). FastAPI runs `require_login` only once for both.
2. Pydantic checks the body against `SegmentChange` (`schemas/transit.py`): a number from 0.1 to 20.0
   and/or `is_closed`, nothing else, else 422.
3. `update_segment` (`routers/segments.py`) loads segment 3 (404 if missing) and sets the new value.
4. `clock.save_change(session)` (one change at a time, `change_lock`): `flush()` sends the change to
   PostgreSQL without saving it, `load_network()` reads the network as it would be, and
   `find_cut_off_line()` checks every line. Then `use_network()` takes the clock's lock, checks that no
   bus is in the way, moves every bus to its stop in the new lists and swaps the network in. Only then
   is the change `commit()`ted. If a check fails: `rollback()`, nothing changes, 409.
   From the next tick on, buses starting that leg use the new time; a bus already on it keeps its time.
5. The answer is the segment as JSON, with `current_traversal_seconds` from `segment_seconds()`.

### 5. Closing a stop: `PATCH /api/stops/2` with `{"is_closed": true}`

1. The same logins and `save_change()` as journey 4; `StopChange` allows only `is_closed`.
2. `build_network()` leaves stop 2 out of every route's stop list and leaves out every segment into or
   out of it. The leg 1 → 3 then has no segment of its own, so it becomes a `Detour`: `shortest_path()`
   (Dijkstra on base times) finds the shortest open road from stop 1 to stop 3, and the stops on it go into
   the line's stop list (the bus stops there). `GET /api/routes/1` lists the detour.
3. 409 if there is none, if stop 2 is an end stop, if the detour would stop at a stop of the line twice,
   or if a bus stands at or drives to stop 2.
4. In the database only `stops.is_closed` changes: the route stops and the segments stay, so
   `{"is_closed": false}` brings everything back.
