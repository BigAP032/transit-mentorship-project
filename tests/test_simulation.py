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
    """Line "1" (route 1) drives stops 1 -> 2 -> 3: 60 s, then 30 s. Streets go both ways."""
    segments = [
        make_segment(1, 2, 60), make_segment(2, 1, 60),
        make_segment(2, 3, 30, traffic_2_to_3), make_segment(3, 2, 30),
    ]
    return Network(
        graph=build_graph(segments),
        base_graph=build_graph(segments, with_traffic=False),
        route_stops={1: [1, 2, 3]},
        stop_names={1: "A", 2: "B", 3: "C"},
        line_names={1: "1"},
    )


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


def test_rests_at_the_end_then_drives_back():
    """It reaches stop 3 after 15 + 60 + 15 + 30 = 120 s, rests 60 s, then drives back."""
    network = make_network()
    bus = run(new_bus(1, 1), network, 120)
    assert (bus.status, bus.stop_index, bus.direction, bus.seconds_left) == ("AT_STOP", 2, -1, 60)
    bus = run(bus, network, 60)
    assert (bus.status, bus.stop_index, bus.direction, bus.seconds_left) == ("MOVING", 1, -1, 30)


def test_eta_is_when_the_bus_really_arrives():
    """ETA of a new bus: stop 2 in 15 + 60 = 75 s, stop 3 in 75 + 15 + 30 = 120 s."""
    network = make_network()
    bus = new_bus(1, 1)
    assert arrival_times(bus, network) == {1: 0, 2: 75, 3: 120}
    bus = run(bus, network, 119)
    assert bus.status == "MOVING"  # 1 s before the ETA it is still driving
    bus = run(bus, network, 1)
    assert (bus.status, bus.stop_index) == ("AT_STOP", 2)  # it arrives exactly at the ETA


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
    assert (bus.status, bus.stop_index) == ("AT_STOP", 2)  # it still arrives on time


def test_no_eta_for_a_stop_behind_the_bus():
    """Driving towards stop 3, the bus doesn't come back to stop 1 before the end of its line."""
    bus = run(new_bus(1, 1), make_network(), 20)
    assert eta_and_delay(bus, 1, make_network()) is None
