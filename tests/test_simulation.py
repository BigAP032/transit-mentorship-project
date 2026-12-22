"""Tests for the bus simulation, on a small line worked out by hand (no database needed)."""

from app.models import Route, RouteStop, Segment, Stop
from app.services.routing import build_graph
from app.services.simulation import (
    Network, arrival_times, arrives_by_detour, build_network, drive_seconds, eta_and_delay,
    find_cut_off_line, is_detour, move_to_network, new_bus, step,
)


def make_segment(from_id, to_id, seconds, traffic=1.0):
    """Makes a segment in memory only. It is never saved to the database."""
    return Segment(
        from_stop_id=from_id, to_stop_id=to_id,
        base_time_seconds=seconds, traffic_multiplier=traffic,
    )


def make_network(traffic_2_to_3=1.0):
    """Line "1" (route 1) drives 1 -> 2 -> 3 there (60 s, then 30 s) and 3 -> 4 -> 1 back
    (30 s, then 60 s). Stop 4 is stop 2's twin on the other side of the street."""
    segments = [
        make_segment(1, 2, 60), make_segment(2, 3, 30, traffic_2_to_3),
        make_segment(3, 4, 30), make_segment(4, 1, 60),
    ]
    return Network(
        graph=build_graph(segments),
        base_graph=build_graph(segments, with_traffic=False),
        route_stops={(1, 1): [1, 2, 3], (1, -1): [3, 4, 1]},
        stop_names={1: "A", 2: "B", 3: "C", 4: "B (opposite)"},
        line_names={1: "1"},
    )


def stop_of(bus, network):
    """The stop the bus stands at (AT_STOP) or drives to (MOVING)."""
    return network.route_stops[(bus.route_id, bus.direction)][bus.stop_index]


def run(bus, network, seconds):
    """Moves one bus forward the given number of seconds and returns it."""
    buses = [bus]
    for _ in range(seconds):
        buses = step(buses, network)
    return buses[0]


def test_five_seconds_later():
    """A new bus waits 15 s at its first stop: 5 s later it is still there, with 10 s left."""
    start = new_bus(1, 1)
    bus = run(start, make_network(), 5)
    assert (bus.status, bus.stop_index, bus.seconds_left) == ("AT_STOP", 0, 10)
    assert start.seconds_left == 15  # step() changed a copy, not the old bus


def test_waits_drives_and_arrives():
    """15 s wait at stop 1, then 60 s drive to stop 2, then a 15 s wait there."""
    network = make_network()
    bus = run(new_bus(1, 1), network, 15)
    assert (bus.status, bus.stop_index, bus.seconds_left) == ("MOVING", 1, 60)
    bus = run(bus, network, 60)
    assert (bus.status, bus.stop_index, bus.seconds_left) == ("AT_STOP", 1, 15)


def test_rests_at_the_end_then_drives_back_on_the_other_side():
    """It reaches stop 3 after 15 + 60 + 15 + 30 = 120 s and turns: there stop 3 is the first stop
    of the way back (index 0). After a 60 s rest it drives to stop 4, not back to stop 2."""
    network = make_network()
    bus = run(new_bus(1, 1), network, 120)
    assert (bus.status, bus.stop_index, bus.direction, bus.seconds_left) == ("AT_STOP", 0, -1, 60)
    bus = run(bus, network, 60)
    assert (bus.status, bus.stop_index, bus.direction, bus.seconds_left) == ("MOVING", 1, -1, 30)
    assert network.route_stops[(1, -1)][bus.stop_index] == 4  # the twin on the other side


def test_a_whole_round_trip():
    """Back at stop 1 after 120 + 60 + 30 + 15 + 60 = 285 s, where it rests and turns again."""
    bus = run(new_bus(1, 1), make_network(), 285)
    assert (bus.status, bus.stop_index, bus.direction, bus.seconds_left) == ("AT_STOP", 0, 1, 60)


def test_eta_is_when_the_bus_really_arrives():
    """ETA of a new bus: stop 2 in 15 + 60 = 75 s, stop 3 in 75 + 15 + 30 = 120 s,
    stop 4 (on the way back) in 120 + 60 + 30 = 210 s."""
    network = make_network()
    bus = new_bus(1, 1)
    assert arrival_times(bus, network) == {1: 0, 2: 75, 3: 120, 4: 210}
    bus = run(bus, network, 119)
    assert bus.status == "MOVING"  # 1 s before the ETA it is still driving
    bus = run(bus, network, 1)
    assert (bus.status, stop_of(bus, network)) == ("AT_STOP", 3)  # it arrives exactly at the ETA


