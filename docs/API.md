# API reference

The requests the API accepts and an example response for each.

**Status:** this file is the design. All 17 endpoints are built and tested in the demo build
`D:\Mentorship(demo)`. In this repo (the step-by-step rebuild) these are built so far: `GET /api/stops`,
`GET /api/segments`, `GET /api/segments/{segment_id}`, `PATCH /api/segments/{segment_id}` (🔒 operator only),
`GET /api/routes`, `GET /api/routes/{route_id}`, and since Dec 14 the live simulation: `GET /api/stops/{stop_id}`
(arrivals board), `POST /api/buses` (🔒) and `GET /api/buses/{bus_id}`. Every endpoint needs a login (users in the database).
The simulation runs inside the server: it starts with **no buses**, and every `POST /api/buses` puts one on the road.
A traffic change (#15) reaches the running buses at once. Since Dec 15 every line has its own stops for each
direction (the way back stops on the other side of the street), and the arrivals board shows the next bus of each line.
Since Dec 21 the network can be changed over HTTP: every POST and DELETE below is built (🔒), plus closing and opening
a stop (#18) or a segment (#15). A closed stop or segment is **remembered** (it stays in the database, `is_closed: true`)
and the line gets a **detour** until it is opened again: the shortest open road round it, and the buses stop at every
stop on that road (since Dec 22, evening). A traffic jam never moves a bus off its own road. **Every change is checked before it is saved**:
if a line would be left with no road between two of its stops, lose an end stop, or a bus is in the way, the answer is
`409` and nothing changes.

- Base URL while developing: `http://127.0.0.1:8000` (interactive page: `/docs`)
- All bodies are JSON.
- Simulation speed: `SIMULATION_SPEED` in `.env` (default `1` = real time, `10` = ten times faster, at most `100`).
  All times in the API are simulated seconds. On Windows short waits are rounded up, so speed 10 really runs
  about 9.2x (measured Dec 14).
- Every endpoint needs HTTP Basic Auth. The users live in the `users` table (only a salted scrypt hash of each
  password is stored) and are added with `python create_user.py`.
- login = any user may call it (role `viewer` or `operator`). 🔒 = only an `operator`; a `viewer` gets `403`.
- The paths and status codes follow Microsoft's [Web API design best practices](https://learn.microsoft.com/en-us/azure/architecture/best-practices/api-design).
  Each change made to follow them has a **Why:** note under the endpoint.
- The stops, segments and lines in the examples match the sample data (`app/db/seed.py`): part of lines 1 and 16,
  with real stop names and order, and made-up travel times. On the way back every stop in the middle of a line is a
  twin called `"<name> (opposite)"` (ids 21-37); the end stops are used in both directions. New items, buses and
  traffic are only examples.

## Overview

| # | Method | Path | What it does | Auth | Success | Errors |
|---|---|---|---|---|---|---|
| 1 | GET | `/api/stops` | List all stops | login | 200 | 401 |
| 2 | GET | `/api/stops/{stop_id}` | One stop with its live arrivals board | login | 200 | 401, 404 |
| 3 | GET | `/api/segments` | List all segments | login | 200 | 401 |
| 16 | GET | `/api/segments/{segment_id}` | One segment | login | 200 | 401, 404 |
| 4 | GET | `/api/routes` | List all routes | login | 200 | 401 |
| 5 | GET | `/api/routes/{route_id}` | One route with its stops, in order | login | 200 | 401, 404 |
| 6 | GET | `/api/buses?route_id=1` | Buses on the road right now | login | 200 | 401 |
| 17 | GET | `/api/buses/{bus_id}` | One bus | login | 200 | 401, 404 |
| 7 | POST | `/api/stops` | Add a stop | 🔒 | 201 | 401, 403, 422 |
| 8 | DELETE | `/api/stops/{stop_id}` | Delete a stop for good | 🔒 | 204 | 401, 403, 404, 409 |
| 18 | PATCH | `/api/stops/{stop_id}` | Close a stop or open it again | 🔒 | 200 | 401, 403, 404, 409, 422 |
| 9 | POST | `/api/segments` | Add a segment (graph edge) | 🔒 | 201 | 401, 403, 404, 422 |
| 10 | DELETE | `/api/segments/{segment_id}` | Delete a segment for good | 🔒 | 204 | 401, 403, 404, 409 |
| 11 | POST | `/api/routes` | Add a route (bus line) | 🔒 | 201 | 401, 403, 404, 409, 422 |
| 12 | DELETE | `/api/routes/{route_id}` | Delete a route | 🔒 | 204 | 401, 403, 404, 409 |
| 13 | POST | `/api/buses` | Put a new bus on the road | 🔒 | 201 | 401, 403, 404, 422 |
| 14 | DELETE | `/api/buses/{bus_id}` | Take a bus off the road | 🔒 | 204 | 401, 403, 404 |
| 15 | PATCH | `/api/segments/{segment_id}` | Change the traffic on a segment, close it or open it again | 🔒 | 200 | 401, 403, 404, 409, 422 |

Numbers 1-15 are the original endpoints. 16 and 17 were added so that the `Location` header of #9 and #13 points
to a URL that answers a GET (see the **Why:** notes there). 18 was added on Dec 21 for closing a stop.

---

## Section A: Reading (GET, any login)

### 1. List all stops

`GET /api/stops`

Returns `200 OK`:
```json
[
  { "id": 1, "name": "kv. Yuzhen", "is_closed": false },
  { "id": 2, "name": "Yuzhen Polah", "is_closed": false }
]
```
With no stops in the database it returns `[]`. Closed stops are listed too, with `"is_closed": true` (see #18).

### 2. One stop with its arrivals board

`GET /api/stops/{stop_id}`

Example: `GET /api/stops/4`

Returns `200 OK`:
```json
{
  "stop_id": 4,
  "stop_name": "Asen Hristoforov St",
  "is_closed": false,
  "active_lines": ["1", "16"],
  "arrivals": [
    {
      "bus_id": 2,
      "line_name": "16",
      "direction": 1,
      "towards": "Central Railway Station",
      "eta_minutes": 1,
      "eta_seconds": 115,
      "delay_seconds": 0,
      "is_detouring": false
    },
    {
      "bus_id": 1,
      "line_name": "1",
      "direction": 1,
      "towards": "Trimontium",
      "eta_minutes": 5,
      "eta_seconds": 300,
      "delay_seconds": 75,
      "is_detouring": false
    }
  ]
}
```
- `direction` and `towards`: the direction a bus of this line leaves this stop in (`1` = the way there, `-1` = the way
  back) and the last stop of that direction, like `1 → Trimontium` on a real stop's display. At an end stop it is the
  direction the bus leaves in after its rest.
- `eta_seconds`: seconds until the bus reaches this stop = the bus's `remaining_seconds` + the travel time of every
  segment on its path to this stop + the wait at every stop in between (15 s, or 30 s in heavy traffic).
- `eta_minutes`: the same time in whole minutes, rounded down (115 s = 1 min).
- `delay_seconds`: `max(0, eta_seconds - scheduled_eta_seconds)`. The scheduled time is the same trip with no
  traffic (base times) and 15 s at every route stop, along the route's own stops. So it is the delay **from now on**:
  it does not remember delay the bus built up earlier.
- `is_detouring`: the bus reaches this stop on a detour of its line (#5): this stop is on the detour, or is the stop
  where it ends. The stop where a detour starts is reached the normal way: `false`. For the leg the bus drives now, it
  is what the bus knew when it left (see #6). A bus standing at this stop: `false`.
- `is_closed`: `true` if the stop is closed (#18). A closed stop has no `active_lines` and no `arrivals`.
- `active_lines`: the lines that stop here right now, sorted like numbers, including a line that stops here only
  because of a detour. (The demo build marks such a line as `"<line> (detouring)"`; this repo leaves that out.)
- A bus standing at this stop is listed with `eta_seconds: 0`.
- ETAs cover one whole round trip (there, rest at the end, back): a bus that has just left this stop is listed with
  the time it comes back.
- `arrivals` holds **only the next bus of each line**, sorted by `eta_seconds`, soonest first. So a stop on one line
  has at most one row, a stop on two lines at most two.
- Returns `404` if the stop does not exist.

> **Why:** the path was `/api/stops/{stop_id}/eta`. The guidelines say a URI should name a resource (a noun), and "eta" is
> a calculated value, not a resource. The stop is the resource, so `GET /api/stops/{stop_id}` returns the stop together
> with its arrivals. The same URI is also used by `DELETE` (#8), so one stop has one address.

> **Why one bus per line:** a real stop's display shows the next bus of each line, not every bus on the road. With
> ETAs over a whole round trip, every bus of a line would otherwise be on the board of every stop of that line.

### 3. List all segments

`GET /api/segments`

Returns `200 OK`:
```json
[
  {
    "id": 7,
    "from_stop_id": 4,
    "to_stop_id": 5,
    "base_time_seconds": 60,
    "traffic_multiplier": 1.0,
    "current_traversal_seconds": 60,
    "is_closed": false
  }
]
```
`is_closed`: `true` if the segment is closed (#15): no bus drives on it until it is opened again.

`current_traversal_seconds` = `round(base_time_seconds * traffic_multiplier)`, at least 1. It is calculated, not stored.
Python's `round()` sends .5 to the nearest even number (`22.5` → `22`).

### 16. One segment

`GET /api/segments/{segment_id}`

Returns `200 OK` with one segment in the same shape as #3. Returns `404` if the segment does not exist.

> **Why:** added. `POST /api/segments` (#9) answers with `Location: /api/segments/{id}`. The guidelines say that
> header holds the URI of the new resource, so a GET on that URI should work. Without this endpoint it answered
> `405 Method Not Allowed`.

### 4. List all routes

`GET /api/routes`

Returns `200 OK`:
```json
[
  { "route_id": 1, "line_name": "1", "total_stops": 22 },
  { "route_id": 2, "line_name": "16", "total_stops": 22 }
]
```
`total_stops` counts the different stops of both directions: 12 there + 12 back - the 2 end stops they share.

### 5. One route with its stops, in order

`GET /api/routes/{route_id}`

Example: `GET /api/routes/2`

Returns `200 OK`, the stops of each direction in driving order (only the first stops are shown here; each direction
has 12):
```json
{
  "route_id": 2,
  "line_name": "16",
  "directions": [
    {
      "direction": 1,
      "towards": "Central Railway Station",
      "stops": [
        { "stop_order": 1, "stop_id": 13, "stop_name": "kv. Yuzhen (Last stop)", "is_closed": false },
        { "stop_order": 2, "stop_id": 1, "stop_name": "kv. Yuzhen", "is_closed": false },
        { "stop_order": 3, "stop_id": 2, "stop_name": "Yuzhen Polah", "is_closed": false }
      ],
      "detours": []
    },
    {
      "direction": -1,
      "towards": "kv. Yuzhen (Last stop)",
      "stops": [
        { "stop_order": 1, "stop_id": 20, "stop_name": "Central Railway Station", "is_closed": false },
        { "stop_order": 2, "stop_id": 31, "stop_name": "Stomatologichen Fakultet (opposite)", "is_closed": false }
      ],
      "detours": []
    }
  ]
}
```
- `direction`: `1` = the way there, `-1` = the way back. `towards`: the last stop of that direction.
- The way back starts at the last stop of the way there and ends at its first stop.
- A closed stop is still listed, with `"is_closed": true`: the route remembers it, and the buses stop there again once
  it is opened (#18).
- `detours`: where the line can't drive its own road right now, because a stop (#18) or a segment (#15) on it is
  closed. Empty when nothing on the line is closed. Example, with Yuzhen Polah (2) closed and a new stop "Side Street"
  with roads from kv. Yuzhen and to CDG Valentina:
  ```json
  "detours": [
    {
      "from_stop": { "stop_id": 1, "stop_name": "kv. Yuzhen" },
      "to_stop": { "stop_id": 3, "stop_name": "CDG Valentina" },
      "closed_stops": [ { "stop_id": 2, "stop_name": "Yuzhen Polah" } ],
      "through_stops": [ { "stop_id": 38, "stop_name": "Side Street" } ],
      "message": "Detour from kv. Yuzhen to CDG Valentina through stop Side Street"
    }
  ]
  ```
  - `from_stop`, `to_stop`: the open stops of the line where the detour starts and ends.
  - `closed_stops`: the closed stops of the line it drives round; `[]` if only a segment is closed.
  - `through_stops`: the stops on the detour, in driving order. The bus **stops at each of them** like at its own
    stops, and their boards (#2) show the line. `[]` if the detour is one direct road.
  - `message`: the same in one sentence, for people ("through stop X" / "through stops X, Y"; nothing after
    `to_stop` on a direct road). Programs should read the fields, not the sentence.
  - The detour is the shortest open road with **no traffic** (base times), so a jam never moves it.
- Returns `404` if the route does not exist.

> **Why separate stops for each direction:** a real bus going back stops on the other side of the street, at a
> different stop. GTFS, the format cities publish their timetables in, has an optional `direction_id` (0 or 1) that
> "provides a way to separate trips by direction", and its best practices say the two directions of a route should
> not be separate `route_id`s, and a stop should be placed "on the correct side of the street". So here one route
> has a `direction` column in `route_stops` (1 or -1), and each direction lists its own stops in order.
> (Sources: gtfs.org Schedule reference, `trips.txt`; Schedule best practices, `route_id` and `stop_lat`/`stop_lon`.)

> **Why detours look like this:** GTFS-Realtime (the live data feed transit apps read) describes a detour by the stop
> where it starts and the stop where it ends, and its `TripModifications` lists "replacement stops" that "will now be
> visited by the trip". MobilityData's alert template is "Route {route} is detoured between {start stop} and
> {end stop}". RFC 9457 (error bodies) says programs "SHOULD NOT parse" the human-readable text, so the same
> information is in fields too. (Sources: gtfs.org TripModifications; MobilityData service alerts use cases; RFC 9457.)

> **Why:** the path was `/api/routes/{route_id}/stops`. The guidelines organise URIs as collection (`/routes`) and item
> (`/routes/1`). There was no URI for one route on its own, even though `DELETE /api/routes/{route_id}` (#12) uses it.
> The ordered stops are part of what a route is, so they belong in the route's own response. This matches #2.

### 6. Buses on the road right now

`GET /api/buses?route_id=1`

`route_id` is an optional filter. Without it, all buses are returned. A `route_id` with no buses returns `[]`.

Returns `200 OK`:
```json
[
  {
    "bus_id": 1,
    "route_id": 1,
    "line_name": "1",
    "status": "MOVING",
    "direction": 1,
    "towards": "Trimontium",
    "current_stop_id": null,
    "from_stop_name": "kv. Yuzhen",
    "to_stop_name": "Yuzhen Polah",
    "seconds_left": 45,
    "is_detouring": false
  },
  {
    "bus_id": 3,
    "route_id": 1,
    "line_name": "1",
    "status": "AT_STOP",
    "direction": 1,
    "towards": "Trimontium",
    "current_stop_id": 1,
    "from_stop_name": "kv. Yuzhen",
    "to_stop_name": "Yuzhen Polah",
    "seconds_left": 15,
    "is_detouring": false
  }
]
```
- `status`: `MOVING` (driving to the next stop of its line) or `AT_STOP` (waiting at a stop). There is no `BROKEN`
  status; a bus is taken off the road with `DELETE /api/buses/{bus_id}` (#14).
- `direction`: `1` = the way there, `-1` = the way back (on the other side of the street, with its own stops).
  `towards`: the last stop of the direction it drives in now.
- `MOVING`: it drives from `from_stop_name` to `to_stop_name`; `current_stop_id` is `null`.
- `AT_STOP`: `current_stop_id` is set, `from_stop_name` is the stop it stands at, `to_stop_name` is the stop of its
  line it drives to next.
- `seconds_left`: simulated seconds left of the wait (`AT_STOP`) or of the drive (`MOVING`).
- `is_detouring`: `true` while the bus is on a detour of its line (#5): from when it leaves the stop where the detour
  starts until it reaches the stop where it ends, also while it waits at a stop on the detour. Decided when the bus
  leaves a stop and kept until it arrives, like the leg's time. If the detour ends while the bus is on it (the closed
  stop opens again), the bus drives straight on to the detour's last stop without stopping on the way, and is still
  `true` until it gets there. A traffic jam never makes it `true`: a bus keeps to its own road and is only slower.
- No shifts yet: a bus drives its line there and back until the server stops. (The demo build has
  `trips_remaining` and `current_segment_id` too; this repo leaves them out for now.)

> **Why:** the `route_id` filter stays in the query string, which is how the guidelines say to filter a collection.

### 17. One bus

`GET /api/buses/{bus_id}`

Returns `200 OK` with one bus in the same shape as #6. Returns `404` if there is no such bus (or its shift ended).

> **Why:** added, for the same reason as #16: `POST /api/buses` (#13) answers with `Location: /api/buses/{bus_id}`.

---

## Section B: Building the network (POST / DELETE, 🔒)

### 7. Add a stop

`POST /api/stops`

Request body:
```json
{
  "name": "Plovdiv Airport"
}
```
Returns `201 Created` with the header `Location: /api/stops/38`:
```json
{
  "id": 38,
  "name": "Plovdiv Airport",
  "is_closed": false
}
```
- Spaces at the start and end of `name` are removed. Then it must be 1-100 characters, so `""` and `"   "` are `422`.

> **Why:** the `Location` header was added. The guidelines say a `201` response includes the URI of the new resource
> in the `Location` header, so the client knows where to find it without building the URI itself.
> The same applies to every POST below (#9, #11, #13).

### 8. Delete a stop

`DELETE /api/stops/{stop_id}`

Deletes the stop for good, e.g. one added by mistake. To take a stop out of service for a while, close it (#18):
then it is remembered.

Returns `204 No Content` with an empty body. Returns `404` if the stop does not exist, `409` if a segment or a route
still uses it (so no bus can stand at it or drive to it either).

> **Why:** this returned `200` with a message before. The guidelines list `204 No Content` for a successful delete:
> the resource is gone, so there is nothing to send back. The same applies to every DELETE below (#10, #12, #14).

### 9. Add a segment (an edge in the graph)

`POST /api/segments`

Request body:
```json
{
  "from_stop_id": 4,
  "to_stop_id": 5,
  "base_time_seconds": 60,
  "traffic_multiplier": 1.0
}
```
Returns `201 Created` with the header `Location: /api/segments/40`:
```json
{
  "id": 40,
  "from_stop_id": 4,
  "to_stop_id": 5,
  "base_time_seconds": 60,
  "traffic_multiplier": 1.0,
  "current_traversal_seconds": 60,
  "is_closed": false
}
```
- A segment is one-way. A two-way street is two segments.
- `traffic_multiplier` is optional (default `1.0`).
- Returns `404` if either stop does not exist.
- Returns `422` if `base_time_seconds` is not above 0, `traffic_multiplier` is outside 0.1-20.0,
  `from_stop_id` equals `to_stop_id` (a self-loop), or the body has an unknown field.

### 10. Delete a segment

`DELETE /api/segments/{segment_id}`

Deletes the segment for good, e.g. one added by mistake. For a street closed for a while, close it instead (#15):
then it is remembered. The segment is removed from the in-memory graph at once. If a line used it, the line gets a
detour round it (#5), as if it were closed. A bus already driving on it finishes it.

Returns `204 No Content` with an empty body. Returns `404` if the segment does not exist, `409` if a line would be
left with no road between two of its stops.

### 11. Add a route (a bus line)

`POST /api/routes`

Request body, the line name and the stop ids of each direction in driving order:
```json
{
  "line_name": "5",
  "stops_there": [38, 39, 40],
  "stops_back": [40, 38]
}
```
Returns `201 Created` with the header `Location: /api/routes/3` and the route in the same shape as #5:
```json
{
  "route_id": 3,
  "line_name": "5",
  "directions": [
    { "direction": 1, "towards": "C", "stops": [
      { "stop_order": 1, "stop_id": 38, "stop_name": "A", "is_closed": false },
      { "stop_order": 2, "stop_id": 39, "stop_name": "B", "is_closed": false },
      { "stop_order": 3, "stop_id": 40, "stop_name": "C", "is_closed": false } ] },
    { "direction": -1, "towards": "A", "stops": [
      { "stop_order": 1, "stop_id": 40, "stop_name": "C", "is_closed": false },
      { "stop_order": 2, "stop_id": 38, "stop_name": "A", "is_closed": false } ] }
  ]
}
```
- The bus turns at the end stops, so `stops_back` starts where `stops_there` ends and ends where it starts.
- Returns `404` if any stop id does not exist.
- Returns `422` if `line_name` is blank or longer than 50 characters, a direction has fewer than 2 stops, a stop
  appears more than once in a direction, the end stops don't meet, or the body has an unknown field.
- Returns `409` (nothing is saved) if there is no segment from a stop to the next one, e.g. `{"detail": "Not saved,
  because there is no segment from kv. Yuzhen (1) to CDG Valentina (3)"}`, or an end stop is closed. A line drives its
  own segments; a way through other stops is only a detour, for when something on the line is closed.

### 12. Delete a route

`DELETE /api/routes/{route_id}`

Returns `204 No Content` with an empty body.

Returns `404` if the route does not exist, `409` if a bus is still driving on the route: take its buses off the road
first (#14). Its stops stay; only the route and its list of stops are deleted. After that, `POST /api/buses` for it is
`404`.

Note (demo build only): there the dispatcher keeps 5 buses on every route, so a route in service always answers
`409`; delete its buses and then the route before the next dispatch (at most 120 s later). This repo has no dispatcher.

---

## Section C: Live simulation and traffic control (POST / PATCH / DELETE, 🔒)

### 13. Put a new bus on the road

`POST /api/buses`

Request body:
```json
{
  "route_id": 1
}
```
Returns `201 Created` with the header `Location: /api/buses/11`. The bus is created in memory at the first stop of its
route, where it waits 15 s like at any stop. The body has the same shape as #6:
```json
{
  "bus_id": 11,
  "route_id": 1,
  "line_name": "1",
  "status": "AT_STOP",
  "direction": 1,
  "towards": "Trimontium",
  "current_stop_id": 1,
  "from_stop_name": "kv. Yuzhen",
  "to_stop_name": "Yuzhen Polah",
  "seconds_left": 15,
  "is_detouring": false
}
```
Returns `404` if the route does not exist.

### 14. Take a bus off the road

`DELETE /api/buses/{bus_id}`

Returns `204 No Content` with an empty body. Returns `404` if the bus does not exist.
This repo has no dispatcher, so the bus is not replaced (in the demo build the dispatcher replaces it at its next round).

### 15. Change the traffic on a segment (traffic jam)

`PATCH /api/segments/{segment_id}`

Request body, only the fields that change: the traffic, closing the segment (`"is_closed": true`, the street is closed
for a while) or opening it again (`false`), or both:
```json
{
  "traffic_multiplier": 2.5
}
```
Returns `200 OK` with the updated segment:
```json
{
  "id": 7,
  "from_stop_id": 4,
  "to_stop_id": 5,
  "base_time_seconds": 60,
  "traffic_multiplier": 2.5,
  "current_traversal_seconds": 150,
  "is_closed": false
}
```
- Returns `404` if the segment does not exist, `422` if `traffic_multiplier` is outside 0.1-20.0, the body is empty,
  or it has an unknown field (so a typo is not silently ignored).
- A closed segment stays in the database. Its stops stay open; the line gets a detour between them (#5): the shortest
  open road, and the buses stop at every stop on it.
- A jam does not move the buses to another road: they keep to their own segment and are only slower.
- Returns `409` (nothing changes) if closing it would leave a line with no road between two of its stops, e.g.
  `{"detail": "Not saved, because line 1 would have no road from CDG Valentina (3) to Asen Hristoforov St (4)"}`.
- The database and the in-memory graph change at once. A bus already on the segment keeps the time it started with.

> **Why:** the path was `/api/segments/{segment_id}/traffic`. The guidelines say PATCH is sent to the URI of the
> resource itself, and the body lists only the fields to change (a "merge patch"). `traffic` is a field of the segment,
> not a separate resource. The response is the same shape as the segment in #3 and #9, so the client reads one format.

### 18. Close a stop or open it again

`PATCH /api/stops/{stop_id}`

Request body:
```json
{
  "is_closed": true
}
```
Returns `200 OK` with the stop: `{ "id": 2, "name": "Yuzhen Polah", "is_closed": true }`.

- A closed stop is **remembered**: it stays in the database and in its routes' stop lists (#5 shows it with
  `"is_closed": true`).
- The buses neither stop at it nor drive through it: every segment into or out of it counts as closed too (the
  segments themselves don't change). The line gets a detour (#5) from the stop before it to the stop after it: the
  shortest open road (no traffic), and the buses stop at every stop on it.
- `{"is_closed": false}` opens it again: the detour ends, and the buses drive their own road and stop there again. A
  bus driving to or waiting at a stop of the detour drives straight on to the detour's last stop.
- The check runs both ways. Closing or opening is `409` (nothing changes) if:
  - a line would be left with no road between two of its open stops, also a line that only drives through this stop,
    e.g. `{"detail": "Not saved, because line 1 would have no road from kv. Yuzhen (1) to CDG Valentina (3)"}`;
    opening a stop whose roads were deleted meanwhile is refused the same way;
  - it is an end stop of a line (the bus turns there);
  - a bus stands at it or drives to it: `{"detail": "Not saved, because bus 1 stands at or drives to Yuzhen Polah (2)"}`.
    Try again when the bus has left;
  - the detour would pass a stop the line already stops at in that direction (the bus would stop there twice):
    `{"detail": "Not saved, because line 1 would stop at Asen Hristoforov St (4) twice, on a detour"}`.
- Returns `404` if the stop does not exist, `422` if the body is not `{"is_closed": true|false}`.

> **Why PATCH and not DELETE:** the stop is not gone, one of its fields changes, and PATCH sends only the fields that
> change (the same as #15). So closing can be undone, and nothing about the stop is lost.

---

## Simulation rules

| Rule | Value |
|---|---|
| Clock | one tick per second (asyncio background task) |
| Segment time | `round(base_time_seconds * traffic_multiplier)`, at least 1 s |
| Wait at an intermediate stop | 15 s; 30 s ("rush hour") if the segment just driven or the next one has `traffic_multiplier > 1.0` |
| Stops of each direction | the way there and the way back have their own stops (the other side of the street); the two end stops are shared |
| Rest at the end of the line | 60 s, then the bus drives back on the other direction's stops (`direction` flips) |
| Shift | 10 single trips (5 there + 5 back), then the bus leaves the road |
| Road between two route stops | this repo: the segment from one to the next (a line is made of its own segments); a jam only makes it slower. Demo build: Dijkstra on `current_traversal_seconds` |
| Detour (this repo) | only when a stop or segment on the line is closed: the shortest open road between the two open stops round it (Dijkstra on base times; on a tie the path with fewer segments wins), and the bus stops at every stop on it |
| No path at all | demo build: the bus waits at its stop and tries again every second. This repo: a change that would leave a line with no path is refused (`409`), so it can't happen |
| Closed stop (this repo) | stays on its routes; buses neither stop at it nor drive through it (its segments count as closed); the line gets a detour |
| Closed segment (this repo) | stays in the database; no bus drives on it; a bus already on it finishes it |
| Checks before a change (this repo) | every line keeps both end stops and a road between each two of its open stops, no detour makes a line stop at a stop twice, and no bus stands at or drives to a stop that would close; one change at a time |
| Dispatcher | 5 buses per route; 1 bus per route at startup, then 1 more every 120 s until there are 5 |

## Error responses

Every error uses the same shape (FastAPI's default):
```json
{ "detail": "Stop 99 not found" }
```

| Status | When |
|---|---|
| `401 Unauthorized` | Any endpoint was called with no login or a wrong one (the same answer for a wrong username and a wrong password). The reply carries the header `WWW-Authenticate: Basic`. |
| `403 Forbidden` | The login is right, but a `viewer` called a 🔒 endpoint: only an `operator` may change data. |
| `404 Not Found` | The id in the path or body does not exist. |
| `409 Conflict` | The request clashes with the current state, e.g. deleting a stop that a route still uses. |
| `422 Unprocessable Entity` | The body breaks a rule, e.g. a blank `name`, `base_time_seconds` of 0, or a self-loop. FastAPI sends this by itself. |

## Where the data lives

| Data | Stored in | Survives a restart? |
|---|---|---|
| Stops, segments, routes | PostgreSQL 16 in Docker (named volume `pgdata`) | yes |
| Graph (adjacency list) | memory, rebuilt from the database at startup and after every change | rebuilt |
| Buses and their positions | memory only | no (post them again after a restart) |

## Ideas for later (not built)

**Breakdowns.** A `BROKEN` status (`PATCH /api/buses/{bus_id}` with `{ "status": "BROKEN" }`): the bus stops, its trip
is not covered, and the next bus on the line shows a notice like "The previous bus broke down, this is the next one".
The fixed fleet (5 per route) and the headway dispatcher that this needs are built.

## Open questions for the mentor

1. ~~`active_lines` mixes a name and a note in one string (`"16 (detouring)"`). Would a list of objects like `{ "line_name": "16", "is_detouring": true }` be cleaner?~~
   Decided Dec 22: this repo leaves `"(detouring)"` out of `active_lines`; each arrival and each bus has its own `is_detouring`.
   Later on Dec 22: a detour now stops at the stops on its way, and `GET /api/routes/{id}` lists each detour (#5).
2. ~~Should deleting a stop that is still in use be refused (`409`), or should it also delete the segments and route entries that use it?~~
   Decided Dec 21: refused (`409`). To take a stop out of service, close it (#18): it is remembered and can be opened again.
3. ~~Is one shared admin login enough for Basic Auth, or should there be user accounts?~~ Answered Dec 14: user
   accounts in a `users` table, with the roles `viewer` (may read) and `operator` (may also change data).
