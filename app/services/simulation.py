"""The bus simulation: buses move one second at a time, and each bus gets an ETA and a delay.

It works on a copy of the network kept in memory (Network), so it needs no database while it
runs. The tests use the same functions on a small network made up by hand.
"""

from copy import copy
from dataclasses import dataclass

from sqlalchemy import select

from app.models import Route, RouteStop, Segment, Stop
from app.services.routing import build_graph, shortest_path

STOP_WAIT_SECONDS = 15  # the wait at every stop
END_OF_LINE_REST_SECONDS = 60  # the rest at the last stop, before driving back


# The network the buses drive on: a copy of the database, kept in memory.
@dataclass
class Network:
    graph: dict  # {stop_id: [(next_stop_id, seconds with traffic), ...]}
    base_graph: dict  # the same, with no traffic (base times)
    route_stops: dict  # {route_id: [stop_id, ...]} in driving order
    stop_names: dict  # {stop_id: name}
    line_names: dict  # {route_id: line name, e.g. "16"}


# One bus. A "leg" is the drive from one stop of its line to the next.
# seconds_left counts down: the rest of the wait (AT_STOP) or of the leg (MOVING).
@dataclass
class Bus:
    bus_id: int
    route_id: int
    direction: int  # 1 = towards the last stop, -1 = back towards the first stop
    status: str  # "AT_STOP" or "MOVING"
    stop_index: int  # place in the line's stop list: where it stands, or where it drives to
    seconds_left: int
    leg_seconds: int = 0  # how long the current leg takes, with traffic
    leg_base_seconds: int = 0  # how long the current leg takes with no traffic


# Copies the network from the database. Called once; after that the buses only use the copy.
def load_network(session):
    segments = session.scalars(select(Segment)).all()  # a list, because it is used twice below
    route_stops = {}
    in_order = select(RouteStop).order_by(RouteStop.route_id, RouteStop.stop_order)
    for route_stop in session.scalars(in_order):
        route_stops.setdefault(route_stop.route_id, []).append(route_stop.stop_id)
    return Network(
        graph=build_graph(segments),
        base_graph=build_graph(segments, with_traffic=False),
        route_stops=route_stops,
        stop_names={stop.id: stop.name for stop in session.scalars(select(Stop))},
        line_names={route.id: route.line_name for route in session.scalars(select(Route))},
    )


# A new bus at the first stop of its line. It waits there first, like at any stop.
def new_bus(bus_id, route_id):
    return Bus(
        bus_id=bus_id, route_id=route_id, direction=1, status="AT_STOP",
        stop_index=0, seconds_left=STOP_WAIT_SECONDS,
    )


# Seconds to drive from one stop to another, on the fastest path (Dijkstra).
def drive_seconds(graph, from_stop_id, to_stop_id):
    return shortest_path(graph, from_stop_id, to_stop_id)[0]  # [0] = seconds, [1] = the stops


# True if the line has no next stop in this direction: the bus is at the end of its line.
def is_last_stop(stop_index, direction, stops):
    next_index = stop_index + direction
    return next_index < 0 or next_index >= len(stops)


# One second for every bus. Returns the new buses; the old list is not changed.
def step(buses, network):
    return [move_bus(bus, network) for bus in buses]


# One second for one bus: count down, and when the time is up, arrive or drive off.
def move_bus(bus, network):
    bus = copy(bus)  # change a copy, so the old state stays as it was
    bus.seconds_left -= 1
    if bus.seconds_left > 0:
        return bus

    stops = network.route_stops[bus.route_id]
    if bus.status == "MOVING":
        # It has arrived at the stop it was driving to.
        bus.status = "AT_STOP"
        if is_last_stop(bus.stop_index, bus.direction, stops):
            bus.direction = -bus.direction  # rest, then drive back the other way
            bus.seconds_left = END_OF_LINE_REST_SECONDS
        else:
            bus.seconds_left = STOP_WAIT_SECONDS
    else:
        # The wait is over: drive to the next stop of the line. The leg's time is fixed
        # now, so a traffic jam added later only slows down the legs after this one.
        from_stop_id = stops[bus.stop_index]
        bus.stop_index += bus.direction
        to_stop_id = stops[bus.stop_index]
        bus.status = "MOVING"
        bus.leg_seconds = drive_seconds(network.graph, from_stop_id, to_stop_id)
        bus.leg_base_seconds = drive_seconds(network.base_graph, from_stop_id, to_stop_id)
        bus.seconds_left = bus.leg_seconds
    return bus


# Seconds until the bus reaches each stop ahead, up to the end of its line: {stop_id: seconds}.
# with_traffic=False gives the same trip with no traffic (used for the delay).
def arrival_times(bus, network, with_traffic=True):
    graph = network.graph if with_traffic else network.base_graph
    stops = network.route_stops[bus.route_id]
    index = bus.stop_index
    seconds = bus.seconds_left  # the rest of the wait, or of the leg
    if bus.status == "MOVING" and not with_traffic:
        # The rest of the leg at normal speed. Example: 75 s are left of a jammed leg that
        # takes 150 s, and 60 s with no traffic, so 75 * 60 / 150 = 30 s.
        seconds = round(bus.seconds_left * bus.leg_base_seconds / bus.leg_seconds)

    if bus.status == "AT_STOP":
        times = {stops[index]: 0}  # it stands here now
    else:
        times = {stops[index]: seconds}  # it gets there when the leg is over...
        seconds += STOP_WAIT_SECONDS  # ...and then waits there

    # Every next stop: drive there, then wait there.
    while not is_last_stop(index, bus.direction, stops):
        next_index = index + bus.direction
        seconds += drive_seconds(graph, stops[index], stops[next_index])
        times[stops[next_index]] = seconds
        seconds += STOP_WAIT_SECONDS
        index = next_index
    return times


# The ETA and delay of a bus at one stop: (eta_seconds, delay_seconds), or None if the bus
# doesn't get there before the end of its line.
# Delay = ETA - the same trip with no traffic, never below 0 (the delay "from now on", docs/API.md).
def eta_and_delay(bus, stop_id, network):
    eta = arrival_times(bus, network).get(stop_id)
    if eta is None:
        return None
    no_traffic = arrival_times(bus, network, with_traffic=False)[stop_id]
    return eta, max(0, eta - no_traffic)