def test_traffic_jam_gives_a_delay():
    """Traffic x3 on 2 -> 3 makes it 90 s instead of 30 s, so the bus is 60 s late at stop 3."""
    network = make_network(traffic_2_to_3=3.0)
    bus = new_bus(1, 1)
    assert eta_and_delay(bus, 3, network) == (180, 60)  # 15 + 60 + 15 + 90; no traffic 120
    # Halfway through the jam (45 of 90 s left), half of the delay is left: 45 - 15 = 30 s.
    bus = run(bus, network, 15 + 60 + 15 + 45)
    assert eta_and_delay(bus, 3, network) == (45, 30)


def test_light_traffic_is_never_a_negative_delay():
    """Traffic x0.5 on 2 -> 3 makes the bus 15 s early: the delay is 0, not -15."""
    assert eta_and_delay(new_bus(1, 1), 3, make_network(traffic_2_to_3=0.5)) == (105, 0)


def test_jam_added_while_on_the_segment_changes_nothing():
    """A bus already on the segment keeps the time it started with (docs/API.md #15)."""
    bus = run(new_bus(1, 1), make_network(), 15 + 60 + 15 + 10)  # 10 s into 2 -> 3, 20 s left
    jammed = make_network(traffic_2_to_3=3.0)
    assert eta_and_delay(bus, 3, jammed) == (20, 0)
    bus = run(bus, jammed, 20)
    assert (bus.status, stop_of(bus, jammed)) == ("AT_STOP", 3)  # it still arrives on time


def test_a_stop_behind_the_bus_gets_the_time_it_comes_back():
    """20 s after it starts, the bus has left stop 1. It is back there at 285 s, so in 285 - 20 = 265 s.
    A stop that is not on its line has no ETA."""
    bus = run(new_bus(1, 1), make_network(), 20)
    assert eta_and_delay(bus, 1, make_network()) == (265, 0)
    assert eta_and_delay(bus, 99, make_network()) is None


# ---- Closing and opening stops and segments.
# The line from the plan: 1 -> 2 -> 3 -> 4 there and 4 -> 5 -> 6 -> 1 back, 60 s between neighbours.
# Stop 7 is a detour stop that no line stops at: 1 -> 7 -> 3, 50 s each. A bus only takes it when
# stop 2 is closed: while stop 2 is open it is one of the bus's stops, so the bus drives there first.

def make_rows(closed_stops=(), closed_segments=(), with_detour=True, extra_roads=(), traffic=None):
    """The rows of the 4 tables, made in memory only (never saved). Returns (stops, segments, routes, route_stops).
    extra_roads: more (segment id, from, to, seconds); traffic: {segment id: multiplier}."""
    names = {1: "A", 2: "B", 3: "C", 4: "D", 5: "E", 6: "F", 7: "Detour"}
    stops = [Stop(id=stop_id, name=name, is_closed=stop_id in closed_stops) for stop_id, name in names.items()]
    roads = [(1, 1, 2, 60), (2, 2, 3, 60), (3, 3, 4, 60), (4, 4, 5, 60), (5, 5, 6, 60), (6, 6, 1, 60)]
    if with_detour:
        roads += [(7, 1, 7, 50), (8, 7, 3, 50)]
    roads += list(extra_roads)
    traffic = traffic or {}
    segments = [
        Segment(id=segment_id, from_stop_id=a, to_stop_id=b, base_time_seconds=seconds,
                traffic_multiplier=traffic.get(segment_id, 1.0), is_closed=segment_id in closed_segments)
        for segment_id, a, b, seconds in roads
    ]
    routes = [Route(id=1, line_name="1")]
    route_stops = [
        RouteStop(route_id=1, direction=direction, stop_id=stop_id, stop_order=order)
        for direction, stop_ids in ((1, [1, 2, 3, 4]), (-1, [4, 5, 6, 1]))
        for order, stop_id in enumerate(stop_ids, start=1)
    ]
    return stops, segments, routes, route_stops


def network_with(**closed):
    """The network of make_rows(), with the given stops or segments closed."""
    stops, segments, routes, route_stops = make_rows(**closed)
    return build_network(stops, segments, routes, route_stops)


def test_nothing_closed():
    """With nothing closed, the line has all its stops and every leg has a road."""
    network = network_with()
    assert network.route_stops == {(1, 1): [1, 2, 3, 4], (1, -1): [4, 5, 6, 1]}
    assert network.closed_stops == frozenset()
    assert find_cut_off_line(network) is None


