"""The bus simulation: buses move one second at a time, and each bus gets an ETA and a delay.

It works on a copy of the network kept in memory (Network), so it needs no database while it
runs. The tests use the same functions on a small network made up by hand.
"""

from copy import copy
from dataclasses import dataclass, field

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
    route_stops: dict  # {(route_id, direction): [stop_id, ...]} in driving order
    stop_names: dict  # {stop_id: name}, every stop, closed ones too
    line_names: dict  # {route_id: line name, e.g. "16"}
    closed_stops: frozenset = frozenset()  # ids of the closed stops (left out of graph and route_stops)
    detours: dict = field(default_factory=dict)  # {(route_id, direction): [Detour, ...]} in driving order
    detour_legs: frozenset = frozenset()  # (route_id, direction, from_stop_id, to_stop_id) of every leg on a detour


# A detour: the part of a line between two of its open stops where its own road can't be used,
# because a stop between them is closed or the segment between them is. The bus drives the
# shortest open road (no traffic) from from_stop to to_stop instead, and stops at every stop on it.
@dataclass
class Detour:
    from_stop_id: int
    to_stop_id: int
    closed_stop_ids: list  # the line's closed stops it drives round (none if only a segment is closed)
    through_stop_ids: list  # the stops on the way, where the bus now stops too (none on a direct road)


# One bus. A "leg" is the drive from one stop of its line to the next.
# seconds_left counts down: the rest of the wait (AT_STOP) or of the leg (MOVING).
@dataclass
class Bus:
    bus_id: int
    route_id: int
    direction: int  # 1 = the way there, -1 = the way back (each has its own stops)
    status: str  # "AT_STOP" or "MOVING"
    stop_index: int  # place in this direction's stop list: where it stands, or where it drives to
    seconds_left: int
    leg_seconds: int = 0  # how long the current leg takes, with traffic
    leg_base_seconds: int = 0  # how long the current leg takes with no traffic
    from_stop_id: int | None = None  # the stop it left from (MOVING); kept, as the stop lists can change
    is_detouring: bool = False  # True while it is on a detour: driving a leg of it, or at a stop in it


# Copies the network from the database. Called at the start and after every change; in between
# the buses only use the copy.
def load_network(session):
    return build_network(
        stops=session.scalars(select(Stop)).all(),
        segments=session.scalars(select(Segment)).all(),
        routes=session.scalars(select(Route)).all(),
        route_stops=session.scalars(select(RouteStop)).all(),
    )


# Makes the network from the rows of the 4 tables (the tests pass rows made by hand).
# Closed things are left out here, but stay in the database: a closed segment, every segment into
# or out of a closed stop (so no bus drives through it), and a closed stop from the routes' stop
# lists (so no bus stops there). Opening them again brings them back.
# A line normally drives the segment from each of its stops to the next. Where it can't (a stop or
# segment on the way is closed), it gets a detour: the stops on the shortest open road go into its
# stop list, so the bus stops there and their boards show the line.
def build_network(stops, segments, routes, route_stops):
    closed_stops = frozenset(stop.id for stop in stops if stop.is_closed)
    open_segments = [
        segment for segment in segments
        if not segment.is_closed
        and segment.from_stop_id not in closed_stops
        and segment.to_stop_id not in closed_stops
    ]
    graph = build_graph(open_segments)
    base_graph = build_graph(open_segments, with_traffic=False)

    # Every stop of each direction, in driving order, closed ones too.
    line_stops = {}
    for route_stop in sorted(route_stops, key=lambda row: (row.route_id, row.direction, row.stop_order)):
        line_stops.setdefault((route_stop.route_id, route_stop.direction), []).append(route_stop.stop_id)

    stop_lists, detours, detour_legs = {}, {}, set()
    for key, all_stops in line_stops.items():
        stop_list = []  # the stops the bus really stops at
        closed_on_the_way = []  # closed stops since the last open one
        for stop_id in all_stops:
            if stop_id in closed_stops:
                closed_on_the_way.append(stop_id)
                continue
            if stop_list and (closed_on_the_way or road_seconds(graph, stop_list[-1], stop_id) is None):
                # Its own road can't be used: take the shortest open road (base times, so a jam
                # doesn't move the detour). No road at all: find_cut_off_line() refuses the change.
                path = shortest_path(base_graph, stop_list[-1], stop_id)
                if path is not None:
                    path_stops = path[1]  # [from, the stops on the way..., to]
                    detours.setdefault(key, []).append(
                        Detour(stop_list[-1], stop_id, closed_on_the_way, path_stops[1:-1]))
                    detour_legs.update((*key, a, b) for a, b in zip(path_stops, path_stops[1:]))
                    stop_list += path_stops[1:-1]
            stop_list.append(stop_id)
            closed_on_the_way = []
        stop_lists[key] = stop_list

    return Network(
        graph=graph,
        base_graph=base_graph,
        route_stops=stop_lists,
        stop_names={stop.id: stop.name for stop in stops},
        line_names={route.id: route.line_name for route in routes},
        closed_stops=closed_stops,
        detours=detours,
        detour_legs=frozenset(detour_legs),
    )


