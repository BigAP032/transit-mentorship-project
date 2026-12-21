# Folder structure, explained

The main idea: **each folder has one job.** When something breaks or needs changing,
the folder name tells you where to look.

```
D:\Mentorship\
├── app/                        All the server code, as one Python package
│   ├── __init__.py             Marks app/ as a package
│   ├── main.py                 Creates the FastAPI app and plugs in the routers
│   ├── core/                   Settings and security, used by the whole app
│   │   ├── __init__.py
│   │   ├── config.py           Reads the settings from .env (the simulation speed)
│   │   └── security.py         HTTP Basic Auth: password hashing, login and roles
│   ├── db/                     Everything about the database
│   │   ├── __init__.py
│   │   ├── database.py         The connection to PostgreSQL
│   │   └── seed.py             The sample data: part of lines 1 and 16
│   ├── models/                 The tables, one file per table
│   │   ├── __init__.py         Imports every table, so create_all() sees all of them
│   │   ├── message.py          messages: the hello world row
│   │   ├── route.py            routes: bus lines
│   │   ├── route_stop.py       route_stops: the stops of a line in each direction, in order
│   │   ├── segment.py          segments: roads between stops
│   │   ├── stop.py             stops: bus stops
│   │   └── user.py             users: logins, with hashed passwords and a role
│   ├── routers/                The endpoints (URLs), one file per resource
│   │   ├── __init__.py
│   │   ├── buses.py            /api/buses: put a bus on the road, list them, look at one, take one off
│   │   ├── routes.py           /api/routes: bus lines and their stops in order; add and delete a line
│   │   ├── segments.py         /api/segments: roads between stops; add, close/open, traffic, delete
│   │   └── stops.py            /api/stops: stops and their arrivals board; add, close/open, delete
│   ├── schemas/                The shape of the JSON going in and out
│   │   ├── __init__.py
│   │   └── transit.py          Request and response models for every resource
│   └── services/               Logic that is not an endpoint
│       ├── __init__.py
│       ├── clock.py            The running simulation: buses in memory, the clock, the lock
│       ├── routing.py          The graph and Dijkstra (fastest path)
│       └── simulation.py       Moving buses and arrival times
├── docs/                       Plans and documentation, no code
│   ├── API.md                  Every endpoint with example requests and responses
│   ├── FOLDER_STRUCTURE.md     This tree without the explanations
│   ├── FOLDER_STRUCTURE_EXPLAINED.md   This file
│   ├── PLAN.md                 The 12-week plan
│   └── WEEK1.md                The week 1 checklist
├── Plovdiv Transit/           Bruno requests for every endpoint (one .yml file per request)
├── tests/                      Automated tests, kept outside app/
│   ├── __init__.py             Lets pytest import the app package
│   ├── test_api.py             Tests for the endpoints
│   ├── test_routing.py         Tests for Dijkstra on a small graph (no database)
│   ├── test_sample_data.py     Tests for lines 1 and 16 from PostgreSQL
│   └── test_simulation.py      Tests for the moving buses, ETA and delay (no database)
├── .env.example                Template for .env: the setting names, no passwords
├── .gitignore                  Files Git must never save (secrets, caches)
├── check_secrets.py            Run before a commit: checks no secret is about to be saved
├── create_user.py              Adds a login (username, role, hidden password) to the users table
├── docker-compose.yml          Starts PostgreSQL 16 in Docker
├── load_env.py                 Reads the secrets from .env
├── README.md                   What the project is and how to run it
├── requirements.txt            The Python packages the project needs
└── run_simulation.py           Prints the buses moving, second by second (the demo)
```

## Why it is split this way

**`app/` is one package.** Every import starts from the same place, for example
`from app.main import app`. That's why the server and the tests are both started
from the project folder: `uvicorn app.main:app --reload` and `pytest`.

**`main.py` stays small** (in the finished project; see "Current state"). It only builds the app, creates the tables and plugs in the
routers. It never holds endpoints itself, so it doesn't grow as the API grows.