def test_closed_stop_is_skipped_and_the_bus_takes_the_detour():
    """Stop 2 closed: it stays a stop of line 1 in the database, but the bus skips it (1 -> 3) and
    can't drive through it, so it takes the detour 1 -> 7 -> 3 (100 s). The check passes."""
    network = network_with(closed_stops={2})
    assert network.route_stops[(1, 1)] == [1, 3, 4]
    assert network.closed_stops == frozenset({2})
    assert network.stop_names[2] == "B"  # not forgotten
    assert 2 not in network.graph  # no road out of stop 2...
    assert all(next_id != 2 for roads in network.graph.values() for next_id, _ in roads)  # ...or into it
    assert drive_seconds(network.graph, 1, 3) == 100
    assert find_cut_off_line(network) is None
    # A new bus waits 15 s at stop 1, then drives straight to stop 3 the detour way.
    bus = run(new_bus(1, 1), network, 15)
    assert (bus.status, stop_of(bus, network), bus.seconds_left, bus.from_stop_id) == ("MOVING", 3, 100, 1)


def test_closing_a_stop_with_no_other_way_is_refused():
    """Without the detour, closing stop 2 leaves no road from 1 to 3: the check names the line and the stops."""
    network = network_with(closed_stops={2}, with_detour=False)
    assert find_cut_off_line(network) == "line 1 would have no road from A (1) to C (3)"


def test_a_line_that_only_drives_through_the_stop_is_checked_too():
    """Line 16 stops at 1 and 3 only, but its road 1 -> 3 goes through stop 2. Closing stop 2
    (no detour) cuts it off, even though stop 2 is not one of its stops."""
    stops, segments, _, _ = make_rows(closed_stops={2}, with_detour=False)
    routes = [Route(id=2, line_name="16")]
    route_stops = [
        RouteStop(route_id=2, direction=direction, stop_id=stop_id, stop_order=order)
        for direction, stop_ids in ((1, [1, 3]), (-1, [3, 4, 5, 6, 1]))
        for order, stop_id in enumerate(stop_ids, start=1)
    ]
    network = build_network(stops, segments, routes, route_stops)
    assert find_cut_off_line(network) == "line 16 would have no road from A (1) to C (3)"


def test_closed_segment_keeps_both_stops():
    """Segment 2 (2 -> 3) closed: stops 2 and 3 stay open and on the line. With no other road from
    2 to 3 the check refuses it; closing the detour segment 7 (1 -> 7) is fine, as 1 -> 2 -> 3 still works."""
    network = network_with(closed_segments={2})
    assert network.route_stops[(1, 1)] == [1, 2, 3, 4]
    assert find_cut_off_line(network) == "line 1 would have no road from B (2) to C (3)"
    assert find_cut_off_line(network_with(closed_segments={7})) is None


def test_opening_again_gives_the_shortest_route_back():
    """Stop 2 closed and opened again: the bus stops at 2 again and drives 1 -> 2 (60 s), not the detour."""
    closed = network_with(closed_stops={2})
    opened = network_with()
    assert closed.route_stops[(1, 1)] == [1, 3, 4]
    assert opened.route_stops[(1, 1)] == [1, 2, 3, 4]
    bus = run(new_bus(1, 1), opened, 15)
    assert (stop_of(bus, opened), bus.seconds_left) == (2, 60)


def test_buses_keep_their_stop_when_the_lists_change():
    """Closing stop 2 shifts the list [1, 2, 3, 4] to [1, 3, 4]. A bus at stop 3 (index 2) must
    still be at stop 3 (index 1), and back at index 2 when stop 2 opens again."""
    opened, closed = network_with(), network_with(closed_stops={2})
    bus = run(new_bus(1, 1), opened, 15 + 60 + 15 + 60)  # it has just reached stop 3
    assert (bus.status, bus.stop_index, stop_of(bus, opened)) == ("AT_STOP", 2, 3)
    moved = move_to_network(bus, opened, closed)
    assert (moved.stop_index, stop_of(moved, closed)) == (1, 3)
    back = move_to_network(moved, closed, opened)
    assert (back.stop_index, stop_of(back, opened)) == (2, 3)
    assert bus.stop_index == 2  # the old bus was not changed


def test_a_bus_on_the_detour_still_knows_where_it_came_from():
    """A bus on the detour 1 -> 3 when stop 2 opens again: it still drives to 3 and came from 1
    (the stop before 3 in the list is 2 now, so the list alone would say the wrong stop)."""
    opened, closed = network_with(), network_with(closed_stops={2})
    bus = run(new_bus(1, 1), closed, 15 + 30)  # 30 s into the 100 s detour
    moved = move_to_network(bus, closed, opened)
    assert (moved.status, stop_of(moved, opened), moved.from_stop_id, moved.seconds_left) == ("MOVING", 3, 1, 70)


def test_a_bus_at_or_driving_to_a_closing_stop_is_in_the_way():
    """move_to_network gives None for a bus that stands at or drives to the stop being closed."""
    opened, closed = network_with(), network_with(closed_stops={2})
    driving_to_2 = run(new_bus(1, 1), opened, 15)
    standing_at_2 = run(new_bus(1, 1), opened, 15 + 60)
    assert stop_of(driving_to_2, opened) == stop_of(standing_at_2, opened) == 2
    assert move_to_network(driving_to_2, opened, closed) is None
    assert move_to_network(standing_at_2, opened, closed) is None



