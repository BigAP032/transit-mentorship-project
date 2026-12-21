"""The running simulation: the buses in memory, the clock that moves them, and the one lock.

simulation.py has the rules (plain functions, tested without a clock). This file holds the state
the whole server shares, and the background loop that calls step() again and again.
"""

import asyncio
import logging
import threading

from app.core.config import SIMULATION_SPEED
from app.services.simulation import (
    bus_stop_id, find_cut_off_line, load_network, move_to_network, new_bus, step,
)

logger = logging.getLogger(__name__)

# The one lock. The tick and every endpoint that reads or changes the buses take it, so nobody
# ever sees a tick that is only half done. Hold it only for a moment: no database work inside.
lock = threading.Lock()

# Only one change to the network (stops, segments, routes) at a time; see save_change().
change_lock = threading.Lock()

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
    return use_network(load_network(session))


# Swaps in a new network and moves every bus to its place in the new stop lists.
# Returns None, or a message if a bus is in the way (it stands at or drives to a stop the new
# network leaves out, or its line is gone); then nothing changes. Checked under the lock, so no
# tick can slip in between the check and the swap.
def use_network(network):
    with lock:
        old_network = state["network"]
        moved_buses = []
        for bus in state["buses"]:
            moved_bus = move_to_network(bus, old_network, network)
            if moved_bus is None:
                if bus.route_id not in network.line_names:
                    return f"bus {bus.bus_id} still drives line {old_network.line_names[bus.route_id]}"
                stop_id = bus_stop_id(bus, old_network)
                return f"bus {bus.bus_id} stands at or drives to {old_network.stop_names[stop_id]} ({stop_id})"
            moved_buses.append(moved_bus)
        state["buses"] = moved_buses
        state["network"] = network
        return None


# Saves a change to the stops, segments or routes, but only if the buses can still drive with it.
# The caller has changed the session's objects and not committed. This sends the change to
# PostgreSQL without saving it (flush), reads the network as it would be, and runs the checks:
# every line must reach each of its stops (find_cut_off_line), and no bus may be in the way.
# Passed: the running buses switch to the new network and the change is saved (commit).
# Failed: nothing is saved (rollback) and the reason is returned. Returns None when it is saved.
# change_lock lets only one change through at a time, so two changes that are fine alone can't
# together cut a line off. The clock never takes this lock, so it keeps ticking meanwhile.
def save_change(session):
    with change_lock:
        session.flush()
        network = load_network(session)
        problem = find_cut_off_line(network) or use_network(network)
        if problem is not None:
            session.rollback()
            return problem
        try:
            session.commit()
        except Exception:
            # Very rare (e.g. the database went away): put the buses back on what the database has.
            session.rollback()
            reload_network(session)
            raise
        return None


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
