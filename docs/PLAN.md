# Build plan until the end of 2026

**Stack:** Python (FastAPI, SQLAlchemy 2.0, Pydantic v2, pytest), PostgreSQL 16 in Docker.
**Mentor meetings:** every Wednesday at 15:00.
**The API design** (what we are building towards) is in [API.md](API.md).

## The approach: core first
We build the parts that do the work first, then make them reachable over HTTP, then protect them:

**classes (tables) → algorithm → simulation → requests → auth**

Rules for every week:
- The week ends with something that **runs**: a test, a script or an endpoint, shown at the meeting.
- The core functions return exactly what `API.md` describes, so an endpoint only reads the input, calls the
  function and returns the result.
- Each piece goes straight into its own file in the standard layout (FastAPI's "Bigger Applications – Multiple
  Files"). A file gets content only in the week its piece is built.
- Tests pass, then commit.

## Weekly schedule
| Meeting | Build | Files | Show at the meeting |
|---|---|---|---|
| **Wed Nov 25** | 4 tables (Stop, Segment, Route, RouteStop), 3 sample stops, `GET /api/stops` | `db/database.py`, `db/models.py`, `routers/stops.py` | Stops listed from PostgreSQL |
| **Wed Dec 2** | Lines 1 and 16 as sample data, graph, Dijkstra | `db/seed.py`, `services/routing.py` (both new) | Test: shortest travel time between two stops |
| **Wed Dec 9** | ETA + delay calculation, simulation *step* (one tick = buses move 1 s); traffic jam `PATCH /api/segments/{id}` + GET segments and routes | `services/simulation.py`, `routers/segments.py`, `routers/routes.py`, `run_simulation.py` | Script printing buses moving tick by tick; a traffic jam causes a delay |
| **Wed Dec 16** | **Requests:** GET endpoints, simulation loop running inside the server. Built Dec 14: the clock (lifespan + one lock, `SIMULATION_SPEED` setting), the arrivals board, `POST /api/buses` and `GET /api/buses/{id}`. Built Dec 15: separate stops for each direction (the way back on the other side of the street), ETAs over a whole round trip, the board shows the next bus of each line with `towards`; still to do: `GET /api/buses` (#6), `DELETE /api/buses/{id}` (#14) | `routers/*.py`, `schemas/transit.py`, `services/clock.py`, `core/config.py` | **MVP:** live arrivals board at `GET /api/stops/{id}` |
| **Wed Dec 23** | POST / DELETE (add and remove stops, segments, routes, buses). Built Dec 21: all of them, plus `GET /api/buses` (#6); **closing and opening** stops and segments (`PATCH`, `is_closed`): a closed one is remembered and the buses take the fastest other road; **every change is checked before it is saved** (409 if a line would be cut off, lose an end stop, or a bus is in the way); every write endpoint is operator-only | `routers/*.py`, `services/clock.py` (`save_change`), `services/simulation.py` (`build_network`, `find_cut_off_line`), `models/stop.py` + `segment.py` (`is_closed`) | Close a stop → 409 (no detour) → add a detour → close it → the bus drives around → open it again |
| **Wed Dec 30** *(flexible)* | Buffer. (`require_operator` on the other write endpoints: done Dec 21 with each endpoint.) | | |

If a holiday cancels Dec 23 or Dec 30, that work moves to January. **The MVP on Dec 16 is the target that matters.**

## How we ended up with this plan
These are the challenges I ran into while making this plan, and how each one was settled.

1. **I didn't know the usual process for building a service.**
   - The common steps: design the API → walking skeleton → features → auth/config → core logic → hardening.
   - `API.md` is the design and the hello world is the walking skeleton, so the next step was building features.
2. **Picking an order.** Three options were compared:
   - vertical slices (one feature fully working each week)
   - layer by layer (all tables, then all schemas, …, tests last; little to show for weeks)
   - the old 12-week plan (runs into January and adds a map page)

   I proposed my own order: core first, then requests, then auth.
3. **"Is core first naive?"** No, it's a recognised way to build software. It finds the hard part (Dijkstra and the
   simulation) early, and the logic can be tested without a server. The two risks have fixes built into the plan:
   - nothing to show over HTTP for a few weeks → show tests and scripts instead
   - the simulation needs the server to run → build the step function first, wire the loop in on Dec 16
4. **"Will this guarantee success?"** No order does. What makes it work:
   - something runs every week
   - scope stays small (the 17 endpoints in `API.md` are the ceiling)
   - every piece can be explained to the mentor before moving on
5. **"Is the API easy once the core exists?"** Yes, if the core returns what `API.md` describes: each endpoint is
   about 3 lines. The non-trivial parts are running the simulation loop inside the server and letting requests read
   buses while the loop moves them. That's why Dec 16 is reserved for them.
6. **One file vs. the folder layout.** At first everything was going to stay in `main.py` and move later. That's not
   how programmers usually work, and moving code mid-December would cost time.
   - Decision: use the standard layout from now on, filling a file only when its piece exists.
   - This keeps the Nov 18 lesson: the 7-file hello world was too much to explain at once.
7. **6 meetings, with holidays unknown.** Dec 23 and Dec 30 are marked flexible. The plan aims for the MVP on Dec 16.
8. **Something small for Nov 25.** `GET /api/stops` reading 3 stops from PostgreSQL: a real new endpoint, with little to explain.

## Challenges still to come
| When | Challenge | How we deal with it |
|---|---|---|
| Nov 25 → | **Changing a table later.** `create_all` only makes missing tables; it doesn't add a column to an existing one. | While building: drop and recreate the dev tables (ask first, the sample data is re-seeded). If it happens often, add Alembic (a migration tool; ask before installing). |
| Nov 25 → | **Tests use the dev database.** Tests and manual tries share the same data. | Fine for now. Since Dec 21 tests change data: each test deletes what it added in a `finally` block (and opens everything again), so the sample data stays the same. A separate test database is still an option. |
| Dec 2 | **No real Plovdiv data.** Plovdiv publishes no open transit data. | Real stop names (in English) and order for part of lines 1 and 16. Made-up travel times, marked as sample data. |
| Dec 2 | **Is Dijkstra correct?** | Test it on a tiny graph worked out by hand first (3–4 stops), then on lines 1 and 16. Segments are one-way; a two-way street is two segments. |
| Dec 9 | **Testing something that changes every second.** | The step function takes the state and returns the next state, so a test runs 5 ticks and checks the exact positions. No real clock. |
| Dec 16 | **Running the loop inside the server.** | FastAPI's lifespan starts one asyncio task. Buses live in memory, with no database query on every tick. |
| Dec 16 | **Requests reading buses while the loop moves them.** | Endpoints are normal `def` functions, so FastAPI runs them on worker threads while the clock runs on the event loop: a request and a tick **can** run at the same moment. One `threading.Lock` around the tick and around every endpoint that reads or changes buses. (Measured on Dec 6: without the lock, a request saw a half-finished tick in 2 of 300 tries.) |
| Dec 16 | **A traffic change must reach the running buses.** `API.md` #15 promises the in-memory graph changes at once; today the `PATCH` only writes to the database. | After a successful `PATCH`, rebuild the in-memory graph from the database, inside the same lock as the tick. A bus already on the segment keeps its time. |
| Dec 23 | **Graph out of date after adding/deleting a segment.** | Rebuild the graph from the database after every change, as `API.md` describes. Done Dec 21: `save_change()` reads the network as it would be, checks it, then swaps it in. |
| Dec 23 | **A change that breaks a line** (a deleted road with no other way, a closed end stop). | Done Dec 21: check before saving (`find_cut_off_line`); refused changes are rolled back (409). One change at a time (`change_lock`), so two changes that are fine alone can't together cut a line. |
| Dec 23 | **Buses keep their place by position in the stop list**, and closing a stop shifts the list. | Done Dec 21: after every change each bus is looked up again by stop id (`move_to_network`); a bus remembers the stop it left from. |
| Dec 30 | **Adding auth at the end.** | One `Depends(require_operator)` per write endpoint. Users and hashed passwords live in the `users` table (done Dec 14), added with `create_user.py`. |
| Any week | **A week runs late.** | Dec 30 is the buffer. Cut extras before cutting the MVP. |
| Any week | **Explaining it to the mentor.** | Every file has one job, describable in one sentence. The finished build in `D:\Mentorship(demo)` is a reference, not something to copy blindly. |
| Any week | **Scope creep** (map page, breakdowns, extra endpoints). | Not before 2027. Write ideas under "Ideas for later" in `API.md`. |

## Calculation idea
- The network is a graph: stops are nodes, segments are edges.
- Segment time = `base_time_seconds * traffic_multiplier`
- ETA = seconds left now + for every leg (one stop of the line to the next) the Dijkstra time, plus a 15 s wait at every stop in between
- Delay = predicted arrival - scheduled arrival
