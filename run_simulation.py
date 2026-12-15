"""Shows the simulation: one bus on each line, printed second by second.

Start PostgreSQL first (docker compose up -d), then run from the project folder:
    python run_simulation.py

To see a delay, add a traffic jam first: start the server, open http://127.0.0.1:8000/docs
and send PATCH /api/segments/3 with {"traffic_multiplier": 2.5}. The script reads the
network once when it starts, so run it again after every change.
"""

from sqlalchemy.orm import Session

from app.db.database import engine
from app.services.simulation import eta_and_delay, load_network, new_bus, step

SECONDS = 420  # how many seconds to show
WATCHED_STOP = "Asen Hristoforov St"  # a stop on both lines

# 1. Copy the network from PostgreSQL, once.
with Session(engine) as session:
    network = load_network(session)
stop_ids = {name: stop_id for stop_id, name in network.stop_names.items()}
watched_stop_id = stop_ids[WATCHED_STOP]

# 2. One bus at the first stop of each line.
buses = [new_bus(bus_id, route_id) for bus_id, route_id in enumerate(network.line_names, start=1)]

# 3. Every second: print where each bus is and its ETA at the watched stop, then move the buses.
for second in range(SECONDS + 1):
    for bus in buses:
        line = network.line_names[bus.route_id]
        stops = network.route_stops[(bus.route_id, bus.direction)]
        stop_name = network.stop_names[stops[bus.stop_index]]
        if bus.status == "AT_STOP":
            where = f"waiting at {stop_name}, {bus.seconds_left} s left"
        else:
            where = f"driving to {stop_name}, {bus.seconds_left} s left"
        result = eta_and_delay(bus, watched_stop_id, network)
        if result is None:
            eta_text = "not on this line"
        else:
            eta, delay = result
            eta_text = f"ETA {eta} s, delay {delay} s"
        print(f"{second:3} s | line {line:2} | {where:50} | {WATCHED_STOP}: {eta_text}")
    buses = step(buses, network)
