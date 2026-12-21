"""The running simulation: the buses in memory, the clock that moves them, and the one lock.

simulation.py has the rules (plain functions, tested without a clock). This file holds the state
the whole server shares, and the background loop that calls step() again and again.
"""

import asyncio
import logging
import threading

from app.core.config import SIMULATION_SPEED
from app.services.simulation import load_network, new_bus, step

logger = logging.getLogger(__name__)

# The one lock. The tick and every endpoint that reads or changes the buses take it, so nobody
# ever sees a tick that is only half done. Hold it only for a moment: no database work inside.
lock = threading.Lock()

# The shared state. Read or change it only while holding the lock.
# The network and the buses are never changed in place: step() makes new buses and
# reload_network() a new network. So a copy taken under the lock stays correct afterwards.
state = {"network": None, "buses": [], "next_bus_id": 1}


# At server start: copy the network from the database into memory. No buses yet.
def start_simulation(session):
    network = load_network(session)
    with lock:
        state["network"] = network
        state["buses"] = []
        state["next_bus_id"] = 1


# After a change in the database (e.g. a traffic jam): read the network again, so the next
# tick and the next ETA use it. The database part runs outside the lock.
def reload_network(session):
    network = load_network(session)
    with lock:
        state["network"] = network


# Puts a new bus at the first stop of the route. Returns the bus, or None if the route doesn't exist.
def add_bus(route_id):
    with lock:
        if route_id not in state["network"].line_names:
            return None
        bus = new_bus(state["next_bus_id"], route_id)
        state["next_bus_id"] += 1
        state["buses"].append(bus)
        return bus


# Takes a bus off the road. Returns True, or False if there is no such bus.
def remove_bus(bus_id):
    with lock:
        for bus in state["buses"]:
            if bus.bus_id == bus_id:
                # A new list, so a snapshot taken before this stays as it was.
                state["buses"] = [other for other in state["buses"] if other.bus_id != bus_id]
                return True
        return False


# Returns (network, buses) as they are right now. Endpoints call this, then work on the copy
# without holding the lock, so the clock never waits for a slow request.
def snapshot():
    with lock:
        return state["network"], list(state["buses"])


# One tick: every bus moves 1 simulated second.
def tick():
    with lock:
        state["buses"] = step(state["buses"], state["network"])


# The clock, started as a background task when the server starts (see main.py).
# await asyncio.sleep() pauses only this loop: the server keeps answering requests meanwhile.
async def run_clock():
    while True:
        await asyncio.sleep(1 / SIMULATION_SPEED)
        try:
            tick()
        except Exception:
            # One bad tick must not stop the clock for good: log it and keep going.
            logger.exception("A simulation tick failed; the clock keeps going")
