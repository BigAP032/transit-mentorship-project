"""Tests for the bus simulation, on a small line worked out by hand (no database needed)."""

from app.models import Segment
from app.services.routing import build_graph
from app.services.simulation import Network, arrival_times, eta_and_delay, new_bus, step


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
