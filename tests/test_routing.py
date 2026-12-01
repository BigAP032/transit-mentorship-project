"""Tests for the graph and Dijkstra, on a small graph worked out by hand (no database needed)."""

from app.db.models import Segment
from app.services.routing import build_graph, segment_seconds, shortest_path


def make_segment(from_id, to_id, seconds, traffic=1.0):
    """Makes a segment in memory only. It is never saved to the database."""
    return Segment(
        from_stop_id=from_id, to_stop_id=to_id,
        base_time_seconds=seconds, traffic_multiplier=traffic,
    )


def make_graph(traffic_2_to_3=1.0, seconds_1_to_3=200):
    """The small graph: 1->2->3->4, plus a direct way 1->3. All one-way."""
    return build_graph([
        make_segment(1, 2, 60),
        make_segment(2, 3, 60, traffic_2_to_3),
        make_segment(1, 3, seconds_1_to_3),
        make_segment(3, 4, 30),
    ])


def test_picks_the_fastest_path():
    """60 + 60 + 30 = 150 s beats the direct way, 200 + 30 = 230 s."""
    assert shortest_path(make_graph(), 1, 4) == (150, [1, 2, 3, 4])


def test_traffic_changes_the_path():
    """Traffic x3 on 2->3 makes the old path 60 + 180 + 30 = 270 s, so 230 s wins."""
    assert shortest_path(make_graph(traffic_2_to_3=3.0), 1, 4) == (230, [1, 3, 4])


def test_tie_picks_fewer_segments():
    """Both paths take 150 s, so the one with fewer segments wins."""
    assert shortest_path(make_graph(seconds_1_to_3=120), 1, 4) == (150, [1, 3, 4])


def test_no_path_returns_none():
    """Segments are one-way, so there is no way back from 4 to 1."""
    assert shortest_path(make_graph(), 4, 1) is None


def test_same_start_and_goal():
    """Going from a stop to itself takes 0 seconds."""
    assert shortest_path(make_graph(), 1, 1) == (0, [1])


def test_segment_seconds_rounds_and_is_at_least_1():
    """15 x 1.5 = 22.5 -> 22 (round() picks the even number), and 1 x 0.1 -> 1."""
    assert segment_seconds(make_segment(1, 2, 15, 1.5)) == 22
    assert segment_seconds(make_segment(1, 2, 1, 0.1)) == 1