# The check that runs before a change is saved. Returns None if every line still works, or a
# message naming the first line that would not:
# 1. Both end stops must be open: the bus turns there (the last stop of one direction is the first
#    stop of the other), so a line without one can't turn.
# 2. Every line must still have a road from each of its open stops to the next one.
# 3. A detour must not pass a stop the same direction already stops at (the bus would stop there
#    twice, and its place in the stop list would be unclear).
def find_cut_off_line(network):
    for route_id, line in network.line_names.items():
        there = network.route_stops.get((route_id, 1), [])
        back = network.route_stops.get((route_id, -1), [])
        if not there or not back or there[-1] != back[0] or back[-1] != there[0]:
            return f"line {line} would lose an end stop (the bus turns there, so it can't be closed)"
    for (route_id, direction), stops in network.route_stops.items():
        line = network.line_names[route_id]
        for from_stop_id, to_stop_id in zip(stops, stops[1:]):
            if road_seconds(network.graph, from_stop_id, to_stop_id) is None:
                return (
                    f"line {line} would have no road from {network.stop_names[from_stop_id]} ({from_stop_id}) "
                    f"to {network.stop_names[to_stop_id]} ({to_stop_id})"
                )
        for stop_id in stops:
            if stops.count(stop_id) > 1:
                return f"line {line} would stop at {network.stop_names[stop_id]} ({stop_id}) twice, on a detour"
    return None


# The stop the bus stands at (AT_STOP) or drives to (MOVING).
def bus_stop_id(bus, network):
    return network.route_stops[(bus.route_id, bus.direction)][bus.stop_index]


# The same bus in a new network: stop_index points into the stop list, and closing or opening a
# stop shifts the list, so it is looked up again by stop id.
# If its stop is no longer on the line because a detour ended (e.g. the closed stop opened again),
# the bus drives on to the next stop of its old list that is still on the line, without stopping
# on the way (a bus standing at such a stop leaves at once).
# Returns None if the change must be refused: the line is gone, the bus stands at or drives to a
# stop that is being closed, or it would have to drive through one.
def move_to_network(bus, old_network, new_network):
    new_stops = new_network.route_stops.get((bus.route_id, bus.direction))
    if new_stops is None:
        return None
    old_stops = old_network.route_stops[(bus.route_id, bus.direction)]
    stop_id = old_stops[bus.stop_index]
    bus = copy(bus)
    if stop_id in new_stops:
        bus.stop_index = new_stops.index(stop_id)
        return bus
    if bus.status == "AT_STOP":
        bus.status, bus.from_stop_id = "MOVING", stop_id
        bus.seconds_left = bus.leg_seconds = bus.leg_base_seconds = 0
    for from_id, to_id in zip(old_stops[bus.stop_index:], old_stops[bus.stop_index + 1:]):
        if from_id in new_network.closed_stops:
            return None
        bus.seconds_left += road_seconds(old_network.graph, from_id, to_id)
        bus.leg_seconds += road_seconds(old_network.graph, from_id, to_id)
        bus.leg_base_seconds += road_seconds(old_network.base_graph, from_id, to_id)
        if to_id in new_stops:
            bus.stop_index = new_stops.index(to_id)
            return bus
    return None


# A new bus at the first stop of its line. It waits there first, like at any stop.
def new_bus(bus_id, route_id):
    return Bus(
        bus_id=bus_id, route_id=route_id, direction=1, status="AT_STOP",
        stop_index=0, seconds_left=STOP_WAIT_SECONDS,
    )


# Seconds to drive the segment from one stop to the next (the fastest one, if there are two),
# or None if there is no open segment. A bus keeps to its own road: a jam makes it slower, but it
# doesn't drive another way.
def road_seconds(graph, from_stop_id, to_stop_id):
    times = [seconds for next_id, seconds in graph.get(from_stop_id, []) if next_id == to_stop_id]
    return min(times) if times else None