# ---- Detours: the fastest path between two stops of a line is not the direct segment.
ROAD_2_TO_7 = (9, 2, 7, 50)  # with 7 -> 3, a second way from stop 2 to stop 3 (100 s instead of 60 s)


def test_no_detour_when_everything_is_open():
    """With nothing closed every leg is the direct segment: the bus and the board say False."""
    network = network_with()
    assert is_detour(network.graph, 1, 2) is False
    bus = run(new_bus(1, 1), network, 15)  # it has just left stop 1 for stop 2
    assert (bus.status, bus.leg_is_detour) == ("MOVING", False)
    assert [arrives_by_detour(bus, stop_id, network) for stop_id in (1, 2, 3, 4)] == [False] * 4


def test_closed_stop_means_a_detour_for_that_leg_only():
    """Stop 2 closed: the leg 1 -> 3 goes 1 -> 7 -> 3, a detour; the next leg 3 -> 4 does not."""
    network = network_with(closed_stops={2})
    assert is_detour(network.graph, 1, 3) is True
    bus = new_bus(1, 1)
    assert (arrives_by_detour(bus, 3, network), arrives_by_detour(bus, 4, network)) == (True, False)
    assert arrives_by_detour(bus, 1, network) is False  # it stands there
    bus = run(bus, network, 15)
    assert (bus.status, bus.leg_is_detour) == ("MOVING", True)
    bus = run(bus, network, 100)  # it reaches stop 3
    assert (bus.status, stop_of(bus, network), bus.leg_is_detour) == ("AT_STOP", 3, False)
    bus = run(bus, network, 15)  # it leaves for stop 4 on the direct road
    assert (bus.status, stop_of(bus, network), bus.leg_is_detour) == ("MOVING", 4, False)


def test_closed_segment_means_a_detour():
    """Segment 2 -> 3 closed, but 2 -> 7 -> 3 is open: no stop is closed, and the leg is still a detour."""
    network = network_with(closed_segments={2}, extra_roads=[ROAD_2_TO_7])
    assert network.route_stops[(1, 1)] == [1, 2, 3, 4]
    assert is_detour(network.graph, 2, 3) is True
    assert is_detour(network.graph, 1, 2) is False


def test_a_jam_that_makes_another_road_faster_is_a_detour():
    """2 -> 3 is 60 s, 2 -> 7 -> 3 is 100 s. Traffic x1.5 (90 s) keeps the direct road; x2 (120 s) makes
    the other road faster, so the bus takes it: a detour."""
    assert is_detour(network_with(extra_roads=[ROAD_2_TO_7], traffic={2: 1.5}).graph, 2, 3) is False
    assert is_detour(network_with(extra_roads=[ROAD_2_TO_7], traffic={2: 2.0}).graph, 2, 3) is True


def test_a_bus_on_a_detour_stays_on_it_when_the_stop_opens():
    """The bus left on the detour 1 -> 7 -> 3. Stop 2 opens mid-leg: it is still on the detour (True),
    for the bus and for the board at stop 3, until it arrives."""
    closed, opened = network_with(closed_stops={2}), network_with()
    bus = run(new_bus(1, 1), closed, 15 + 30)
    moved = move_to_network(bus, closed, opened)
    assert (moved.leg_is_detour, arrives_by_detour(moved, 3, opened)) == (True, True)
    moved = run(moved, opened, 70)
    assert (moved.status, stop_of(moved, opened), moved.leg_is_detour) == ("AT_STOP", 3, False)


def test_a_bus_on_the_direct_road_stays_direct_when_a_jam_comes():
    """The bus left stop 2 on the direct road 2 -> 3. A jam (x2) now makes 2 -> 7 -> 3 faster, but the bus
    is already on the direct road: False, for the bus and for the board at stop 3, though the map now
    says the fastest way from 2 to 3 is a detour."""
    normal = network_with(extra_roads=[ROAD_2_TO_7])
    jammed = network_with(extra_roads=[ROAD_2_TO_7], traffic={2: 2.0})
    bus = run(new_bus(1, 1), normal, 15 + 60 + 15 + 10)  # 10 s into the leg 2 -> 3
    assert (bus.status, stop_of(bus, normal), bus.leg_is_detour) == ("MOVING", 3, False)
    moved = move_to_network(bus, normal, jammed)
    assert is_detour(jammed.graph, 2, 3) is True  # worked out again, the map would say True
    assert (moved.leg_is_detour, arrives_by_detour(moved, 3, jammed)) == (False, False)