**`core/` holds what every part of the app shares.**
- `config.py` is the one place that reads settings from `.env`, so no other file has to.
- `security.py` checks the HTTP Basic Auth login against the `users` table. `main.py` puts
  `require_login` on every endpoint, and the endpoints that change data (marked 🔒 in
  `docs/API.md`) also use `require_operator`.

**The connection (`db/`) is kept apart from the tables (`models/`).**
- `database.py` knows *which* database we talk to (PostgreSQL, through the psycopg 3 driver).
- `models/` describes *what* is stored, one file per table, so each table is easy to find.
- Switching to another database only changes `database.py`. The tables stay the same.
- A table is only created if its file is imported. `models/__init__.py` imports every
  table file, so a new table file must be added there too.

**`schemas/` is kept apart from `models/`.** A table and the JSON the API sends
are not always the same. For example, a stop's JSON will include live arrival times that
are not columns in the `stops` table. SQLAlchemy models describe the table, and Pydantic
schemas describe the JSON.

**`routers/` has one file per resource.** The URLs in `docs/API.md` are grouped by
resource (`/api/stops`, `/api/segments`, `/api/routes`, `/api/buses`), and each group
gets its own file. Each file makes an `APIRouter`, and `main.py` plugs it in with
`app.include_router(...)`.

**`services/` holds logic that isn't tied to a web request.** The simulation (moving
buses, Dijkstra for arrival times) doesn't need a URL to run. Keeping it out of the
routers means it can be tested by calling it directly.

**`tests/` sits outside `app/`.** Tests check the app but are not part of it.
`tests/__init__.py` matters: without it, plain `pytest` fails with
`ModuleNotFoundError: No module named 'app'` (checked on 2026-11-18).

**The files at the root work on the whole project.** `docker-compose.yml` starts the
database, `.env.example` lists the settings, and `check_secrets.py`, `create_user.py`, `load_env.py` and
`run_simulation.py` are helper scripts. None of them is part of the server code, so they live next to `README.md`.

## Not in Git (on your PC only)

| What | Why |
| --- | --- |
| `.venv/` | The installed Python packages. Rebuild it with `pip install -r requirements.txt` |
| `.env` | The database password, filled in by hand (copy of `.env.example`) |
| The PostgreSQL data | Lives in Docker's named volume `pgdata`, not in this folder |
| `__pycache__/`, `.pytest_cache/` | Caches Python and pytest create by themselves |

## Current state

Week of Dec 23 (see `docs/PLAN.md`): these files are filled.
- `app/db/database.py`: the connection
- `app/models/`: the 4 transit tables, the `users` table and the hello world's `messages`, one file each
- `app/core/security.py`: password hashing, `require_login` (every endpoint) and `require_operator`
- `create_user.py`: adds a login to the `users` table
- `app/db/seed.py`: the sample data for lines 1 and 16
- `app/core/config.py`: the simulation speed from `.env`
- `app/routers/stops.py`: `GET` and `POST /api/stops`, `GET`, `PATCH` (close/open) and `DELETE /api/stops/{stop_id}`
- `app/routers/buses.py`: `GET` and `POST /api/buses`, `GET` and `DELETE /api/buses/{bus_id}`
- `app/routers/segments.py`: `GET` and `POST /api/segments`, `GET`, `PATCH` (traffic, close/open) and `DELETE /api/segments/{segment_id}`
- `app/routers/routes.py`: `GET` and `POST /api/routes`, `GET` and `DELETE /api/routes/{route_id}`
- `app/schemas/transit.py`: the bodies of the PATCH and POST requests
- `app/services/routing.py`: the graph and Dijkstra
- `app/services/simulation.py`: the moving buses, ETA and delay
- `app/services/clock.py`: the running simulation (started by the lifespan in `main.py`) and `save_change()`, which checks every change to the network before it is saved
- `run_simulation.py`: the demo script

`app/main.py` creates the tables, adds the sample data, starts and stops the simulation clock
(lifespan), plugs in the stops, segments, routes and buses routers, and still holds `GET /api/hello`.

Every file of the finished layout is in place. These files are still empty and get their
code in the step that needs it:

- `app/core/__init__.py`