# True if the bus will reach this stop on a detour (for the arrivals board).
# The current leg uses what the bus knew when it left (the map may have changed since); a later
# leg is looked up in the map as it is now. A bus standing at the stop: False.
def arrives_by_detour(bus, stop_id, network):
    stops = network.route_stops[(bus.route_id, bus.direction)]
    if stops[bus.stop_index] == stop_id:
        return bus.status == "MOVING" and bus.is_detouring
    for direction in (bus.direction, -bus.direction):
        stops = network.route_stops[(bus.route_id, direction)]
        if stop_id in stops[1:]:  # the leg that ends at this stop starts at the stop before it
            from_stop_id = stops[stops.index(stop_id) - 1]
            return (bus.route_id, direction, from_stop_id, stop_id) in network.detour_legs
    return False


# True if this is the last stop of the direction's stop list: the end of the line.
def is_last_stop(stop_index, stops):
    return stop_index == len(stops) - 1


# How long a bus stays at a stop: the normal wait, or the rest at the end of the line.
def stop_wait(stop_index, stops):
    return END_OF_LINE_REST_SECONDS if is_last_stop(stop_index, stops) else STOP_WAIT_SECONDS


# One second for every bus. Returns the new buses; the old list is not changed.
def step(buses, network):
    return [move_bus(bus, network) for bus in buses]


# One second for one bus: count down, and when the time is up, arrive or drive off.
def move_bus(bus, network):
    bus = copy(bus)  # change a copy, so the old state stays as it was
    bus.seconds_left -= 1
    if bus.seconds_left > 0:
        return bus

    stops = network.route_stops[(bus.route_id, bus.direction)]
    if bus.status == "MOVING":
        # It has arrived at the stop it was driving to. It is still on the detour if the next leg
        # is on it too (a stop in the middle of a detour); at the detour's last stop it is not.
        bus.status = "AT_STOP"
        bus.seconds_left = stop_wait(bus.stop_index, stops)
        bus.is_detouring = (
            bus.is_detouring and not is_last_stop(bus.stop_index, stops)
            and (bus.route_id, bus.direction, stops[bus.stop_index], stops[bus.stop_index + 1]) in network.detour_legs
        )
        if is_last_stop(bus.stop_index, stops):
            # The end of the line: rest here, then drive back on the other direction's stops.
            # Their first stop is this same end stop.
            bus.direction = -bus.direction
            bus.stop_index = 0
    else:
        # The wait is over: drive to the next stop of the line. The leg's time is fixed
        # now, so a traffic jam added later only slows down the legs after this one.
        from_stop_id = stops[bus.stop_index]
        bus.stop_index += 1
        to_stop_id = stops[bus.stop_index]
        bus.status = "MOVING"
        bus.from_stop_id = from_stop_id
        bus.leg_seconds = road_seconds(network.graph, from_stop_id, to_stop_id)
        bus.leg_base_seconds = road_seconds(network.base_graph, from_stop_id, to_stop_id)
        # Decided now and kept for the whole leg, like its time: reopening a stop mid-leg doesn't
        # bring a bus back from the detour it is already on.
        bus.is_detouring = (bus.route_id, bus.direction, from_stop_id, to_stop_id) in network.detour_legs
        bus.seconds_left = bus.leg_seconds
    return bus


# Seconds until the bus reaches each stop of its line, once round the whole line: {stop_id: seconds}.
# So a stop the bus has just left gets the time when the bus comes back to it.
# with_traffic=False gives the same trip with no traffic (used for the delay).
def arrival_times(bus, network, with_traffic=True):
    graph = network.graph if with_traffic else network.base_graph
    direction = bus.direction
    stops = network.route_stops[(bus.route_id, direction)]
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
        seconds += stop_wait(index, stops)  # ...and then waits (or rests) there

    # Every next stop: drive there, then wait there. A whole round trip is (stops there - 1) +
    # (stops back - 1) legs; one leg less brings the bus back to the stop just before this one.
    round_trip_legs = len(stops) - 1 + len(network.route_stops[(bus.route_id, -direction)]) - 1
    for _ in range(round_trip_legs - 1):
        if is_last_stop(index, stops):
            # The end of the line: carry on with the other direction's stops.
            direction = -direction
            stops = network.route_stops[(bus.route_id, direction)]
            index = 0
        seconds += road_seconds(graph, stops[index], stops[index + 1])
        index += 1
        times.setdefault(stops[index], seconds)  # a detour can pass a stop of the other direction: keep the soonest
        seconds += stop_wait(index, stops)
    return times


# The ETA and delay of a bus at one stop: (eta_seconds, delay_seconds), or None if the stop
# is not on the bus's line.
# Delay = ETA - the same trip with no traffic, never below 0 (the delay "from now on", docs/API.md).
def eta_and_delay(bus, stop_id, network):
    eta = arrival_times(bus, network).get(stop_id)
    if eta is None:
        return None
    no_traffic = arrival_times(bus, network, with_traffic=False)[stop_id]
    return eta, max(0, eta - no_traffic)
